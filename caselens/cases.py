"""For the home screen and the overview: a demo case, the known cases, and a case's counts.

The demo is made by the case generator and stored by the real import code, so
everything shown about it was worked out from its files.
"""

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

import mysql.connector

from caselens import exhibitdemo, importer
from caselens.checklist import NOT_NOTHING
from caselens.config import DATA
from caselens.contradictions import GAP, HARD, SOFT
from caselens.custody import KNOWLEDGE_LOG, CustodyLog, TamperError
from caselens.custodychecks import NOT_RECORDED, check, diary
from caselens.generate import generate_case
from caselens.parse import OWN_EXPERIMENT
from caselens.scene import NOT_MARKED

DEMOS = DATA / "demo"
DEMO_SEED = 1  # the same made-up case each time, under a new case id
EXHIBIT_DAYS = 28  # moves the exhibits from 7 December to 4 January, the day of the records


class DemoIncomplete(Exception):
    """The records were imported, but not every exhibit was entered."""

    def __init__(self, case_id, folder, result, reason):
        super().__init__(str(reason))
        self.made = case_id, folder, result


def load_demo(conn, log_conn, actor):
    """Generate the simulated case, import it, then enter the made-up exhibits.

    Return its id, folder and import result.
    """
    case_id = f"demo-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    folder = DEMOS / case_id
    generate_case(folder, DEMO_SEED, vehicles=True)
    log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
    result = importer.import_case(conn, log, folder, actor)
    try:
        exhibitdemo.add_exhibits(conn, log, folder, days_later=EXHIBIT_DAYS)
    except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
        raise DemoIncomplete(case_id, folder, result, error) from error
    return case_id, folder, result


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
PASSED = "Files and log passed"  # exactly what was checked; it says nothing about the flags
CHECKED = "Files and custody log"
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
                        Fact(CHECKED, "FAILED", "The reasons are listed below.")]
    if not review.imported:
        facts = [Fact(label, "Not yet", "No evidence imported.") for label, _, _ in values]
    elif review.data_label == OWN_EXPERIMENT:
        facts = [Fact(label, "None", "Speed clip only.") for label, _, _ in values]
    else:
        facts = [Fact(label, str(value), note) for label, value, note in values]
    beside = open_flags(review)
    return facts + [_unmarked(review), Fact(CHECKED, "Passed", (f"{beside}. " if beside else "")
                                            + "Checked just now. Tamper-evident, not tamper-proof.")]


def flags_waiting(review):
    """How many exhibit flags have no explanation, or None if there is no exhibit to flag."""
    if review.problems or not (review.exhibits and review.exhibits.exhibits):
        return None
    return sum(not e.explained(f) for e in review.exhibits.exhibits for f in check(e))


def open_flags(review):
    """In words, to stand beside a check result. "" if there is no exhibit to flag."""
    waiting = flags_waiting(review)
    if waiting is None:
        return ""
    words = "1 flag needs explanation" if waiting == 1 else f"{waiting} flags need explanation"
    if missing := diary_missing(review):
        words += (f", {missing} flag{'' if missing == 1 else 's'} explained without a case diary"
                  " reference")
    return words


def diary_missing(review):
    """How many 48-hour flags have an explanation but no case diary reference."""
    if review.problems or not review.exhibits:
        return 0
    return sum(bool(e.explained(f)) and diary(e, f) == NOT_RECORDED
               for e in review.exhibits.exhibits for f in check(e))


def unconfirmed(review):
    """(handovers without a receiver confirmation, all handovers), or None if there are none."""
    if review.problems or not review.exhibits:
        return None
    all_ = [e.confirmation(h) for e in review.exhibits.exhibits for h in e.handovers()]
    return (all_.count(None), len(all_)) if all_ else None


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
