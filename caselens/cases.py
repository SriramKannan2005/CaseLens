"""For the home screen and the overview: a demo case, the known cases, and a case's counts.

The demo is made by the case generator and stored by the real import code, so
everything shown about it was worked out from its files.
"""

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from caselens import importer
from caselens.checklist import NOT_NOTHING
from caselens.contradictions import GAP, HARD, SOFT
from caselens.custody import KNOWLEDGE_LOG, CustodyLog
from caselens.custodychecks import check
from caselens.generate import generate_case
from caselens.parse import OWN_EXPERIMENT
from caselens.scene import NOT_MARKED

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


@dataclass(frozen=True)
class Fact:
    label: str
    value: str
    note: str = ""


WITHHELD = "Withheld"
PAIRS = {HARD: "Pairs of records that cannot both be correct. It does not say which is wrong.",
         SOFT: "Pairs that fit for only some of the possible times.",
         GAP: "Pairs that could not be compared, because a time or travel time is unknown."}


def overview(review):
    """Counts from a review that was already checked. A failed check withholds them all."""
    counts = Counter(f.label for f in review.findings)
    values = [("Events", len(review.events), ""),
              ("Sources", len({e.source_file for e in review.events}), "")]
    values += [(label, counts[label], note) for label, note in PAIRS.items()]
    if review.problems:
        facts = [Fact(label, WITHHELD) for label, _, _ in values]
        return facts + [Fact("Unmarked scene items", WITHHELD),
                        Fact("Custody and file checks", "FAILED", "The reasons are listed below.")]
    if not review.imported:
        facts = [Fact(label, "Not yet", "No evidence imported.") for label, _, _ in values]
    elif review.data_label == OWN_EXPERIMENT:
        facts = [Fact(label, "None", "Speed clip only.") for label, _, _ in values]
    else:
        facts = [Fact(label, str(value), note) for label, value, note in values]
    return facts + [_unmarked(review), Fact(
        "Custody and file checks", "Passed", "Checked just now. Tamper-evident, not tamper-proof.")]


def exhibit_fact(review):
    label = "Exhibit flags"
    if review.problems:
        return Fact(label, WITHHELD)
    if not (review.exhibits and review.exhibits.exhibits):
        return Fact(label, "No exhibits", "None were added to this case.")
    counts = [len(check(e)) for e in review.exhibits.exhibits]
    return Fact(label, str(sum(counts)),
                f"On {sum(map(bool, counts))} of {len(counts)} exhibits. A flag asks for an"
                " explanation. It does not say why.")


def _unmarked(review):
    label = "Unmarked scene items"
    if review.data_label == OWN_EXPERIMENT:
        return Fact(label, "None", "Speed clip only.")
    if review.scene is None:
        return Fact(label, "No scene", "No scene record was started.")
    rows = review.scene.rows
    if not rows:
        return Fact(label, "No items", f"No verified checklist items were listed. {NOT_NOTHING}")
    unmarked = sum(r.status == NOT_MARKED for r in rows)
    return Fact(label, f"{unmarked} of {len(rows)}",
                "It does not say whether the work was done.")
