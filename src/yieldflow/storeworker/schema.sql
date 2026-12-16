-- YieldFlow store database (Cloudflare D1, free plan). Applied by
-- `yieldflow store setup`; every statement is idempotent.
-- Amounts are integer cents. Times are ISO-8601 UTC.

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    files_json TEXT NOT NULL DEFAULT '[]',   -- [{"name": "x-a4.pdf", "label": "A4"}]
    payhip_key TEXT,
    payhip_url TEXT,
    updated_at TEXT NOT NULL
);

-- One row per PayPal order this store created. Nothing is delivered for an
-- order the store did not create itself.
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,                     -- PayPal order id
    product_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    claim_hash TEXT NOT NULL,                -- SHA-256 of the secret given only to the buyer's browser
    status TEXT NOT NULL,                    -- created | captured | pending | declined_region | failed
    env TEXT NOT NULL,                       -- sandbox | live
    recover_attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- The transaction ledger. UNIQUE(channel, external_id) makes every payment
-- count exactly once, however many times PayPal or the buyer retries.
CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,                   -- paypal | payhip
    external_id TEXT NOT NULL,               -- PayPal capture id or Payhip transaction id
    order_id TEXT,
    product_id TEXT,
    gross_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    fee_cents INTEGER,                       -- as reported by the platform, NULL if not reported
    net_cents INTEGER,
    refunded_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,                    -- completed | pending | partially_refunded | refunded | reversed | disputed | denied | mismatch
    buyer_email TEXT,                        -- PayPal sales only, used for download recovery; never synced to the laptop
    buyer_country TEXT,
    env TEXT NOT NULL,                       -- sandbox | live
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (channel, external_id)
);

-- Download rights. Only the SHA-256 of the link token is stored.
CREATE TABLE IF NOT EXISTS grants (
    token_hash TEXT PRIMARY KEY,
    sale_id INTEGER NOT NULL,
    product_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    max_downloads INTEGER NOT NULL,
    downloads INTEGER NOT NULL DEFAULT 0,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Webhook de-duplication and audit.
CREATE TABLE IF NOT EXISTS webhook_events (
    id TEXT PRIMARY KEY,                     -- "<source>:<event id>"
    source TEXT NOT NULL,
    event_type TEXT NOT NULL,
    resource_id TEXT,
    outcome TEXT,
    received_at TEXT NOT NULL
);

-- Append-only history of everything that happened to a sale.
CREATE TABLE IF NOT EXISTS sale_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER,
    kind TEXT NOT NULL,
    detail TEXT,
    at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS sales_order ON sales (order_id);
CREATE INDEX IF NOT EXISTS grants_sale ON grants (sale_id);
