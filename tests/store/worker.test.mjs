// Store worker tests. All data below is TEST FIXTURE data (fake PayPal, fake
// D1/KV); none of it is real sales or revenue.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { handle } from "../../src/yieldflow/storeworker/index.js";
import { PayPal, paypalBase } from "../../src/yieldflow/storeworker/paypal.js";
import { ADMIN, FakePayPal, PDF_BYTES, makeEnv } from "./fakes.mjs";

const BASE = "https://store.test";

function setup(envOverrides = {}) {
  const env = makeEnv(envOverrides);
  const pp = new FakePayPal();
  let now = Date.parse("2026-12-16T12:00:00Z");
  const clock = () => now;
  const call = (method, path, { body, headers = {}, raw } = {}) =>
    handle(
      new Request(BASE + path, {
        method,
        headers: { "content-type": "application/json", ...headers },
        body: raw !== undefined ? raw : body !== undefined ? (body instanceof Uint8Array ? body : JSON.stringify(body)) : undefined,
      }),
      env,
      { fetch: pp.fetch, clock },
    );
  const adminCall = (method, path, opts = {}) => call(method, path, { ...opts, headers: { authorization: `Bearer ${ADMIN}`, ...(opts.headers || {}) } });
  return { env, pp, call, adminCall, advance: (ms) => (now += ms) };
}

async function publish(t, id = "garden-checklist", price = "4.99") {
  let r = await t.adminCall("PUT", `/api/admin/files/${id}/${id}-a4.pdf`, { body: PDF_BYTES });
  assert.equal(r.status, 200, await r.clone().text());
  r = await t.adminCall("PUT", `/api/admin/products/${id}`, {
    body: { title: "Garden Checklist", price, currency: "USD", files: [{ name: `${id}-a4.pdf`, label: "A4" }], payhip_url: "https://payhip.com/b/AbC1", payhip_key: "AbC1" },
  });
  assert.equal(r.status, 200, await r.clone().text());
}

async function buy(t, id = "garden-checklist", tamper = {}) {
  const c = await (await t.call("POST", "/api/orders", { body: { product_id: id, price: "0.01", ...tamper } })).json();
  const r = await t.call("POST", `/api/orders/${c.id}/capture`, { body: { claim: c.claim } });
  return { order: c, res: r, body: await r.json() };
}

const webhookHeaders = {
  "paypal-auth-algo": "SHA256withRSA",
  "paypal-cert-url": "https://api.sandbox.paypal.com/v1/notifications/certs/CERT-TEST",
  "paypal-transmission-id": "tx-1",
  "paypal-transmission-sig": "sig",
  "paypal-transmission-time": "2026-12-16T12:00:00Z",
};

test("full purchase: price from server, fees recorded, secure limited download", async () => {
  const t = setup();
  await publish(t);
  const { body, order } = await buy(t);
  assert.equal(body.status, "completed");
  assert.match(body.download_url, /^\/d\/[A-Za-z0-9_-]{40,}$/);

  // The browser's "price: 0.01" was ignored: PayPal was asked for 4.99.
  const created = JSON.parse(t.pp.calls.find((c) => c.path === "/v2/checkout/orders").body);
  assert.equal(created.purchase_units[0].amount.value, "4.99");
  assert.equal(created.purchase_units[0].items[0].category, "DIGITAL_GOODS");

  const [sale] = t.env.DB.rows("SELECT * FROM sales");
  assert.equal(sale.gross_cents, 499);
  assert.equal(sale.fee_cents, 66);
  assert.equal(sale.net_cents, 433);
  assert.equal(sale.status, "completed");
  assert.equal(sale.env, "sandbox");
  assert.equal(sale.order_id, order.id);

  // Only the hash of the token is stored.
  const token = body.download_url.split("/").pop();
  const [grant] = t.env.DB.rows("SELECT * FROM grants");
  assert.equal(grant.token_hash, createHash("sha256").update(token).digest("hex"));

  const page = await t.call("GET", body.download_url);
  assert.equal(page.status, 200);
  assert.match(await page.text(), /Garden Checklist/);
  const file = await t.call("GET", `${body.download_url}/0`);
  assert.equal(file.status, 200);
  assert.equal(file.headers.get("content-type"), "application/pdf");
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), PDF_BYTES);
  await t.call("GET", `${body.download_url}/0`);
  await t.call("GET", `${body.download_url}/0`);
  assert.equal((await t.call("GET", `${body.download_url}/0`)).status, 404, "max downloads (3) enforced");
});

