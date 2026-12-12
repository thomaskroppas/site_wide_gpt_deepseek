ALTER TABLE users ADD COLUMN display_name VARCHAR(255);
ALTER TABLE users ADD COLUMN last_login TIMESTAMP;
ALTER TABLE users ADD COLUMN theme VARCHAR(8);
CREATE TABLE sessions (
    token_hash VARCHAR(64) PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TIMESTAMP NOT NULL, last_active TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL, revoked_at TIMESTAMP
);
CREATE INDEX ix_sessions_user ON sessions(user_id);
CREATE TABLE login_challenges (
    token_hash VARCHAR(64) PRIMARY KEY,
    browser_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMP NOT NULL,
    telegram_id VARCHAR(64), username VARCHAR(255), display_name VARCHAR(255),
    state VARCHAR(16) NOT NULL
);
