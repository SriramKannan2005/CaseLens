-- M3 upgrade. Run as MySQL admin, once for caselens and once for caselens_test:
--   mysql -u root -p caselens -e "source migrate_m3.sql"
-- Not needed for a new install: schema.sql already has these columns.
-- It deletes and changes no stored data. Old rows keep an empty time_kind.

ALTER TABLE `event`
  ADD COLUMN time_kind VARCHAR(10) NULL,
  ADD CONSTRAINT event_time_kind CHECK (time_kind IN ('within', 'throughout')),
  MODIFY location VARCHAR(128) NULL;

-- Separate, so the columns are added even if old duplicate rows stop this key.
ALTER TABLE `event`
  ADD UNIQUE KEY event_one_row_per_line (case_id, source_file, source_line);
