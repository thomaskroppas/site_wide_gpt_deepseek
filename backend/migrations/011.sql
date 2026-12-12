ALTER TABLE order_items ADD COLUMN client_domain VARCHAR(255);
UPDATE order_items SET client_domain = (SELECT domain FROM sites WHERE sites.id = order_items.site_id);
