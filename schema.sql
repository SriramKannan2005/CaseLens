-- Step 2 of 3. Run as MySQL admin, once for caselens and once for caselens_test.
-- All DATETIME values are UTC.

CREATE TABLE IF NOT EXISTS `event` (
  id           BIGINT AUTO_INCREMENT PRIMARY KEY,
  case_id      VARCHAR(64)  NOT NULL,
  source_file  VARCHAR(512) NOT NULL,
  source_line  INT          NOT NULL,
  module       VARCHAR(64)  NOT NULL,
  description  TEXT         NOT NULL,
  subject      VARCHAR(128) NOT NULL,
  location     VARCHAR(128) NULL,  -- NULL: unknown place
  -- Both NULL means the time is unknown. A range is never invented.
  start_time   DATETIME(6)  NULL,
  end_time     DATETIME(6)  NULL,
  -- "within": one moment in the range. "throughout": the whole of it.
  time_kind    VARCHAR(10)  NULL,
  CONSTRAINT event_time_kind CHECK (time_kind IN ('within', 'throughout')),
  CONSTRAINT event_time_both_or_neither
    CHECK ((start_time IS NULL) = (end_time IS NULL)),
  CONSTRAINT event_time_order CHECK (start_time <= end_time),
  INDEX event_by_case (case_id, subject, start_time),
  UNIQUE KEY event_one_row_per_line (case_id, source_file, source_line)
);

CREATE TABLE IF NOT EXISTS custody_log (
  case_id              VARCHAR(64)  NOT NULL,
  `sequence`           BIGINT       NOT NULL,
  `timestamp`          DATETIME(6)  NOT NULL,
  actor                VARCHAR(128) NOT NULL,
  `action`             VARCHAR(64)  NOT NULL,
  file_path            VARCHAR(512) NULL,
  file_hash            CHAR(64)     NULL,
  previous_entry_hash  CHAR(64)     NOT NULL,
  entry_hash           CHAR(64)     NOT NULL,
  -- Two entries can never share a place in one case's chain.
  PRIMARY KEY (case_id, `sequence`)
);