test("guessed or expired links do not download", async () => {
  const t = setup();
  await publish(t);
  const { body } = await buy(t);
  assert.equal((await t.call("GET", "/d/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/0")).status, 404);
  t.advance(8 * 86400_000);
  assert.equal((await t.call("GET", `${body.download_url}/0`)).status, 404, "expired after DOWNLOAD_DAYS");
});

test("capture needs the browser's claim secret", async () => {
  const t = setup();
  await publish(t);
  const c = await (await t.call("POST", "/api/orders", { body: { product_id: "garden-checklist" } })).json();
  const r = await t.call("POST", `/api/orders/${c.id}/capture`, { body: { claim: "wrong" } });
  assert.equal(r.status, 403);
  assert.equal(t.pp.count(/capture$/), 0);
});

test("retrying capture never charges twice and returns a link", async () => {
  const t = setup();
  await publish(t);
  const { order } = await buy(t);
  const again = await t.call("POST", `/api/orders/${order.id}/capture`, { body: { claim: order.claim } });
  assert.equal(again.status, 200);
  assert.equal((await again.json()).status, "completed");
  assert.equal(t.pp.count(/capture$/), 1);
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 1);
  // capture used a stable PayPal-Request-Id for idempotency
  assert.equal(t.pp.calls.find((c) => /capture$/.test(c.path)).headers["paypal-request-id"], `capture-${order.id}`);
});

test("ORDER_ALREADY_CAPTURED from PayPal is recorded once, not as an error", async () => {
  const t = setup();
  await publish(t);
  t.pp.alreadyCapturedOnce = true;
  const { body } = await buy(t);
  assert.equal(body.status, "completed");
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 1);
});

test("amount mismatch is recorded for review and not delivered", async () => {
  const t = setup();
  await publish(t);
  t.pp.capturedAmountOverride = "0.50";
  const { body } = await buy(t);
  assert.equal(body.status, "review");
  assert.equal(body.download_url, undefined);
  const [sale] = t.env.DB.rows("SELECT * FROM sales");
  assert.equal(sale.status, "mismatch");
  assert.match(t.env.DB.rows("SELECT detail FROM sale_events")[0].detail, /NOT DELIVERED/);
});

test("buyers in routed countries are sent to Payhip before any money is taken", async () => {
  const t = setup();
  await publish(t);
  t.pp.payerCountry = "DE";
  const { res, body } = await buy(t);
  assert.equal(res.status, 409);
  assert.equal(body.region, true);
  assert.equal(body.payhip_url, "https://payhip.com/b/AbC1");
  assert.equal(t.pp.count(/capture$/), 0);
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 0);
});

test("inactive or unknown products cannot be bought", async () => {
  const t = setup();
  assert.equal((await t.call("POST", "/api/orders", { body: { product_id: "nope" } })).status, 404);
  assert.equal((await t.call("POST", "/api/orders", { body: { product_id: "../etc" } })).status, 400);
});

