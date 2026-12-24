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

## Not built yet

Import and clock correction, contradiction typer, speed claim check, the screen,
and the evaluation script.

## Proposed only, not built

LLM answers, 3D scene, guide agent, roles, phase gates, report builder, automatic
tracking, CARLA, optional modules.
