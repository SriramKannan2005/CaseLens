-- Step 3 of 3. Run as MySQL admin, after the tables exist.

-- The app user may only read and add rows.
GRANT SELECT, INSERT ON caselens.`event`           TO 'caselens_app'@'localhost';
GRANT SELECT, INSERT ON caselens.custody_log       TO 'caselens_app'@'localhost';
GRANT SELECT, INSERT ON caselens_test.`event`      TO 'caselens_app'@'localhost';
GRANT SELECT, INSERT ON caselens_test.custody_log  TO 'caselens_app'@'localhost';

-- Test-only user: may alter and remove custody rows in the TEST database only.
GRANT SELECT, UPDATE, DELETE ON caselens_test.custody_log TO 'caselens_tamper'@'localhost';
