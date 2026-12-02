-- Rename analysis module id bacterial-assembly → genome-assembly.
UPDATE jobs SET module_id = 'genome-assembly' WHERE module_id = 'bacterial-assembly';
ALTER TABLE jobs ALTER COLUMN module_id SET DEFAULT 'genome-assembly';
