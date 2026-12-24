-- Step 1 of 3. Run as MySQL admin. See README.md.
-- Creates the two databases and two users. MySQL generates each password and
-- shows it ONCE in the output: copy them into .env.

CREATE DATABASE IF NOT EXISTS caselens
  CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE DATABASE IF NOT EXISTS caselens_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;

-- The application's user.
CREATE USER IF NOT EXISTS 'caselens_app'@'localhost' IDENTIFIED BY RANDOM PASSWORD;

-- Used only by the tamper tests.
CREATE USER IF NOT EXISTS 'caselens_tamper'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
