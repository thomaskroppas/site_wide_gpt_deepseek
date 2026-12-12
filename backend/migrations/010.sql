CREATE TABLE incoming_receipts (
    tx_hash VARCHAR(128) PRIMARY KEY,
    order_id INTEGER UNIQUE REFERENCES orders(id)
);
INSERT INTO incoming_receipts (tx_hash)
SELECT DISTINCT lower(trim(tx_id)) FROM orders WHERE tx_id IS NOT NULL AND trim(tx_id) <> '';
