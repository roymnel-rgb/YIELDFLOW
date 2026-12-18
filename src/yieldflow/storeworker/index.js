// YieldFlow store worker: runs on Cloudflare Pages (free plan) in "advanced
// mode" (_worker.js). Serves the static storefront, takes PayPal payments,
// delivers files, records every transaction and handles refunds and disputes.
// It runs 24/7 on Cloudflare, so buyers never depend on the owner's laptop.
//
// Bindings (set by `yieldflow store setup`):
//   DB      D1 database (schema.sql)
//   FILES   KV namespace holding product files (max 25 MiB each)
//   ASSETS  static storefront (provided by Pages)
// Variables: PAYPAL_ENV, LIVE_PAYMENTS_ENABLED, PAYPAL_CLIENT_ID, STORE_NAME,
//   ROUTE_TO_PAYHIP_COUNTRIES, DOWNLOAD_DAYS, MAX_DOWNLOADS
// Secrets: PAYPAL_CLIENT_SECRET, PAYPAL_WEBHOOK_ID, ADMIN_TOKEN, PAYHIP_API_KEY

import { PayPal, PayPalError, paypalEnv } from "./paypal.js";
import { HttpError, escapeHtml, fromCents, html, json, nowIso, randomToken, readJson, safeEqual, sha256Hex, toCents } from "./util.js";

const MAX_FILE_BYTES = 25 * 1024 * 1024; // Workers KV value limit
const MAX_GRANTS_PER_SALE = 5;
const MAX_RECOVER_ATTEMPTS = 10;
const ID_RE = /^[a-z0-9][a-z0-9-]{0,80}$/;
const FILE_RE = /^[a-z0-9][a-z0-9._-]{0,120}\.(pdf|zip)$/;
// Only these file types are sold; each must start with its format's magic bytes.
const FILE_TYPES = { pdf: { type: "application/pdf", magic: [0x25, 0x50, 0x44, 0x46, 0x2d] }, zip: { type: "application/zip", magic: [0x50, 0x4b, 0x03, 0x04] } };
const fileType = (name) => FILE_TYPES[String(name).split(".").pop()];

export default {
  fetch(request, env, ctx) {
    return handle(request, env, { fetch: globalThis.fetch.bind(globalThis), clock: Date.now, ctx });
  },
};

export async function handle(request, env, deps = {}) {
  const fetchImpl = deps.fetch || globalThis.fetch.bind(globalThis);
  const clock = deps.clock || Date.now;
  const ctx = { env, db: env.DB, fetch: fetchImpl, clock, now: () => nowIso(clock), paypal: () => new PayPal(env, fetchImpl, clock) };
  const url = new URL(request.url);
  const path = url.pathname;
  const m = request.method;
  try {
    if (path === "/api/orders" && m === "POST") return await createOrder(ctx, request);
    let r;
    if ((r = path.match(/^\/api\/orders\/([A-Za-z0-9-]{5,40})\/capture$/)) && m === "POST") return await captureOrder(ctx, request, r[1]);
    if ((r = path.match(/^\/api\/products\/([a-z0-9-]+)$/)) && m === "GET") return await publicProduct(ctx, r[1]);
    if (path === "/api/recover" && m === "POST") return await recover(ctx, request);
    if (path === "/api/webhooks/paypal" && m === "POST") return await paypalWebhook(ctx, request);
    if (path === "/api/webhooks/payhip" && m === "POST") return await payhipWebhook(ctx, request);
    if (path.startsWith("/api/admin/")) return await admin(ctx, request, path.slice("/api/admin/".length), url);
    if ((r = path.match(/^\/d\/([A-Za-z0-9_-]{20,64})$/)) && m === "GET") return await downloadPage(ctx, r[1]);
    if ((r = path.match(/^\/d\/([A-Za-z0-9_-]{20,64})\/(\d{1,2})$/)) && m === "GET") return await downloadFile(ctx, r[1], Number(r[2]));
    if (path.startsWith("/api/") || path.startsWith("/d/")) return json({ error: "not found" }, 404);
    if (env.ASSETS) {
      const res = await env.ASSETS.fetch(request);
      if (paypalEnv(env) !== "live") {
        const out = new Response(res.body, res);
        out.headers.set("x-robots-tag", "noindex"); // test store: keep it out of search engines
        return out;
      }
      return res;
    }
    return json({ error: "not found" }, 404);
  } catch (err) {
    if (err instanceof HttpError) return json({ error: err.message, ...err.extra }, err.status);
    console.error("store error", err && err.stack ? err.stack : String(err));
    return json({ error: "Something went wrong. Nothing was charged twice; please try again or use the download recovery page." }, 500);
  }
}

