-- Optional sample description and the text noted on one FASTQ pair.
ALTER TABLE samples ADD COLUMN IF NOT EXISTS display_name TEXT;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS species_name TEXT;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS strain_code TEXT;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS sample_type TEXT;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS submitter TEXT;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS collected_on DATE;
ALTER TABLE samples ADD COLUMN IF NOT EXISTS notes TEXT;

ALTER TABLE sequencing_batches ADD COLUMN IF NOT EXISTS batch_label TEXT;
ALTER TABLE sequencing_batches ADD COLUMN IF NOT EXISTS platform TEXT;
