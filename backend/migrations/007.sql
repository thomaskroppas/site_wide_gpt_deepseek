ALTER TABLE orders ADD COLUMN allocation VARCHAR(1);
ALTER TABLE orders ADD COLUMN auto_seed VARCHAR(32);
ALTER TABLE supplier_batches ADD COLUMN plan_cost NUMERIC(16,4);
ALTER TABLE assignments ADD COLUMN agreed_date DATE;
ALTER TABLE assignments ADD COLUMN status_review BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN avatar_data TEXT;
ALTER TABLE users ADD COLUMN avatar_updated TIMESTAMP;
CREATE TABLE assignment_history (
    row_key VARCHAR(40) PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES order_items(id),
    batch_id VARCHAR(36) NOT NULL REFERENCES supplier_batches(id),
    original JSON NOT NULL, observed JSON, row_no INTEGER NOT NULL,
    cost NUMERIC(14,4) NOT NULL, incurred NUMERIC(14,4) NOT NULL,
    reason TEXT NOT NULL, archived_at TIMESTAMP NOT NULL
);