// ---------------------------------------------------------------- checkout

async function createOrder(ctx, request) {
  const body = await readJson(request);
  const productId = String(body.product_id || "");
  if (!ID_RE.test(productId)) throw new HttpError(400, "unknown product");
  const product = await ctx.db.prepare("SELECT * FROM products WHERE id = ? AND active = 1").bind(productId).first();
  if (!product) throw new HttpError(404, "This product is not available.");
  const claim = randomToken(24);
  // Price always comes from the database, never from the browser.
  const order = await ctx.paypal().createOrder({
    productId,
    title: product.title,
    cents: product.price_cents,
    currency: product.currency,
    brand: ctx.env.STORE_NAME,
    requestId: `create-${randomToken(12)}`,
  });
  const t = ctx.now();
  await ctx.db
    .prepare("INSERT INTO orders (id, product_id, amount_cents, currency, claim_hash, status, env, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'created', ?, ?, ?)")
    .bind(order.id, productId, product.price_cents, product.currency, await sha256Hex(claim), paypalEnv(ctx.env), t, t)
    .run();
  return json({ id: order.id, claim });
}

function routedCountries(env) {
  return new Set(String(env.ROUTE_TO_PAYHIP_COUNTRIES || "").split(",").map((s) => s.trim().toUpperCase()).filter(Boolean));
}

async function captureOrder(ctx, request, orderId) {
  const body = await readJson(request);
  const order = await ctx.db.prepare("SELECT * FROM orders WHERE id = ?").bind(orderId).first();
  if (!order) throw new HttpError(404, "unknown order");
  if (!(await safeEqual(await sha256Hex(String(body.claim || "")), order.claim_hash))) throw new HttpError(403, "This checkout session does not match.");

  if (order.status === "captured" || order.status === "pending") {
    // Retry after a network hiccup: never capture again, just report the result.
    const sale = await ctx.db.prepare("SELECT * FROM sales WHERE channel = 'paypal' AND order_id = ?").bind(orderId).first();
    if (!sale) throw new HttpError(409, "Payment is still being processed. Please use the download recovery page in a few minutes.");
    return json(await deliveryResponse(ctx, sale));
  }
  if (order.status === "declined_region") throw await regionError(ctx, order);
  if (order.status !== "created") throw new HttpError(409, "This order can no longer be paid.");

  const pp = ctx.paypal();
  const routed = routedCountries(ctx.env);
  if (routed.size) {
    // Check where the buyer is before taking any money (tax routing, see docs/PAYMENTS.md).
    const approved = await pp.getOrder(orderId);
    const country = approved?.payer?.address?.country_code || "";
    if (country && routed.has(country.toUpperCase())) {
      await setOrderStatus(ctx, orderId, "declined_region");
      throw await regionError(ctx, order);
    }
  }

  let result;
  try {
    result = await pp.captureOrder(orderId);
  } catch (err) {
    if (err instanceof PayPalError && err.issue === "ORDER_ALREADY_CAPTURED") result = await pp.getOrder(orderId);
    else if (err instanceof PayPalError && err.issue === "INSTRUMENT_DECLINED") throw new HttpError(402, "PayPal declined that payment method. Please try another one.", { restart: true });
    else throw err;
  }
  const sale = await recordPayPalOrder(ctx, order, result);
  return json(await deliveryResponse(ctx, sale));
}

