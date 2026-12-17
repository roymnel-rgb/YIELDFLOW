// Minimal PayPal REST client (Orders v2, Webhooks v1) for the store worker.
// Official endpoints only, called server-side with OAuth client credentials.
// Docs: https://developer.paypal.com/api/rest/ and
// https://developer.paypal.com/docs/api/webhooks/v1/ (verify-webhook-signature).

export const PAYPAL_BASES = {
  sandbox: "https://api-m.sandbox.paypal.com",
  live: "https://api-m.paypal.com",
};

export class PayPalError extends Error {
  constructor(status, body) {
    super(`PayPal HTTP ${status}: ${JSON.stringify(body).slice(0, 500)}`);
    this.status = status;
    this.body = body;
  }
  get issue() {
    return this.body?.details?.[0]?.issue || this.body?.name || "";
  }
}

export function paypalEnv(env) {
  // Live only when the owner set PAYPAL_ENV=live AND LIVE_PAYMENTS_ENABLED=yes.
  return env.PAYPAL_ENV === "live" && env.LIVE_PAYMENTS_ENABLED === "yes" ? "live" : "sandbox";
}

export function paypalBase(env) {
  const mode = paypalEnv(env);
  // A test-only override (local mock server) is never honoured in live mode.
  if (mode === "sandbox" && env.PAYPAL_API_BASE) return env.PAYPAL_API_BASE.replace(/\/$/, "");
  return PAYPAL_BASES[mode];
}

const tokenCache = new Map(); // per isolate: base|client -> {token, exp}

export class PayPal {
  constructor(env, fetchImpl = fetch, clock = Date.now) {
    this.base = paypalBase(env);
    this.clientId = env.PAYPAL_CLIENT_ID;
    this.secret = env.PAYPAL_CLIENT_SECRET;
    this.webhookId = env.PAYPAL_WEBHOOK_ID;
    this.fetch = fetchImpl;
    this.clock = clock;
    if (!this.clientId || !this.secret) throw new Error("PayPal credentials are not configured");
  }

  async token() {
    const key = `${this.base}|${this.clientId}`;
    const hit = tokenCache.get(key);
    if (hit && hit.exp > this.clock() + 60_000) return hit.token;
    const res = await this.fetch(`${this.base}/v1/oauth2/token`, {
      method: "POST",
      headers: {
        authorization: "Basic " + btoa(`${this.clientId}:${this.secret}`),
        "content-type": "application/x-www-form-urlencoded",
      },
      body: "grant_type=client_credentials",
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok || !body.access_token) throw new PayPalError(res.status, body);
    tokenCache.set(key, { token: body.access_token, exp: this.clock() + (body.expires_in || 300) * 1000 });
    return body.access_token;
  }

  async call(method, path, { body, rawBody, requestId } = {}) {
    const headers = { authorization: `Bearer ${await this.token()}`, "content-type": "application/json", prefer: "return=representation" };
    if (requestId) headers["paypal-request-id"] = requestId;
    const res = await this.fetch(`${this.base}${path}`, {
      method,
      headers,
      body: rawBody !== undefined ? rawBody : body !== undefined ? JSON.stringify(body) : undefined,
    });
    const out = await res.json().catch(() => ({}));
    if (!res.ok) throw new PayPalError(res.status, out);
    return out;
  }

  createOrder({ productId, title, cents, currency, brand, requestId }) {
    const value = `${Math.trunc(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
    return this.call("POST", "/v2/checkout/orders", {
      requestId,
      body: {
        intent: "CAPTURE",
        purchase_units: [
          {
            reference_id: productId,
            custom_id: productId,
            description: title.slice(0, 127),
            amount: { currency_code: currency, value, breakdown: { item_total: { currency_code: currency, value } } },
            items: [{ name: title.slice(0, 127), quantity: "1", category: "DIGITAL_GOODS", unit_amount: { currency_code: currency, value } }],
          },
        ],
        payment_source: {
          paypal: { experience_context: { shipping_preference: "NO_SHIPPING", user_action: "PAY_NOW", brand_name: (brand || "").slice(0, 127) || undefined } },
        },
      },
    });
  }

  getOrder(id) {
    return this.call("GET", `/v2/checkout/orders/${encodeURIComponent(id)}`);
  }

  captureOrder(id) {
    // Same request id on every retry, so PayPal never captures twice.
    return this.call("POST", `/v2/checkout/orders/${encodeURIComponent(id)}/capture`, { requestId: `capture-${id}`, rawBody: "{}" });
  }

  // Postback verification. The event is spliced in as the exact bytes PayPal
  // sent: re-serialising parsed JSON can change it and break verification.
  async verifyWebhook(headers, rawEvent) {
    if (!this.webhookId) throw new Error("PAYPAL_WEBHOOK_ID is not configured");
    const h = (n) => headers.get(n);
    const fields = {
      auth_algo: h("paypal-auth-algo"),
      cert_url: h("paypal-cert-url"),
      transmission_id: h("paypal-transmission-id"),
      transmission_sig: h("paypal-transmission-sig"),
      transmission_time: h("paypal-transmission-time"),
      webhook_id: this.webhookId,
    };
    if (Object.values(fields).some((v) => !v)) return false;
    const prefix = JSON.stringify(fields).slice(0, -1);
    const out = await this.call("POST", "/v1/notifications/verify-webhook-signature", {
      rawBody: `${prefix},"webhook_event":${rawEvent}}`,
    });
    return out.verification_status === "SUCCESS";
  }
}
