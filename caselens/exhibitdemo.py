"""A made-up case with three exhibits: one with a clean record, two with planted gaps.

Everything is entered through the same code as on the screen, so every flag is
worked out from the entries. Nobody and nothing in it is real.
"""

import uuid
from datetime import datetime

from caselens import importer
from caselens.custody import CustodyLog
from caselens.exhibits import (HANDED_OVER, OPENED, RECEIVED, RESEALED, SEAL_CHECKED, Exhibits)
from caselens.review import load_review

COLLECTOR, STORE, DRIVER, LAB = "Officer A", "Store desk", "Driver D", "Lab desk"
ACTOR = "simulated demo"

# number, details, lab limit in hours, then events: time, kind, from, to, seal[, reason]
PHONE = ("EX-1", dict(type="phone", description="Black phone with a cracked screen",
                      place="Hall table, 14 Example Road", collected="2026-12-07 10:05",
                      packaging="Antistatic bag", seal="S-1001"), 48, [
    ("2026-12-07 12:30", HANDED_OVER, COLLECTOR, STORE, "S-1001"),
    ("2026-12-07 12:30", RECEIVED, COLLECTOR, STORE, "S-1010"),  # corrected below
    ("2026-12-08 09:00", HANDED_OVER, STORE, LAB, "S-1001"),
    ("2026-12-08 09:00", RECEIVED, STORE, LAB, "S-1001"),
    ("2026-12-08 09:20", SEAL_CHECKED, LAB, "", "S-1001"),
    ("2026-12-08 11:00", OPENED, LAB, "", "S-1001", "Opened for examination"),
    ("2026-12-08 15:40", RESEALED, LAB, "", "S-1002", "Examination finished for the day")])
SWAB = ("EX-2", dict(type="blood swab", description="Swab of a dark stain on the door frame",
                     place="Back door, 14 Example Road", collected="2026-12-07 10:40",
                     packaging="Swab box in a paper bag", seal="S-2001"), 24, [
    ("2026-12-07 13:00", HANDED_OVER, COLLECTOR, STORE, "S-2001"),
    ("2026-12-07 16:15", RECEIVED, COLLECTOR, STORE, "S-2001"),  # 3 h 15 min with no holder
    ("2026-12-09 09:30", HANDED_OVER, STORE, LAB, "S-2001"),
    ("2026-12-09 09:30", RECEIVED, STORE, LAB, "S-2001"),  # after the 24 h limit
    ("2026-12-09 09:45", SEAL_CHECKED, LAB, "", "S-2001")])
TOOL_MARK = ("EX-3", dict(type="tool mark", description="Cast of a pry mark on the window frame",
                          place="Kitchen window, 14 Example Road", collected="2026-12-07 11:20",
                          packaging="Rigid box", seal="S-3001"), None, [
    ("2026-12-07 13:00", HANDED_OVER, COLLECTOR, STORE, "S-3001"),
    ("2026-12-07 12:45", RECEIVED, COLLECTOR, STORE, "S-3001"),  # before its handover
    ("2026-12-08 09:00", HANDED_OVER, STORE, DRIVER, "S-3001"),  # no receipt
    ("2026-12-08 10:10", HANDED_OVER, DRIVER, LAB, ""),  # no seal number
    ("2026-12-08 10:10", RECEIVED, DRIVER, LAB, "S-3007")])  # another seal number


def load_exhibit_demo(conn, log_conn, actor=ACTOR):
    """Enter the made-up exhibits under a new case id, and return that id."""
    case_id = f"exhibits-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
    book = Exhibits(log)

    def latest():
        return book.read().exhibits[-1]

    for number, details, limit, events in (PHONE, SWAB, TOOL_MARK):
        book.add(load_review(conn, log, ""), {
            "number": number, "collected_by": COLLECTOR, "zone": "Asia/Kolkata", **details},
            actor, simulated=True)
        if limit:
            book.set_limit(latest().id, limit, actor, "Made-up limit for this demo", latest().seen)
        for at, kind, giver, receiver, seal, *reason in events:
            book.record(latest().id, dict(
                kind=kind, at=at, giver=giver, receiver=receiver, seal=seal,
                reason=reason[0] if reason else "", at_lab=receiver == LAB), actor, latest().seen)
        if number == "EX-1":
            wrong = next(e for e in latest().current() if e.seal == "S-1010")
            book.record(latest().id, dict(
                kind=RECEIVED, at="2026-12-07 12:30", giver=COLLECTOR, receiver=STORE,
                seal="S-1001", reason="", at_lab=False), actor, latest().seen,
                corrects=wrong.sequence, why="Seal number misread; the label says S-1001")
    return case_id
