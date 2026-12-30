"""A made-up case with four exhibits: one with a clean record, three with planted gaps.

Everything is entered through the same code as on the screen, so every flag is
worked out from the entries. Nobody and nothing in it is real.
"""

import uuid
from datetime import datetime, timedelta

from caselens import importer
from caselens.custody import CustodyLog
from caselens.custodychecks import check
from caselens.exhibits import (HANDED_OVER, HELD, LAB_LIMIT, OPENED, PERSON, PLACE, RECEIVED, RESEALED,
                               SEAL_CHECKED, TRANSIT_LIMIT, Exhibits)
from caselens.review import load_review

COLLECTOR, STORE, DRIVER, LAB = "Officer A", "Store desk", "Driver D", "Lab desk"
CLERK, ANALYST = "Clerk S", "Analyst L"  # they confirm for the store and the lab
HOLDERS = ((COLLECTOR, PERSON), (DRIVER, PERSON), (CLERK, PERSON), (ANALYST, PERSON),
           (STORE, PLACE), (LAB, PLACE))
ACTOR = "simulated demo"

# number, details, limits in hours, then events: time, kind, from, to, seal[, reason or carrier
# [, court permission reference]]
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
DNA_SWAB = ("EX-4", dict(type="blood swab", description="Swab of a stain on the stair rail",
                         place="Stairs, 14 Example Road", collected="2026-12-07 11:40",
                         packaging="Swab box in a paper bag", seal="S-4001"), {}, [
    ("2026-12-07 13:00", HANDED_OVER, COLLECTOR, STORE, "S-4001"),
    ("2026-12-07 13:00", RECEIVED, COLLECTOR, STORE, "S-4001"),
    ("2026-12-09 14:00", HANDED_OVER, STORE, LAB, "S-4001", DRIVER),
    ("2026-12-09 14:40", RECEIVED, STORE, LAB, "S-4001"),  # 51 h after collection
    ("2026-12-10 10:00", OPENED, LAB, "", "S-4001", "Opened for examination"),  # before the mark
    ("2026-12-10 12:30", RESEALED, LAB, "", "S-4002", "Examination finished"),
    ("2026-12-14 09:00", HELD, LAB, "", "S-4002"),
    ("2026-12-16 10:00", OPENED, LAB, "", "S-4002", "Opened again"),  # no permission reference
    ("2026-12-16 11:00", RESEALED, LAB, "", "S-4003", "Closed again", "Made-up order 5")])
DNA = ("EX-2", "EX-4")  # marked for DNA examination
CONFIRMED = {  # which handover of the exhibit, who confirmed it, and when
    "EX-1": ((0, CLERK, "2026-12-07 12:30"), (1, ANALYST, "2026-12-08 09:00")),
    "EX-2": ((0, CLERK, "2026-12-07 16:15"),),
    "EX-4": ((1, ANALYST, "2026-12-09 14:40"),)}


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
    for number, details, limits, events in (PHONE, SWAB, TOOL_MARK, DNA_SWAB):
        book.add(load_review(conn, log, case_dir), {
            "number": number, "collected_by": COLLECTOR, "zone": "Asia/Kolkata", **details,
            "collected": moved(details["collected"])},
            actor, simulated=True)
        for of, hours in limits.items():
            book.set_limit(latest().id, hours, actor, "Made-up limit for this demo",
                           latest().seen, of)
        if number in DNA:
            book.mark_dna(latest().id, True, "Made-up request for this demo", actor, latest().seen)
        for at, kind, giver, receiver, seal, *more in events:
            more, permission = (*more, "", "")[:2]
            carried = kind == HANDED_OVER
            book.record(latest().id, dict(
                kind=kind, at=moved(at), giver=giver, receiver=receiver, seal=seal,
                reason="" if carried else more, carrier=more if carried else "",
                at_lab=receiver == LAB, permission=permission), actor, latest().seen)
        for which, by, at in CONFIRMED.get(number, ()):
            book.confirm(latest().id, latest().handovers()[which].sequence, by, moved(at), actor,
                         latest().seen)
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
