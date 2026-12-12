ALTER TABLE orders ADD COLUMN unit_price NUMERIC(12,2);
CREATE TABLE payout_transfers (
    tx_hash VARCHAR(64) PRIMARY KEY,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    transfer_total NUMERIC(16,4)
);
