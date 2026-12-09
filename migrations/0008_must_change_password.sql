-- Force password change after bootstrap / account create / admin reset (CONTEXT: 须修改密码).
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT false;
