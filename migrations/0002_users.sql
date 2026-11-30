-- Application accounts (ADR 0029 / P0-05). Passwords are Werkzeug scrypt/pbkdf2 hashes.
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_username_format CHECK (username ~ '^[A-Za-z0-9_.-]{1,64}$'),
    CONSTRAINT users_password_hash_format CHECK (
        password_hash LIKE 'scrypt:%' OR password_hash LIKE 'pbkdf2:%'
    )
);
