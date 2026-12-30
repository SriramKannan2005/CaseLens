"""Start CaseLens on the demo database, apart from your own cases.

    python -m caselens.demo

Demo cases cannot be deleted in CaseLens, so this keeps them in a database and in
folders of their own. Any other command does the same if CASELENS_DEMO is set to 1.
"""

import os
import subprocess
import sys

import mysql.connector

from caselens.config import DEMO_SWITCH, ROOT, ConfigError, load_settings
from caselens.db import connect
from caselens.parse import safe

HELP = """The demo database is not ready, so nothing was started. Once, from the project folder:
  1. mysql -u root -p -e "source setup_demo.sql"
  2. add this line to .env:  DEMO_DB_NAME=caselens_demo"""


def problem():
    """Why the demo database cannot be used, or None."""
    try:
        conn = connect(load_settings(demo_mode=True))
        try:
            with conn.cursor() as cursor:
                for table in ("event", "custody_log"):
                    cursor.execute(f"SELECT 1 FROM `{table}` LIMIT 1")
                    cursor.fetchall()
        finally:
            conn.close()
    except (ConfigError, mysql.connector.Error) as error:
        return safe(error)
    return None


def main():
    found = problem()
    if found:
        print(f"{HELP}\nReason: {found}")
        return 1
    try:
        return subprocess.call(
            [sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
             "--server.address", "127.0.0.1"], env={**os.environ, DEMO_SWITCH: "1"})
    except KeyboardInterrupt:  # Ctrl+C stops the screen
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
