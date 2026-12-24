# CaseLens

Evidence analysis workbench for cyber forensics. A final-year **research prototype**
that works on **simulated data only**. It never states guilt or innocence, and it
claims no legal or standards compliance.

## Setup (Windows, PowerShell)

Needs Python 3.11 or newer and MySQL 8.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### Database

Run these as a MySQL admin, from the project folder, **in this order**.
Each command asks for your admin password.

```powershell
# 1. Databases and users. Prints two generated passwords ONCE: copy them now.
mysql -u root -p -t -e "source setup.sql"

# 2. Tables, once per database.
mysql -u root -p caselens -e "source schema.sql"
mysql -u root -p caselens_test -e "source schema.sql"

# 3. Privileges (the tables must exist first).
mysql -u root -p -e "source grants.sql"
```

Then fill in `.env`:

| Key | Value |
|-----|-------|
| `DB_HOST` | `localhost` |
| `DB_PORT` | `3306` |
| `DB_NAME` | `caselens` |
| `DB_USER` | `caselens_app` |
| `DB_PASSWORD` | the first password from step 1 (`caselens_app`) |
| `TEST_DB_NAME` | `caselens_test` |
| `TEST_TAMPER_USER` | `caselens_tamper` |
| `TEST_TAMPER_PASSWORD` | the second password from step 1 (`caselens_tamper`) |

Passwords are shown only when a user is first created. If you lose one, run
`ALTER USER 'caselens_app'@'localhost' IDENTIFIED BY RANDOM PASSWORD;` as admin.

| User | Can do |
|------|--------|
| `caselens_app` | `SELECT` and `INSERT` only, in both databases |
| `caselens_tamper` | `SELECT`, `UPDATE`, `DELETE` on the **test** custody log only, so tests can tamper with real rows |

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```

Database tests use `caselens_test` and a new `case_id` each time. Rows stay there
because the app user cannot delete them.

## Simulated case

```powershell
.\.venv\Scripts\python -m caselens.generate --out data/sample_case --seed 1
```

Writes CSV logs, statements, a travel-time table and `answer_key.json`. The key
records the facts the generator planted. The same seed gives the same files.

**A simplification to keep in mind:** events seen by two sources carry a shared
`ref` value, so they arrive already matched. Real evidence rarely does this, and
matching them would be a problem of its own.

## Evidence files

Loading a file records its path (relative to the case folder) and SHA-256 in the
custody log. Every read hashes the bytes again and refuses them if they differ.
A file can be loaded only once per case, so a changed file cannot replace its own
recorded hash. Paths that go through a link are refused. A changed copy saved
under a new name can still be loaded, as a different file.

## Custody log: what it catches

Each entry's SHA-256 covers its fields, in a fixed order with the time in UTC,
plus the previous entry's hash. The latest hash is also saved in
`<case_id>.anchor.json`, outside the database. Every read checks all of it and
reports altered, missing, removed or added entries. Nothing is appended to a log
that fails the check.

It is **tamper-evident, not tamper-proof**:

- Someone who can change both the database and the saved hash file can rewrite
  the log without being noticed.
- If the program stops between writing an entry and saving its hash, the log is
  reported as having an entry added after the saved hash.
- Two programs appending to one case at the same moment is not supported. The
  database refuses the duplicate, so the chain does not fork.

## Import a case

```powershell
.\.venv\Scripts\python -m caselens.importer data/sample_case --case-id demo-1
```

This stores events in the main database. They cannot be deleted by the app, so a
case id can be imported only once. Every file is checked first: if any row is bad,
all bad rows are listed and **no** event is stored. Fix them and run the same
command again. The command prints how each clock offset range was worked out.

All times are stored in UTC. A statement with an unknown time is stored with no
time at all; no range is invented.

### Clock correction: the assumptions

Offset = a source's clock minus the reference clock, estimated from events both saw.

1. **Each clock reading is uncertain by ±5 seconds**, so the difference between
   two readings is uncertain by ±10. The offset range runs from the smallest
   difference minus 10 s to the largest difference plus 10 s.
2. **Each corrected reading is also uncertain by ±5 seconds**, added to the range.
   Reference-clock readings get ±5 seconds too.

If one source's differences spread by more than 20 seconds, no single offset fits
them. That is reported, and the source's event times are stored as unknown. The
same happens to a source with no shared events. Statement times are used as
stated. Clock drift over time is not modelled.

## Not built yet

Contradiction typer, speed claim check, the screen, and the evaluation script.

## Proposed only, not built

LLM answers, 3D scene, guide agent, roles, phase gates, report builder, automatic
tracking, CARLA, optional modules.
