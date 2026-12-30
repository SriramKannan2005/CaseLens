-- Optional. Run once as MySQL admin, from the project folder, after setup.sql. See README.md.
-- A database of their own for the demo cases, so that they stay out of your own cases.
-- It creates only what is missing, and changes nothing in the other databases.

CREATE DATABASE IF NOT EXISTS caselens_demo
  CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
USE caselens_demo;
source schema.sql

-- As in the other databases, the app user may only read and add rows.
GRANT SELECT, INSERT ON caselens_demo.`event`      TO 'caselens_app'@'localhost';
GRANT SELECT, INSERT ON caselens_demo.custody_log  TO 'caselens_app'@'localhost';
