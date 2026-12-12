CREATE TABLE integrations (
	key VARCHAR(32) NOT NULL,
	encrypted_token TEXT,
	state_hash VARCHAR(64),
	state_session VARCHAR(64),
	state_expires TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (key)
);

CREATE TABLE outbox_jobs (
	key VARCHAR(180) NOT NULL,
	kind VARCHAR(32) NOT NULL,
	payload JSON NOT NULL,
	due TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	state VARCHAR(16) NOT NULL,
	attempts INTEGER NOT NULL,
	error VARCHAR(64),
	PRIMARY KEY (key)
);

CREATE INDEX ix_outbox_jobs_due ON outbox_jobs (due);

CREATE INDEX ix_outbox_jobs_kind ON outbox_jobs (kind);

CREATE TABLE promo_codes (
	code VARCHAR(64) NOT NULL,
	active BOOLEAN NOT NULL,
	expires_at TIMESTAMP WITHOUT TIME ZONE,
	max_uses INTEGER NOT NULL,
	percentage BOOLEAN,
	value NUMERIC(12, 2) NOT NULL,
	cap NUMERIC(12, 2),
	PRIMARY KEY (code)
);

CREATE TABLE promo_redemptions (
	code VARCHAR(64) NOT NULL,
	user_id INTEGER NOT NULL,
	order_id INTEGER NOT NULL,
	PRIMARY KEY (code, user_id),
	FOREIGN KEY(code) REFERENCES promo_codes (code),
	FOREIGN KEY(user_id) REFERENCES users (id),
	UNIQUE (order_id),
	FOREIGN KEY(order_id) REFERENCES orders (id)
);