async function regionError(ctx, order) {
  const product = await ctx.db.prepare("SELECT payhip_url FROM products WHERE id = ?").bind(order.product_id).first();
  return new HttpError(409, "For buyers in your country this product is sold through our Payhip store, which handles local sales tax. You have not been charged.", {
    region: true,
    payhip_url: product?.payhip_url || null,
  });
}

async function setOrderStatus(ctx, id, status) {
  await ctx.db.prepare("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?").bind(status, ctx.now(), id).run();
}

function captureOf(orderResult) {
  const pu = orderResult?.purchase_units?.[0];
  return { pu, cap: pu?.payments?.captures?.[0] };
}

// Turns a PayPal order (after capture) into exactly one ledger row.
async function recordPayPalOrder(ctx, order, result) {
  const { pu, cap } = captureOf(result);
  if (!cap) throw new HttpError(402, "The payment was not completed. You have not been charged.", { restart: true });
  const problems = [];
  const expected = fromCents(order.amount_cents);
  if (cap.amount?.value !== expected || cap.amount?.currency_code !== order.currency) problems.push(`amount ${cap.amount?.value} ${cap.amount?.currency_code} != ${expected} ${order.currency}`);
  if ((pu.custom_id || pu.reference_id) !== order.product_id) problems.push(`product ${pu.custom_id} != ${order.product_id}`);
  if (ctx.env.PAYPAL_MERCHANT_ID && pu.payee?.merchant_id && pu.payee.merchant_id !== ctx.env.PAYPAL_MERCHANT_ID) problems.push("payee is not this store's PayPal account");

  let status = { COMPLETED: "completed", PENDING: "pending", DECLINED: "denied", FAILED: "denied" }[cap.status] || "denied";
  if (problems.length) status = "mismatch";
  const brk = cap.seller_receivable_breakdown || {};
  const fee = brk.paypal_fee?.value ? toCents(brk.paypal_fee.value) : null;
  const net = brk.net_amount?.value ? toCents(brk.net_amount.value) : null;
  const gross = cap.amount?.value ? toCents(cap.amount.value) : 0;
  const t = ctx.now();
  const ins = await ctx.db
    .prepare(
      `INSERT INTO sales (channel, external_id, order_id, product_id, gross_cents, currency, fee_cents, net_cents, status, buyer_email, buyer_country, env, created_at, updated_at)
       VALUES ('paypal', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (channel, external_id) DO NOTHING`,
    )
    .bind(cap.id, order.id, order.product_id, gross, cap.amount?.currency_code || order.currency, fee, net, status,
      (result.payer?.email_address || "").toLowerCase() || null, result.payer?.address?.country_code || null, order.env, t, t)
    .run();
  const sale = await ctx.db.prepare("SELECT * FROM sales WHERE channel = 'paypal' AND external_id = ?").bind(cap.id).first();
  if (ins.meta?.changes) await saleEvent(ctx, sale.id, `capture:${cap.status}`, problems.length ? `NOT DELIVERED: ${problems.join("; ")}` : `PayPal capture ${cap.id}`);
  await setOrderStatus(ctx, order.id, status === "pending" ? "pending" : status === "completed" ? "captured" : "failed");
  return sale;
}

async function deliveryResponse(ctx, sale) {
  if (sale.status === "completed") return { status: "completed", download_url: await issueGrant(ctx, sale) };
  if (sale.status === "pending") return { status: "pending", message: "PayPal is still clearing this payment. Use the download recovery page with your PayPal order ID and email once it clears." };
  if (sale.status === "mismatch") return { status: "review", message: "Your payment was received but needs a quick manual check. The seller has been alerted." };
  throw new HttpError(402, "The payment was not completed.", { restart: true });
}

