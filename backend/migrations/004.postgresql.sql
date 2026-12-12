CREATE TABLE suppliers (
	id SERIAL NOT NULL,
	name VARCHAR(255) NOT NULL,
	contact VARCHAR(255),
	note TEXT,
	priority INTEGER NOT NULL,
	active BOOLEAN NOT NULL,
	PRIMARY KEY (id)
);

CREATE TABLE carts (
	user_id INTEGER NOT NULL,
	version INTEGER NOT NULL,
	content JSON NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (user_id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE TABLE projects (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	name VARCHAR(255) NOT NULL,
	anchors JSON NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_projects_user_id ON projects (user_id);

CREATE TABLE supplier_offers (
	supplier_id INTEGER NOT NULL,
	site_id INTEGER NOT NULL,
	price NUMERIC(14, 4) NOT NULL,
	active BOOLEAN NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (supplier_id, site_id),
	FOREIGN KEY(supplier_id) REFERENCES suppliers (id),
	FOREIGN KEY(site_id) REFERENCES sites (id)
);

CREATE INDEX ix_supplier_offers_site_id ON supplier_offers (site_id);

CREATE TABLE supplier_batches (
	id VARCHAR(36) NOT NULL,
	order_id INTEGER NOT NULL,
	supplier_id INTEGER NOT NULL,
	algorithm VARCHAR(1) NOT NULL,
	title VARCHAR(128) NOT NULL,
	folder VARCHAR(7) NOT NULL,
	file_id VARCHAR(200),
	sheet_state VARCHAR(32),
	synced_at TIMESTAMP WITHOUT TIME ZONE,
	handed_at TIMESTAMP WITHOUT TIME ZONE,
	payout_hash VARCHAR(64),
	payout_amount NUMERIC(16, 4),
	payout_at TIMESTAMP WITHOUT TIME ZONE,
	payout_comment TEXT,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id),
	UNIQUE (folder, title),
	FOREIGN KEY(order_id) REFERENCES orders (id),
	FOREIGN KEY(supplier_id) REFERENCES suppliers (id)
);

CREATE TABLE assignments (
	item_id INTEGER NOT NULL,
	batch_id VARCHAR(36) NOT NULL,
	cost NUMERIC(14, 4) NOT NULL,
	original JSON NOT NULL,
	observed JSON,
	approved_domain VARCHAR(255),
	row_no INTEGER,
	disputed BOOLEAN,
	reported_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (item_id),
	FOREIGN KEY(item_id) REFERENCES order_items (id),
	FOREIGN KEY(batch_id) REFERENCES supplier_batches (id)
);

CREATE INDEX ix_assignments_batch_id ON assignments (batch_id);
