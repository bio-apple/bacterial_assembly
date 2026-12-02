-- Allow ValidateFastq as a pipeline job step (runs before fastp).

ALTER TABLE job_steps DROP CONSTRAINT IF EXISTS job_steps_step_type_check;

ALTER TABLE job_steps ADD CONSTRAINT job_steps_step_type_check CHECK (
    step_type IN ('validatefastq', 'fastp', 'assembly', 'quast', 'summary', 'noop')
);