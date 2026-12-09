-- ADR-0005: task lifecycle consistency (idempotency, transitions, lease, outbox).

CREATE TABLE IF NOT EXISTS status_transitions (
    id BIGSERIAL PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('job', 'step')),
    subject_id UUID NOT NULL,
    job_id UUID REFERENCES jobs (id) ON DELETE SET NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS status_transitions_subject
    ON status_transitions (subject_type, subject_id, created_at);
CREATE INDEX IF NOT EXISTS status_transitions_job
    ON status_transitions (job_id, created_at);

CREATE TABLE IF NOT EXISTS job_idempotency_keys (
    owner TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    job_id UUID NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, idempotency_key)
);
CREATE INDEX IF NOT EXISTS job_idempotency_keys_created
    ON job_idempotency_keys (created_at);

CREATE TABLE IF NOT EXISTS step_delivery_outbox (
    id BIGSERIAL PRIMARY KEY,
    step_id UUID NOT NULL REFERENCES job_steps (id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    worker_type TEXT NOT NULL CHECK (worker_type IN ('assembly', 'qc')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS step_delivery_outbox_pending_step
    ON step_delivery_outbox (step_id)
    WHERE delivered_at IS NULL;
CREATE INDEX IF NOT EXISTS step_delivery_outbox_undelivered
    ON step_delivery_outbox (created_at)
    WHERE delivered_at IS NULL;

ALTER TABLE job_steps
    ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS lease_owner TEXT;
