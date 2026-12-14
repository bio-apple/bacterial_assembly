-- Account role: 普通用户 ('user') or 管理员 ('admin'). The built-in account named admin is always 'admin'.
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user';
ALTER TABLE users
    DROP CONSTRAINT IF EXISTS users_role_valid;
ALTER TABLE users
    ADD CONSTRAINT users_role_valid CHECK (role IN ('user', 'admin'));
UPDATE users SET role = 'admin' WHERE username = 'admin';