async function issueGrant(ctx, sale) {
  const count = await ctx.db.prepare("SELECT COUNT(*) AS n FROM grants WHERE sale_id = ?").bind(sale.id).first();
  if ((count?.n || 0) >= MAX_GRANTS_PER_SALE) throw new HttpError(429, "Too many download links for this purchase. Please contact the seller.");
  const token = randomToken(32);
  const days = Number(ctx.env.DOWNLOAD_DAYS || 7);
  const expires = nowIso(() => ctx.clock() + days * 86400_000);
  await ctx.db
    .prepare("INSERT INTO grants (token_hash, sale_id, product_id, expires_at, max_downloads, created_at) VALUES (?, ?, ?, ?, ?, ?)")
    .bind(await sha256Hex(token), sale.id, sale.product_id, expires, Number(ctx.env.MAX_DOWNLOADS || 10), ctx.now())
    .run();
  return `/d/${token}`;
}

async function saleEvent(ctx, saleId, kind, detail = "") {
  await ctx.db.prepare("INSERT INTO sale_events (sale_id, kind, detail, at) VALUES (?, ?, ?, ?)").bind(saleId, kind, String(detail).slice(0, 1000), ctx.now()).run();
}

async function revokeGrants(ctx, saleId) {
  await ctx.db.prepare("UPDATE grants SET revoked = 1 WHERE sale_id = ?").bind(saleId).run();
}

// ---------------------------------------------------------------- recovery

async function recover(ctx, request) {
  const body = await readJson(request);
  const orderId = String(body.order_id || "").trim();
  const email = String(body.email || "").trim().toLowerCase();
  const generic = new HttpError(404, "We could not find a completed purchase with that PayPal order ID and email.");
  if (!/^[A-Za-z0-9-]{5,40}$/.test(orderId) || !email.includes("@")) throw generic;
  const upd = await ctx.db
    .prepare("UPDATE orders SET recover_attempts = recover_attempts + 1 WHERE id = ? AND recover_attempts < ? RETURNING id")
    .bind(orderId, MAX_RECOVER_ATTEMPTS)
    .first();
  if (!upd) throw generic;
  const sale = await ctx.db.prepare("SELECT * FROM sales WHERE channel = 'paypal' AND order_id = ? AND status = 'completed'").bind(orderId).first();
  if (!sale || !sale.buyer_email || !(await safeEqual(sale.buyer_email, email))) throw generic;
  return json({ status: "completed", download_url: await issueGrant(ctx, sale) });
}

// ---------------------------------------------------------------- downloads

async function liveGrant(ctx, token) {
  return ctx.db
    .prepare(
      `SELECT g.*, p.title, p.files_json FROM grants g JOIN products p ON p.id = g.product_id JOIN sales s ON s.id = g.sale_id
       WHERE g.token_hash = ? AND g.revoked = 0 AND g.expires_at > ? AND s.status = 'completed'`,
    )
    .bind(await sha256Hex(token), ctx.now())
    .first();
}

async function downloadPage(ctx, token) {
  const g = await liveGrant(ctx, token);
  if (!g) return html(page("Link not valid", "<p>This download link has expired, been used up, or the purchase was refunded. If you bought this product, use the <a href=\"/recover.html\">download recovery page</a>.</p>"), 404);
  const files = JSON.parse(g.files_json || "[]");
  const left = Math.max(0, g.max_downloads - g.downloads);
  const items = files.map((f, i) => `<li><a href="/d/${token}/${i}">${escapeHtml(f.label || f.name)}</a></li>`).join("");
  return html(page(`Download ${escapeHtml(g.title)}`, `<h1>Thank you!</h1><p>Your files for <strong>${escapeHtml(g.title)}</strong>:</p><ul>${items}</ul><p>Bookmark this page. It works until ${escapeHtml(g.expires_at.slice(0, 10))} for ${left} more downloads. After that, use the <a href="/recover.html">download recovery page</a>.</p>`));
}

