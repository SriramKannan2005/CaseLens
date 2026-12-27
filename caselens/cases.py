"""What the home screen needs: a demo case, and the cases that can be opened.

The demo is made by the case generator and stored by the real import code, so
everything shown about it was worked out from its files.
"""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from caselens import importer
from caselens.custody import KNOWLEDGE_LOG, CustodyLog
from caselens.generate import generate_case

DEMOS = Path(__file__).resolve().parent.parent / "data" / "demo"
DEMO_SEED = 1  # the same made-up case each time, under a new case id


def load_demo(conn, log_conn, actor):
    """Generate the simulated case and import it. Return its id, folder and import result."""
    case_id = f"demo-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    folder = DEMOS / case_id
    generate_case(folder, DEMO_SEED)
    log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
    return case_id, folder, importer.import_case(conn, log, folder, actor)


def known_cases(conn):
    """(case id, time of its latest entry) for every case, newest first."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT case_id, MAX(`timestamp`) FROM custody_log WHERE case_id <> %s"
                       " GROUP BY case_id ORDER BY MAX(`timestamp`) DESC, case_id",
                       (KNOWLEDGE_LOG,))
        return [(case_id, when.replace(tzinfo=timezone.utc)) for case_id, when in cursor.fetchall()]


def usual_folder(case_id):
    """Where a demo case was put. The custody log does not record the folder of other cases."""
    folder = DEMOS / case_id
    return str(folder) if folder.is_dir() else ""


def check_new(conn, case_id):
    """Refuse an id that is not allowed, reserved, or already in use."""
    if case_id.lower() == KNOWLEDGE_LOG:  # the database ignores capitals
        raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
    if CustodyLog(conn, case_id, importer.ANCHOR_DIR).inspect()[0]:
        raise ValueError(f"case {case_id} is already in use; open it, or choose another id")
