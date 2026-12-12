CREATE TABLE IF NOT EXISTS sites (
	id SERIAL NOT NULL,
	domain VARCHAR(255) NOT NULL,
	dr INTEGER,
	traffic INTEGER,
	country VARCHAR(64),
	language VARCHAR(64),
	category VARCHAR(128),
	is_active BOOLEAN NOT NULL,
	removed_at TIMESTAMP WITHOUT TIME ZONE,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_sites_domain ON sites (domain);

CREATE TABLE IF NOT EXISTS users (
	id SERIAL NOT NULL,
	email VARCHAR(255),
	password_hash VARCHAR(255),
	telegram_id VARCHAR(64),
	telegram_username VARCHAR(255),
	is_admin BOOLEAN NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email);

CREATE UNIQUE INDEX IF NOT EXISTS ix_users_telegram_id ON users (telegram_id);

CREATE TABLE IF NOT EXISTS orders (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	status VARCHAR(32) NOT NULL,
	mode VARCHAR(16) NOT NULL,
	links_count INTEGER NOT NULL,
	price_per_link FLOAT NOT NULL,
	total NUMERIC(12, 2) NOT NULL,
	pay_amount NUMERIC(12, 3) NOT NULL,
	tx_id VARCHAR(128),
	paid_at TIMESTAMP WITHOUT TIME ZONE,
	admin_note TEXT,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id),
	UNIQUE (tx_id)
);

CREATE INDEX IF NOT EXISTS ix_orders_user_id ON orders (user_id);

CREATE TABLE IF NOT EXISTS order_items (
	id SERIAL NOT NULL,
	order_id INTEGER NOT NULL,
	group_no INTEGER NOT NULL,
	site_id INTEGER NOT NULL,
	acceptor VARCHAR(2048) NOT NULL,
	anchor VARCHAR(512) NOT NULL,
	date_from DATE,
	date_to DATE,
	status VARCHAR(32) NOT NULL,
	placed_url VARCHAR(2048),
	PRIMARY KEY (id),
	FOREIGN KEY(order_id) REFERENCES orders (id),
	FOREIGN KEY(site_id) REFERENCES sites (id)
);

CREATE INDEX IF NOT EXISTS ix_order_items_order_id ON order_items (order_id);
