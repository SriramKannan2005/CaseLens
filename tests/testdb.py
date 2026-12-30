"""Clean up the test database, and only that one.

    python tests/testdb.py            show how many rows it holds
    python tests/testdb.py --empty    empty its custody log

It uses the test-only user, who may delete from the custody log of caselens_test and nothing
else. No CaseLens user may delete from `event`, so the event rows stay until an admin removes them.
"""

import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from caselens import cases  # noqa: E402
from caselens.config import load_settings  # noqa: E402
from caselens.custody import CustodyLog  # noqa: E402
from caselens.db import connect  # noqa: E402

TEST_DATABASE = "caselens_test"
BATCH = 500
OURS = set()  # the cases that this process wrote to and has not removed yet


def name_of(conn):
    """The database in use, as the server gives it. The settings are not asked."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT DATABASE()")
        return cursor.fetchone()[0]


def _insist(conn):
    if (name := name_of(conn)) != TEST_DATABASE:
        raise SystemExit(f"Refused: this connection is to {name}, not {TEST_DATABASE}."
                         " Nothing was deleted.")


def remove(conn, case_ids):
    """Delete the custody entries of these cases."""
    _insist(conn)
    case_ids = sorted(case_ids)
    for start in range(0, len(case_ids), BATCH):
        some = case_ids[start:start + BATCH]
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM custody_log WHERE case_id IN"
                           f" ({', '.join(['%s'] * len(some))})", some)


def empty(conn):
    """Delete every custody entry. Return how many there were."""
    _insist(conn)
    with conn.cursor() as cursor:
        cursor.execute("DELETE FROM custody_log")
        return cursor.rowcount


@contextmanager
def noting(made):
    """Add the id of every case written to meanwhile to made. Opening one is not enough: the home
    screen opens the newest cases, and those can belong to tests that run beside these."""
    real = CustodyLog._insert

    def insert(self, entry):
        made.add(self.case_id)
        real(self, entry)

    CustodyLog._insert = insert
    try:
        yield made
    finally:
        CustodyLog._insert = real


@contextmanager
def only_ours():
    """Tests that run beside these share the database. Their cases are not listed here: the home
    screen checks the newest ones, and would hold them for a moment while they are written to."""
    real = cases.known_cases
    cases.known_cases = lambda conn: [c for c in real(conn) if c[0] in OURS]
    try:
        yield
    finally:
        cases.known_cases = real


def tamper(settings):
    return connect(settings, settings.test_database, settings.tamper_user,
                   settings.tamper_password)


def main(args):
    settings = load_settings()
    conn = connect(settings, settings.test_database)
    _insist(conn)
    with conn.cursor() as cursor:
        for table in ("custody_log", "`event`"):
            cursor.execute(f"SELECT COUNT(*), COUNT(DISTINCT case_id) FROM {table}")
            print(f"{TEST_DATABASE}.{table}: %d rows, %d cases" % cursor.fetchone())
    conn.close()
    if args == ["--empty"]:
        conn = tamper(settings)
        print(f"Deleted {empty(conn)} custody rows from {name_of(conn)}.")
        conn.close()


if __name__ == "__main__":
    main(sys.argv[1:])