async function downloadFile(ctx, token, index) {
  // Atomic: the counter only moves if the grant is still valid.
  const g = await ctx.db
    .prepare(
      `UPDATE grants SET downloads = downloads + 1 WHERE token_hash = ? AND revoked = 0 AND downloads < max_downloads AND expires_at > ?
       AND EXISTS (SELECT 1 FROM sales s WHERE s.id = grants.sale_id AND s.status = 'completed') RETURNING product_id`,
    )
    .bind(await sha256Hex(token), ctx.now())
    .first();
  if (!g) return html(page("Link not valid", "<p>This download link has expired or been used up. Use the <a href=\"/recover.html\">download recovery page</a>.</p>"), 404);
  const product = await ctx.db.prepare("SELECT files_json FROM products WHERE id = ?").bind(g.product_id).first();
  const file = JSON.parse(product?.files_json || "[]")[index];
  const obj = file && (await ctx.env.FILES.get(`file/${g.product_id}/${file.name}`, { type: "stream" }));
  if (!obj) return html(page("File missing", "<p>Sorry, that file is temporarily unavailable. Please try again later.</p>"), 404);
  return new Response(obj, {
    headers: {
      "content-type": (fileType(file.name) || FILE_TYPES.pdf).type,
      "content-disposition": `attachment; filename="${file.name}"`,
      "cache-control": "private, no-store",
      "x-content-type-options": "nosniff",
      "x-robots-tag": "noindex",
    },
  });
}