test("pending captures are not delivered until PayPal confirms", async () => {
  const t = setup();
  await publish(t);
  t.pp.captureStatus = "PENDING";
  const { body, order } = await buy(t);
  assert.equal(body.status, "pending");
  assert.equal(t.env.DB.rows("SELECT * FROM grants").length, 0);
  const capId = t.env.DB.rows("SELECT external_id FROM sales")[0].external_id;
  const ev = { id: "WH-1", event_type: "PAYMENT.CAPTURE.COMPLETED", resource: { id: capId, status: "COMPLETED" } };
  const w = await t.call("POST", "/api/webhooks/paypal", { raw: JSON.stringify(ev), headers: webhookHeaders });
  assert.equal(w.status, 200);
  const rec = await t.call("POST", "/api/recover", { body: { order_id: order.id, email: "Buyer@Example.test" } });
  assert.equal(rec.status, 200);
  assert.match((await rec.json()).download_url, /^\/d\//);
});

test("webhooks: signature checked, duplicates ignored, refund revokes downloads", async () => {
  const t = setup();
  await publish(t);
  const { body } = await buy(t);
  const capId = t.env.DB.rows("SELECT external_id FROM sales")[0].external_id;
  const refund = { id: "WH-R1", event_type: "PAYMENT.CAPTURE.REFUNDED",
    resource: { id: "REF1", amount: { value: "4.99", currency_code: "USD" }, links: [{ rel: "up", href: `https://api.sandbox.paypal.com/v2/payments/captures/${capId}` }] } };
  const raw = JSON.stringify(refund, null, 1); // odd formatting must be passed through untouched

  t.pp.webhookValid = false;
  assert.equal((await t.call("POST", "/api/webhooks/paypal", { raw, headers: webhookHeaders })).status, 401);
  assert.equal(t.env.DB.rows("SELECT status FROM sales")[0].status, "completed");
  assert.equal((await t.call("POST", "/api/webhooks/paypal", { raw })).status, 401, "missing headers rejected");

  t.pp.webhookValid = true;
  const w1 = await t.call("POST", "/api/webhooks/paypal", { raw, headers: webhookHeaders });
  assert.equal(w1.status, 200);
  const verify = t.pp.calls.filter((c) => c.path.endsWith("verify-webhook-signature")).pop();
  assert.ok(verify.body.endsWith(`"webhook_event":${raw}}`), "raw event bytes are sent for verification");
  assert.equal(JSON.parse(verify.body).webhook_id, "TESTWEBHOOK");

  const w2 = await (await t.call("POST", "/api/webhooks/paypal", { raw, headers: webhookHeaders })).json();
  assert.equal(w2.duplicate, true);
  const [sale] = t.env.DB.rows("SELECT * FROM sales");
  assert.equal(sale.status, "refunded");
  assert.equal(sale.refunded_cents, 499, "refund counted once despite duplicate delivery");
  assert.equal((await t.call("GET", `${body.download_url}/0`)).status, 404);
});

test("partial refund keeps access; dispute revokes it and is logged", async () => {
  const t = setup();
  await publish(t);
  const { body } = await buy(t);
  const capId = t.env.DB.rows("SELECT external_id FROM sales")[0].external_id;
  const partial = { id: "WH-P", event_type: "PAYMENT.CAPTURE.REFUNDED",
    resource: { id: "REF2", amount: { value: "1.00", currency_code: "USD" }, links: [{ rel: "up", href: `https://x/v2/payments/captures/${capId}` }] } };
  await t.call("POST", "/api/webhooks/paypal", { raw: JSON.stringify(partial), headers: webhookHeaders });
  assert.equal(t.env.DB.rows("SELECT status FROM sales")[0].status, "partially_refunded");

  const dispute = { id: "WH-D", event_type: "CUSTOMER.DISPUTE.CREATED",
    resource: { dispute_id: "PP-D-1", reason: "MERCHANDISE_OR_SERVICE_NOT_RECEIVED", status: "OPEN", disputed_transactions: [{ seller_transaction_id: capId }] } };
  await t.call("POST", "/api/webhooks/paypal", { raw: JSON.stringify(dispute), headers: webhookHeaders });
  assert.equal(t.env.DB.rows("SELECT status FROM sales")[0].status, "disputed");
  assert.equal((await t.call("GET", `${body.download_url}/0`)).status, 404);
  const kinds = t.env.DB.rows("SELECT kind FROM sale_events").map((r) => r.kind);
  assert.deepEqual(kinds, ["capture:COMPLETED", "refund", "dispute:created"]);
});

test("webhook arriving before the browser's capture still records the sale once", async () => {
  const t = setup();
  await publish(t);
  const c = await (await t.call("POST", "/api/orders", { body: { product_id: "garden-checklist" } })).json();
  // PayPal captured (e.g. buyer closed the tab right after paying)
  const o = t.pp.orders.get(c.id);
  o.captured = t.pp.makeCapture(o);
  const ev = { id: "WH-C", event_type: "PAYMENT.CAPTURE.COMPLETED", resource: { id: o.captured.id, status: "COMPLETED", supplementary_data: { related_ids: { order_id: c.id } } } };
  await t.call("POST", "/api/webhooks/paypal", { raw: JSON.stringify(ev), headers: webhookHeaders });
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 1);
  // then the browser's capture call arrives
  const r = await (await t.call("POST", `/api/orders/${c.id}/capture`, { body: { claim: c.claim } })).json();
  assert.equal(r.status, "completed");
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 1);
});

test("webhooks for orders this store did not create are ignored", async () => {
  const t = setup();
  const ev = { id: "WH-X", event_type: "PAYMENT.CAPTURE.COMPLETED", resource: { id: "CAPX", supplementary_data: { related_ids: { order_id: "FOREIGN1" } } } };
  const r = await (await t.call("POST", "/api/webhooks/paypal", { raw: JSON.stringify(ev), headers: webhookHeaders })).json();
  assert.match(r.outcome, /ignored/);
  assert.equal(t.env.DB.rows("SELECT * FROM sales").length, 0);
});

test("download recovery needs the matching email and is rate limited", async () => {
  const t = setup();
  await publish(t);
  const { order } = await buy(t);
  assert.equal((await t.call("POST", "/api/recover", { body: { order_id: order.id, email: "someone@else.test" } })).status, 404);
  for (let i = 0; i < 9; i++) await t.call("POST", "/api/recover", { body: { order_id: order.id, email: "x@y.z" } });
  assert.equal((await t.call("POST", "/api/recover", { body: { order_id: order.id, email: "buyer@example.test" } })).status, 404, "locked after 10 attempts");
});

