// TEST FIXTURES ONLY. In-memory stand-ins for Cloudflare D1/KV and a fake
// PayPal API, so the store worker can be tested without any network or
// account. Nothing here is real sales data.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
export const WORKER_DIR = join(here, "..", "..", "src", "yieldflow", "storeworker");

class Stmt {
  constructor(db, sql) {
    this.db = db;
    this.sql = sql;
    this.args = [];
  }
  bind(...args) {
    const s = new Stmt(this.db, this.sql);
    s.args = args.map((a) => (a === undefined ? null : a));
    return s;
  }
  async first() {
    const row = this.db.prepare(this.sql).get(...this.args);
    return row ? { ...row } : null;
  }
  async all() {
    return { results: this.db.prepare(this.sql).all(...this.args).map((r) => ({ ...r })) };
  }
  async run() {
    const info = this.db.prepare(this.sql).run(...this.args);
    return { meta: { changes: Number(info.changes) } };
  }
}

export class FakeD1 {
  constructor() {
    this.db = new DatabaseSync(":memory:");
    this.db.exec(readFileSync(join(WORKER_DIR, "schema.sql"), "utf8"));
  }
  prepare(sql) {
    return new Stmt(this.db, sql);
  }
  rows(sql, ...args) {
    return this.db.prepare(sql).all(...args).map((r) => ({ ...r }));
  }
}

export class FakeKV {
  constructor() {
    this.map = new Map();
  }
  async put(key, value) {
    this.map.set(key, new Uint8Array(value));
  }
  async get(key) {
    const v = this.map.get(key);
    return v ? new Blob([v]).stream() : null;
  }
}

// A fake PayPal REST API with just enough behaviour for the store's flows.
export class FakePayPal {
  constructor() {
    this.orders = new Map();
    this.calls = [];
    this.n = 0;
    this.webhookValid = true;
    this.payerCountry = "US";
    this.payerEmail = "buyer@example.test";
    this.captureStatus = "COMPLETED";
    this.capturedAmountOverride = null;
    this.alreadyCapturedOnce = false;
  }
  fetch = async (url, init = {}) => {
    const u = new URL(url);
    const path = u.pathname;
    const body = init.body ? init.body : "";
    this.calls.push({ method: init.method || "GET", path, body, headers: init.headers || {} });
    const res = (status, obj) => new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json" } });
    if (path === "/v1/oauth2/token") return res(200, { access_token: "TEST-TOKEN", expires_in: 3600 });
    if (path === "/v2/checkout/orders" && init.method === "POST") {
      const req = JSON.parse(body);
      const id = `TESTORDER${++this.n}XYZ`;
      this.orders.set(id, { id, status: "CREATED", req, captured: null });
      return res(201, { id, status: "CREATED" });
    }
    let m = path.match(/^\/v2\/checkout\/orders\/([^/]+)\/capture$/);
    if (m) {
      const o = this.orders.get(m[1]);
      if (!o) return res(404, { name: "RESOURCE_NOT_FOUND" });
      if (o.captured || this.alreadyCapturedOnce) {
        if (!o.captured) o.captured = this.makeCapture(o);
        return res(422, { name: "UNPROCESSABLE_ENTITY", details: [{ issue: "ORDER_ALREADY_CAPTURED" }] });
      }
      o.captured = this.makeCapture(o);
      return res(201, this.orderView(o));
    }
    m = path.match(/^\/v2\/checkout\/orders\/([^/]+)$/);
    if (m) {
      const o = this.orders.get(m[1]);
      return o ? res(200, this.orderView(o)) : res(404, { name: "RESOURCE_NOT_FOUND" });
    }
    if (path === "/v1/notifications/verify-webhook-signature") {
      JSON.parse(body); // must be valid JSON
      return res(200, { verification_status: this.webhookValid ? "SUCCESS" : "FAILURE" });
    }
    return res(404, { name: "NOT_FOUND" });
  };
  makeCapture(o) {
    const pu = o.req.purchase_units[0];
    const value = this.capturedAmountOverride || pu.amount.value;
    return { id: `TESTCAP${this.n}`, status: this.captureStatus, amount: { currency_code: pu.amount.currency_code, value },
      seller_receivable_breakdown: { gross_amount: { value }, paypal_fee: { value: "0.66" }, net_amount: { value: (Number(value) - 0.66).toFixed(2) } } };
  }
  orderView(o) {
    const pu = o.req.purchase_units[0];
    return {
      id: o.id,
      status: o.captured ? "COMPLETED" : "APPROVED",
      payer: { email_address: this.payerEmail, address: { country_code: this.payerCountry } },
      purchase_units: [{ reference_id: pu.reference_id, custom_id: pu.custom_id, amount: pu.amount, payee: { merchant_id: "TESTMERCHANT" },
        payments: o.captured ? { captures: [o.captured] } : undefined }],
    };
  }
  count(pathRe) {
    return this.calls.filter((c) => pathRe.test(c.path)).length;
  }
}

export const ADMIN = "test-admin-token-0123456789";

export function makeEnv(overrides = {}) {
  return {
    DB: new FakeD1(),
    FILES: new FakeKV(),
    PAYPAL_ENV: "sandbox",
    PAYPAL_CLIENT_ID: "test-client",
    PAYPAL_CLIENT_SECRET: "test-secret",
    PAYPAL_WEBHOOK_ID: "TESTWEBHOOK",
    ADMIN_TOKEN: ADMIN,
    PAYHIP_API_KEY: "test-payhip-key",
    STORE_NAME: "Test Store",
    ROUTE_TO_PAYHIP_COUNTRIES: "GB,DE,FR",
    DOWNLOAD_DAYS: "7",
    MAX_DOWNLOADS: "3",
    ...overrides,
  };
}

export const PDF_BYTES = new TextEncoder().encode("%PDF-1.4\n% TEST FIXTURE PDF\n%%EOF\n");