function page(title, body) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${title}</title><link rel="stylesheet" href="/style.css"></head><body><main>${body}</main></body></html>`;
}

async function publicProduct(ctx, id) {
  const p = await ctx.db.prepare("SELECT id, title, price_cents, currency, active, payhip_url FROM products WHERE id = ?").bind(id).first();
  if (!p || !p.active) return json({ error: "not available" }, 404);
  return json({ id: p.id, title: p.title, price: fromCents(p.price_cents), currency: p.currency, payhip_url: p.payhip_url }, 200, { "cache-control": "public, max-age=60" });
}

// ---------------------------------------------------------------- webhooks

async function claimEvent(ctx, source, id, type, resourceId) {
  const r = await ctx.db
    .prepare("INSERT INTO webhook_events (id, source, event_type, resource_id, received_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING")
    .bind(`${source}:${id}`, source, type, resourceId || null, ctx.now())
    .run();
  return Boolean(r.meta?.changes);
}

async function finishEvent(ctx, source, id, outcome) {
  await ctx.db.prepare("UPDATE webhook_events SET outcome = ? WHERE id = ?").bind(outcome, `${source}:${id}`).run();
}

async function paypalWebhook(ctx, request) {
  const raw = await request.text();
  if (raw.length > 200_000) throw new HttpError(413, "too large");
  let event;
  try {
    event = JSON.parse(raw);
  } catch {
    throw new HttpError(400, "invalid JSON");
  }
  if (!event || typeof event !== "object" || !event.id || !event.event_type) throw new HttpError(400, "not a PayPal event");
  const pp = ctx.paypal();
  if (!(await pp.verifyWebhook(request.headers, raw))) throw new HttpError(401, "signature verification failed");

  const res = event.resource || {};
  if (!(await claimEvent(ctx, "paypal", event.id, event.event_type, res.id))) return json({ ok: true, duplicate: true });
  let outcome;
  try {
    outcome = await applyPayPalEvent(ctx, pp, event.event_type, res);
  } catch (err) {
    // Let PayPal retry: forget the claim so the retry is processed.
    await ctx.db.prepare("DELETE FROM webhook_events WHERE id = ?").bind(`paypal:${event.id}`).run();
    throw err;
  }
  await finishEvent(ctx, "paypal", event.id, outcome);
  return json({ ok: true, outcome });
}

const saleByCapture = (ctx, captureId) => ctx.db.prepare("SELECT * FROM sales WHERE channel = 'paypal' AND external_id = ?").bind(captureId).first();

async function setSale(ctx, sale, fields, kind, detail) {
  const cols = Object.keys(fields);
  await ctx.db
    .prepare(`UPDATE sales SET ${cols.map((c) => `${c} = ?`).join(", ")}, updated_at = ? WHERE id = ?`)
    .bind(...cols.map((c) => fields[c]), ctx.now(), sale.id)
    .run();
  await saleEvent(ctx, sale.id, kind, detail);
}

async function applyPayPalEvent(ctx, pp, type, res) {
  if (type === "PAYMENT.CAPTURE.COMPLETED" || type === "PAYMENT.CAPTURE.PENDING" || type === "PAYMENT.CAPTURE.DENIED") {
    let sale = await saleByCapture(ctx, res.id);
    if (!sale) {
      // Webhook arrived before (or instead of) the browser's capture call.
      const orderId = res.supplementary_data?.related_ids?.order_id;
      const order = orderId && (await ctx.db.prepare("SELECT * FROM orders WHERE id = ?").bind(orderId).first());
      if (!order) return "ignored: not an order this store created";
      sale = await recordPayPalOrder(ctx, order, await pp.getOrder(orderId));
      return `recorded sale ${sale.id} (${sale.status})`;
    }
    const status = { "PAYMENT.CAPTURE.COMPLETED": "completed", "PAYMENT.CAPTURE.PENDING": "pending", "PAYMENT.CAPTURE.DENIED": "denied" }[type];
    if (sale.status === "pending" || (status === "denied" && sale.status === "completed")) {
      await setSale(ctx, sale, { status }, `webhook:${type}`, `capture ${res.id}`);
      if (status === "denied") await revokeGrants(ctx, sale.id);
      if (status === "completed") await setOrderStatus(ctx, sale.order_id, "captured");
      return `sale ${sale.id} -> ${status}`;
    }
    return `sale ${sale.id} unchanged (${sale.status})`;
  }
  if (type === "PAYMENT.CAPTURE.REFUNDED") {
    const up = (res.links || []).find((l) => l.rel === "up");
    const captureId = up ? up.href.split("/").filter(Boolean).pop() : null;
    const sale = captureId && (await saleByCapture(ctx, captureId));
    if (!sale) return "ignored: unknown capture";
    const refunded = sale.refunded_cents + (res.amount?.value ? toCents(res.amount.value) : 0);
    const status = refunded >= sale.gross_cents ? "refunded" : "partially_refunded";
    await setSale(ctx, sale, { refunded_cents: refunded, status }, "refund", `refund ${res.id}: ${res.amount?.value} ${res.amount?.currency_code}`);
    if (status === "refunded") await revokeGrants(ctx, sale.id);
    return `sale ${sale.id} -> ${status}`;
  }
  if (type === "PAYMENT.CAPTURE.REVERSED") {
    const sale = await saleByCapture(ctx, res.id);
    if (!sale) return "ignored: unknown capture";
    await setSale(ctx, sale, { status: "reversed", refunded_cents: sale.gross_cents }, "reversal", `capture ${res.id} reversed`);
    await revokeGrants(ctx, sale.id);
    return `sale ${sale.id} -> reversed`;
  }
  if (type.startsWith("CUSTOMER.DISPUTE.")) {
    const ids = (res.disputed_transactions || []).map((t) => t.seller_transaction_id).filter(Boolean);
    const out = [];
    for (const id of ids) {
      const sale = await saleByCapture(ctx, id);
      if (!sale) continue;
      const detail = `dispute ${res.dispute_id || ""} ${res.reason || ""} ${res.status || ""} ${res.dispute_outcome?.outcome_code || ""}`.trim();
      if (type === "CUSTOMER.DISPUTE.CREATED") {
        await setSale(ctx, sale, { status: "disputed" }, "dispute:created", detail);
        await revokeGrants(ctx, sale.id);
      } else if (type === "CUSTOMER.DISPUTE.RESOLVED") {
        const won = res.dispute_outcome?.outcome_code === "RESOLVED_SELLER_FAVOUR";
        await setSale(ctx, sale, won ? { status: "completed" } : { status: "reversed", refunded_cents: sale.gross_cents }, "dispute:resolved", detail);
      } else {
        await saleEvent(ctx, sale.id, "dispute:updated", detail);
      }
      out.push(sale.id);
    }
    return out.length ? `dispute recorded on sale ${out.join(",")}` : "ignored: unknown transaction";
  }
  return "ignored: event type not used";
}

// Payhip webhooks (https://help.payhip.com/article/115-webhooks): the payload's
// `signature` is SHA-256 of the store's Payhip API key.
async function payhipWebhook(ctx, request) {
  const body = await readJson(request, 100_000);
  if (!ctx.env.PAYHIP_API_KEY) throw new HttpError(503, "Payhip webhook not configured");
  if (!(await safeEqual(String(body.signature || ""), await sha256Hex(ctx.env.PAYHIP_API_KEY)))) throw new HttpError(401, "signature verification failed");
  if (!body.id || !["paid", "refunded"].includes(body.type)) return json({ ok: true, outcome: "ignored" });
  if (!(await claimEvent(ctx, "payhip", `${body.type}:${body.id}`, body.type, body.id))) return json({ ok: true, duplicate: true });

  const keys = (body.items || []).map((i) => i.product_key).filter(Boolean);
  let productId = null;
  if (keys.length) {
    const p = await ctx.db.prepare("SELECT id FROM products WHERE payhip_key = ?").bind(keys[0]).first();
    productId = p?.id || null;
  }
  const gross = Math.round(Number(body.price) || 0); // Payhip sends cents
  const t = ctx.now();
  let outcome;
  if (body.type === "paid") {
    const fee = Number.isFinite(Number(body.payhip_fee)) ? Math.round(Number(body.payhip_fee)) : null;
    const r = await ctx.db
      .prepare(
        `INSERT INTO sales (channel, external_id, product_id, gross_cents, currency, fee_cents, status, env, created_at, updated_at)
         VALUES ('payhip', ?, ?, ?, ?, ?, 'completed', 'live', ?, ?) ON CONFLICT (channel, external_id) DO NOTHING`,
      )
      .bind(String(body.id), productId, gross, String(body.currency || "").toUpperCase(), fee, t, t)
      .run();
    const sale = await ctx.db.prepare("SELECT id FROM sales WHERE channel = 'payhip' AND external_id = ?").bind(String(body.id)).first();
    if (r.meta?.changes) await saleEvent(ctx, sale.id, "payhip:paid", `Payhip sale; fee shown is Payhip's only (PayPal's fee is not in the webhook). Items: ${keys.join(",")}`);
    outcome = `recorded payhip sale ${sale.id}`;
  } else {
    const sale = await ctx.db.prepare("SELECT * FROM sales WHERE channel = 'payhip' AND external_id = ?").bind(String(body.id)).first();
    if (!sale) outcome = "ignored: unknown payhip sale";
    else {
      const refunded = Math.round(Number(body.amount_refunded) || 0);
      await setSale(ctx, sale, { refunded_cents: refunded, status: refunded >= sale.gross_cents ? "refunded" : "partially_refunded" }, "payhip:refunded", `refunded ${refunded} cents`);
      outcome = `sale ${sale.id} refunded`;
    }
  }
  await finishEvent(ctx, "payhip", `${body.type}:${body.id}`, outcome);
  return json({ ok: true, outcome });
}

// ---------------------------------------------------------------- admin API (owner's laptop only)

async function admin(ctx, request, sub, url) {
  const auth = request.headers.get("authorization") || "";
  if (!ctx.env.ADMIN_TOKEN || !auth.startsWith("Bearer ") || !(await safeEqual(auth.slice(7), ctx.env.ADMIN_TOKEN))) throw new HttpError(401, "unauthorised");
  const m = request.method;
  let r;
  if (sub === "health" && m === "GET") {
    const n = await ctx.db.prepare("SELECT COUNT(*) AS n FROM products WHERE active = 1").first();
    return json({ ok: true, paypal_env: paypalEnv(ctx.env), active_products: n?.n || 0, time: ctx.now() });
  }
  if ((r = sub.match(/^products\/([a-z0-9-]+)$/)) && m === "PUT") {
    if (!ID_RE.test(r[1])) throw new HttpError(400, "bad product id");
    const b = await readJson(request);
    const files = Array.isArray(b.files) ? b.files : [];
    for (const f of files) if (!FILE_RE.test(String(f.name || ""))) throw new HttpError(400, `bad file name ${f.name}`);
    let cents;
    try {
      cents = toCents(b.price);
    } catch {
      throw new HttpError(400, "bad price");
    }
    if (cents < 100 || cents > 100000) throw new HttpError(400, "price out of range");
    const currency = String(b.currency || "").toUpperCase();
    if (!/^[A-Z]{3}$/.test(currency)) throw new HttpError(400, "bad currency");
    await ctx.db
      .prepare(
        `INSERT INTO products (id, title, price_cents, currency, active, files_json, payhip_key, payhip_url, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT (id) DO UPDATE SET title = excluded.title, price_cents = excluded.price_cents, currency = excluded.currency, active = excluded.active,
         files_json = excluded.files_json, payhip_key = excluded.payhip_key, payhip_url = excluded.payhip_url, updated_at = excluded.updated_at`,
      )
      .bind(r[1], String(b.title || r[1]).slice(0, 200), cents, currency, b.active === false ? 0 : 1,
        JSON.stringify(files.map((f) => ({ name: f.name, label: String(f.label || f.name).slice(0, 60) }))), b.payhip_key || null, b.payhip_url || null, ctx.now())
      .run();
    return json({ ok: true, id: r[1], price: fromCents(cents), currency });
  }
  if ((r = sub.match(/^files\/([a-z0-9-]+)\/([^/]+)$/)) && m === "PUT") {
    if (!ID_RE.test(r[1]) || !FILE_RE.test(r[2])) throw new HttpError(400, "bad file path");
    const data = await request.arrayBuffer();
    if (data.byteLength === 0 || data.byteLength > MAX_FILE_BYTES) throw new HttpError(413, "file must be 1 byte to 25 MiB");
    const head = new Uint8Array(data.slice(0, 5));
    if (!fileType(r[2]).magic.every((b, i) => head[i] === b)) throw new HttpError(400, "only real PDF or ZIP files are accepted");
    await ctx.env.FILES.put(`file/${r[1]}/${r[2]}`, data);
    return json({ ok: true, bytes: data.byteLength });
  }
  if (sub === "sales" && m === "GET") {
    const after = Number(url.searchParams.get("after_id") || 0);
    const limit = Math.min(500, Number(url.searchParams.get("limit") || 500));
    // Buyer emails stay on the server (needed only for download recovery).
    const rows = await ctx.db
      .prepare(
        `SELECT id, channel, external_id, order_id, product_id, gross_cents, currency, fee_cents, net_cents, refunded_cents, status, buyer_country, env, created_at, updated_at
         FROM sales WHERE id > ? ORDER BY id LIMIT ?`,
      )
      .bind(after, limit)
      .all();
    return json({ sales: rows.results || [] });
  }
  if (sub === "sale-events" && m === "GET") {
    const after = Number(url.searchParams.get("after_id") || 0);
    const rows = await ctx.db.prepare("SELECT * FROM sale_events WHERE id > ? ORDER BY id LIMIT 500").bind(after).all();
    return json({ events: rows.results || [] });
  }
  throw new HttpError(404, "not found");
}
