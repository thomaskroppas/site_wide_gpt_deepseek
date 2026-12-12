ALTER TABLE orders ADD COLUMN wallet VARCHAR(64);
ALTER TABLE orders ADD COLUMN network VARCHAR(16);
ALTER TABLE orders ADD COLUMN contract VARCHAR(64);
ALTER TABLE orders ADD COLUMN client_comment TEXT;
ALTER TABLE orders ADD COLUMN cart_version INTEGER;
CREATE UNIQUE INDEX ux_checkout_version ON orders(user_id, cart_version);
ALTER TABLE order_items ADD COLUMN scheduled_date DATE;
CREATE TABLE payment_submissions (
    order_id INTEGER NOT NULL REFERENCES orders(id), tx_hash VARCHAR(64) NOT NULL,
    result VARCHAR(32) NOT NULL, active BOOLEAN NOT NULL, submitted_at TIMESTAMP NOT NULL,
    checked_at TIMESTAMP, PRIMARY KEY(order_id, tx_hash)
);
CREATE INDEX ix_claim_hash ON payment_submissions(tx_hash, active);
CREATE TABLE audit_events (
    id VARCHAR(36) PRIMARY KEY, actor INTEGER REFERENCES users(id), action VARCHAR(64) NOT NULL,
    target VARCHAR(128) NOT NULL, detail TEXT, created_at TIMESTAMP NOT NULL
);