test("admin API requires the token and validates input", async () => {
  const t = setup();
  assert.equal((await t.call("GET", "/api/admin/health")).status, 401);
  assert.equal((await t.call("GET", "/api/admin/health", { headers: { authorization: "Bearer nope" } })).status, 401);
  assert.equal((await t.adminCall("GET", "/api/admin/health")).status, 200);
  const bad = await t.adminCall("PUT", "/api/admin/files/x-1/evil.exe", { body: PDF_BYTES });
  assert.equal(bad.status, 400);
  const notPdf = await t.adminCall("PUT", "/api/admin/files/x-1/x.pdf", { body: new TextEncoder().encode("hello") });
  assert.equal(notPdf.status, 400);
  const notZip = await t.adminCall("PUT", "/api/admin/files/x-1/x.zip", { body: PDF_BYTES });
  assert.equal(notZip.status, 400);
  const zip = await t.adminCall("PUT", "/api/admin/files/x-1/x-editable.zip", { body: new Uint8Array([0x50, 0x4b, 0x03, 0x04, 1, 2, 3]) });
  assert.equal(zip.status, 200);
  const price = await t.adminCall("PUT", "/api/admin/products/x-1", { body: { title: "X", price: "-1", currency: "USD" } });
  assert.equal(price.status, 400);
});

test("price updates apply to the next checkout and the public product endpoint", async () => {
  const t = setup();
  await publish(t, "garden-checklist", "4.99");
  await publish(t, "garden-checklist", "3.49");
  const p = await (await t.call("GET", "/api/products/garden-checklist")).json();
  assert.equal(p.price, "3.49");
  await buy(t);
  const created = JSON.parse(t.pp.calls.find((c) => c.path === "/v2/checkout/orders").body);
  assert.equal(created.purchase_units[0].amount.value, "3.49");
});

test("sales export for the laptop leaves out buyer emails", async () => {
  const t = setup();
  await publish(t);
  await buy(t);
  const out = await (await t.adminCall("GET", "/api/admin/sales?after_id=0")).json();
  assert.equal(out.sales.length, 1);
  assert.equal(out.sales[0].buyer_email, undefined);
  assert.equal(out.sales[0].gross_cents, 499);
});

test("Payhip webhook: signature, sale recorded once, refund", async () => {
  const t = setup();
  await publish(t);
  const sig = createHash("sha256").update("test-payhip-key").digest("hex");
  const paid = { id: "PH-1", type: "paid", price: 499, currency: "usd", payhip_fee: 25, items: [{ product_key: "AbC1" }], signature: sig };
  assert.equal((await t.call("POST", "/api/webhooks/payhip", { body: { ...paid, signature: "bad" } })).status, 401);
  assert.equal((await t.call("POST", "/api/webhooks/payhip", { body: paid })).status, 200);
  assert.equal((await (await t.call("POST", "/api/webhooks/payhip", { body: paid })).json()).duplicate, true);
  let [sale] = t.env.DB.rows("SELECT * FROM sales WHERE channel = 'payhip'");
  assert.equal(sale.product_id, "garden-checklist");
  assert.equal(sale.gross_cents, 499);
  assert.equal(sale.fee_cents, 25);
  await t.call("POST", "/api/webhooks/payhip", { body: { ...paid, type: "refunded", amount_refunded: 499 } });
  [sale] = t.env.DB.rows("SELECT * FROM sales WHERE channel = 'payhip'");
  assert.equal(sale.status, "refunded");
});

test("live PayPal needs two explicit switches; test override ignored in live", () => {
  assert.equal(paypalBase({ PAYPAL_ENV: "live" }), "https://api-m.sandbox.paypal.com");
  assert.equal(paypalBase({ PAYPAL_ENV: "live", LIVE_PAYMENTS_ENABLED: "yes", PAYPAL_API_BASE: "http://127.0.0.1:1" }), "https://api-m.paypal.com");
  assert.equal(paypalBase({ PAYPAL_API_BASE: "http://127.0.0.1:9/" }), "http://127.0.0.1:9");
  assert.throws(() => new PayPal({}), /not configured/);
});

test("test store pages are marked noindex", async () => {
  const t = setup({ ASSETS: { fetch: async () => new Response("<html>store</html>", { headers: { "content-type": "text/html" } }) } });
  const r = await t.call("GET", "/index.html");
  assert.equal(r.headers.get("x-robots-tag"), "noindex");
});
