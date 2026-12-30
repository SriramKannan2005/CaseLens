"""A made-up case with three exhibits: one with a clean record, two with planted gaps.

Everything is entered through the same code as on the screen, so every flag is
worked out from the entries. Nobody and nothing in it is real.
"""

import uuid
from datetime import datetime, timedelta

from caselens import importer
from caselens.custody import CustodyLog
from caselens.custodychecks import check
from caselens.exhibits import (HANDED_OVER, LAB_LIMIT, OPENED, PERSON, PLACE, RECEIVED, RESEALED,
                               SEAL_CHECKED, TRANSIT_LIMIT, Exhibits)
from caselens.review import load_review

COLLECTOR, STORE, DRIVER, LAB = "Officer A", "Store desk", "Driver D", "Lab desk"
HOLDERS = ((COLLECTOR, PERSON), (DRIVER, PERSON), (STORE, PLACE), (LAB, PLACE))
ACTOR = "simulated demo"

# number, details, limits in hours, then events: time, kind, from, to, seal[, reason or carrier]
PHONE = ("EX-1", dict(type="phone", description="Black phone with a cracked screen",
                      place="Hall table, 14 Example Road", collected="2026-12-07 10:05",
                      packaging="Antistatic bag", seal="S-1001"), {LAB_LIMIT: 48, TRANSIT_LIMIT: 2}, [
    ("2026-12-07 12:30", HANDED_OVER, COLLECTOR, STORE, "S-1001"),
    ("2026-12-07 12:30", RECEIVED, COLLECTOR, STORE, "S-1010"),  # corrected below
    ("2026-12-08 08:15", HANDED_OVER, STORE, LAB, "S-1001", DRIVER),
    ("2026-12-08 09:00", RECEIVED, STORE, LAB, "S-1001"),  # normal transit, 45 min
    ("2026-12-08 09:20", SEAL_CHECKED, LAB, "", "S-1001"),
    ("2026-12-08 11:00", OPENED, LAB, "", "S-1001", "Opened for examination"),
    ("2026-12-08 15:40", RESEALED, LAB, "", "S-1002", "Examination finished for the day")])
SWAB = ("EX-2", dict(type="blood swab", description="Swab of a dark stain on the door frame",
                     place="Back door, 14 Example Road", collected="2026-12-07 10:40",
                     packaging="Swab box in a paper bag", seal="S-2001"), {LAB_LIMIT: 24, TRANSIT_LIMIT: 2}, [
    ("2026-12-07 13:00", HANDED_OVER, COLLECTOR, STORE, "S-2001"),
    ("2026-12-07 16:15", RECEIVED, COLLECTOR, STORE, "S-2001"),  # 3 h 15 min with no holder
    ("2026-12-09 06:10", HANDED_OVER, STORE, LAB, "S-2001", DRIVER),
    ("2026-12-09 09:30", RECEIVED, STORE, LAB, "S-2001"),  # over both limits
    ("2026-12-09 09:45", SEAL_CHECKED, LAB, "", "S-2001")])
TOOL_MARK = ("EX-3", dict(type="tool mark", description="Cast of a pry mark on the window frame",
                          place="Kitchen window, 14 Example Road", collected="2026-12-07 11:20",
                          packaging="Rigid box", seal="S-3001"), {}, [
    ("2026-12-07 13:00", HANDED_OVER, COLLECTOR, STORE, "S-3001"),
    ("2026-12-07 12:45", RECEIVED, COLLECTOR, STORE, "S-3001"),  # before its handover
    ("2026-12-08 09:00", HANDED_OVER, STORE, DRIVER, "S-3001"),  # no receipt
    ("2026-12-08 10:10", HANDED_OVER, DRIVER, LAB, ""),  # no seal number
    ("2026-12-08 10:10", RECEIVED, DRIVER, LAB, "S-3007")])  # another seal number


def load_exhibit_demo(conn, log_conn, actor=ACTOR):
    """Enter the made-up exhibits under a new case id, and return that id."""
    case_id = f"exhibits-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    add_exhibits(conn, CustodyLog(log_conn, case_id, importer.ANCHOR_DIR), "", actor)
    return case_id


def add_exhibits(conn, log, case_dir, actor=ACTOR, days_later=0):
    """Enter the made-up exhibits in a case. days_later moves all their times equally."""
    book = Exhibits(log)

    def moved(at):
        return f"{datetime.fromisoformat(at) + timedelta(days=days_later):%Y-%m-%d %H:%M}"

    def latest():
        return book.read().exhibits[-1]

    for name, kind in HOLDERS:
        book.register(load_review(conn, log, case_dir), name, kind, actor, simulated=True)
    for number, details, limits, events in (PHONE, SWAB, TOOL_MARK):
        book.add(load_review(conn, log, case_dir), {
            "number": number, "collected_by": COLLECTOR, "zone": "Asia/Kolkata", **details,
            "collected": moved(details["collected"])},
            actor, simulated=True)
        for of, hours in limits.items():
            book.set_limit(latest().id, hours, actor, "Made-up limit for this demo",
                           latest().seen, of)
        for at, kind, giver, receiver, seal, *more in events:
            more = more[0] if more else ""
            carried = kind == HANDED_OVER
            book.record(latest().id, dict(
                kind=kind, at=moved(at), giver=giver, receiver=receiver, seal=seal,
                reason="" if carried else more, carrier=more if carried else "",
                at_lab=receiver == LAB), actor, latest().seen)
        if number == "EX-1":
            wrong = next(e for e in latest().current() if e.seal == "S-1010")
            book.record(latest().id, dict(
                kind=RECEIVED, at=moved("2026-12-07 12:30"), giver=COLLECTOR, receiver=STORE,
                seal="S-1001", reason="", at_lab=False), actor, latest().seen,
                corrects=wrong.sequence, why="Seal number misread; the label says S-1001")
        if number == "EX-2":
            book.explain(latest().id, check(latest())[0], "Made-up explanation for this demo: the"
                         " store desk was closed, and the bag stayed in a locked car", actor,
                         latest().seen)
