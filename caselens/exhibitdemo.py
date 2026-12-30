"""A made-up case. Four exhibits have a custody history: one a clean one, three with planted gaps.
Four more were made in the lab, for the comparison register. The lab record has made-up questions,
submissions and decisions, a DNA run that failed and was repeated, a fingerprint comparison in which
the two examiners differ, and a face comparison that waits for the second examiner. Every result is
an example text, and there is no print or face, only placeholders.

Everything is entered through the same code as on the screen, so every flag is
worked out from the entries. Nobody and nothing in it is real.
"""

import uuid
from datetime import datetime, timedelta

from caselens import compare, forms, importer, lab
from caselens.custody import CustodyLog
from caselens.custodychecks import check
from caselens.exhibits import (HANDED_OVER, HELD, LAB_LIMIT, OPENED, PERSON, PLACE, RECEIVED, RESEALED,
                               SEAL_CHECKED, TRANSIT_LIMIT, Exhibits)
from caselens.review import load_review

COLLECTOR, STORE, DRIVER, LAB = "Officer A", "Store desk", "Driver D", "Lab desk"
CLERK, ANALYST = "Clerk S", "Analyst L"  # they confirm for the store and the lab
REVIEWER = "Reviewer R"  # the second person for the results
SECOND = "Examiner M"  # the second examiner
HOLDERS = ((COLLECTOR, PERSON), (DRIVER, PERSON), (CLERK, PERSON), (ANALYST, PERSON),
           (REVIEWER, PERSON), (SECOND, PERSON), (STORE, PLACE), (LAB, PLACE))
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


# The lab record. EX-3 has no question, and its trip back is not recorded.
QUESTIONS = (("Which files were deleted from this phone in the last week?", ("EX-1",)),
             ("Is this stain blood, and can a DNA profile be made from it?", ("EX-2", "EX-4")))
SUBMISSIONS = (  # time, exhibits, what was filled in, enclosures; the memo number is left out once
    ("2026-12-08 08:00", ("EX-1", "EX-3"),
     dict(laboratory="Example Forensic Science Laboratory", case_ref="Made-up FIR 14",
          station="Example Road", officer=COLLECTOR), (0, 1, 2)),
    ("2026-12-09 06:00", ("EX-2", "EX-4"),
     dict(laboratory="Example Forensic Science Laboratory", memo="Made-up memo 7",
          case_ref="Made-up FIR 14", station="Example Road", officer=COLLECTOR,
          authority="Station head T"), (0, 1, 2, 7)))
DECISIONS = (("EX-1", lab.ACCEPTED, "2026-12-08 09:30", ""),
             ("EX-3", lab.SENT_BACK, "2026-12-08 10:30",
              "The seal number on the box, S-3007, is not the one recorded, S-3001"),
             ("EX-2", lab.ACCEPTED, "2026-12-09 10:00", ""),
             ("EX-4", lab.ACCEPTED, "2026-12-09 15:00", ""))
EXAMPLE = "Example text for the demo, not a real result"
WORK = (  # kind, exhibit, time, text
    (lab.ASSIGNMENT, "EX-1", "2026-12-08 10:00", None),
    (lab.NOTE, "EX-1", "2026-12-08 11:30", "Example note for the demo: the phone was opened."),
    (lab.RESULT, "EX-1", "2026-12-08 16:00", EXAMPLE),
    (lab.ASSIGNMENT, "EX-4", "2026-12-10 09:30", None),
    (lab.NOTE, "EX-4", "2026-12-10 11:00", "Example note for the demo: the swab box was opened."))
# Made in the lab, so nobody handed them over: number, type, description, when, taken from
IN_THE_LAB = (
    ("EX-5", "print lift", "Lift of a print on the back of the phone", "2026-12-08 11:30", "EX-1"),
    ("EX-6", "reference sample", "Placeholder for the reference prints of P-1", "2026-12-08 12:30", None),
    ("EX-7", "other", "Placeholder for a face in a picture on the phone", "2026-12-08 13:00", "EX-1"),
    ("EX-8", "reference sample", "Placeholder for a reference picture of P-2", "2026-12-08 13:30", None))
PERSONS = (("P-1", "had lawful access"), ("P-2", "witness"))
FAILED_RUN = {"method": "Example method", "sample": "Example swab", "extraction": "Example batch 1",
              "kit": "Example kit", "run": "Example run 1", "profile": "Example text, no real profile",
              "blank": {"outcome": forms.PASSED, "reason": ""},
              "positive": {"outcome": forms.FAILED, "reason": ""},
              "negative": {"outcome": forms.PASSED, "reason": ""}}
RERUN = {**FAILED_RUN, "run": "Example run 2", "positive": {"outcome": forms.PASSED, "reason": ""}}
LIFT = {"surface": "Example: glass", "development": "Example: powder", "recovered": "Example: one print",
        "suitability": "Example: suitable for comparison"}
REVIEWED, RELEASED = "2026-12-09 10:00", "2026-12-09 11:00"


def _examinations(enter, ids):
    """The forms and the comparison register. enter: makes one lab entry and returns its number."""
    def result(number, by, at, form, covers=(), **correction):
        return enter(lab.RESULT, {"exhibit": ids[number], "by": by, "at": at, "text": EXAMPLE,
                                  "form": form, "covers": list(covers)}, by, **correction)

    def out(version, reviewed, released, reason=""):
        about = {"result": version, "by": REVIEWER}
        enter(lab.REVIEW, {**about, "at": reviewed, "choice": lab.APPROVED, "reason": reason}, REVIEWER)
        enter(lab.RELEASE, {**about, "at": released}, REVIEWER)

    failed = result("EX-4", ANALYST, "2026-12-10 12:00", {"id": "dna", "values": FAILED_RUN})
    enter(lab.EXPLANATION, {"result": failed, "flag": "positive", "by": ANALYST, "at": "2026-12-10 12:20",
                            "text": "Example: the positive control was left out of the tray"}, ANALYST)
    again = result("EX-4", ANALYST, "2026-12-11 12:00", {"id": "dna", "values": RERUN}, corrects=failed,
                   why="Example: run again because the positive control failed")
    out(again, "2026-12-11 14:00", "2026-12-11 15:00")

    for code, role in PERSONS:
        enter(compare.PERSON, {"code": code, "role": role})
    enter(lab.DECISION, {"exhibit": ids["EX-5"], "choice": lab.ACCEPTED, "by": ANALYST,
                         "at": "2026-12-08 11:40", "reason": ""})
    prints = enter(compare.REFERENCE, {"kind": "fingerprint", "exhibit": ids["EX-6"], "person": "P-1",
                                       "authority": "Made-up order 3"})
    faces = enter(compare.REFERENCE, {"kind": "face", "exhibit": ids["EX-8"], "person": "P-2",
                                      "authority": "Made-up order 4"})

    def questioned(kind, number, item, at, text):
        return enter(compare.QUESTIONED, {"kind": kind, "exhibit": ids[number], "item": item, "by": ANALYST,
                                          "at": at, "text": text}, ANALYST)

    mark = questioned("fingerprint", "EX-5", "Mark A", "2026-12-08 14:00",
                      "Example text: a placeholder stands for the print.")
    listed = enter(compare.CANDIDATES, {
        "questioned": mark, "by": ANALYST, "at": "2026-12-08 14:10", "source": "Made-up print system",
        "held": "Made-up registry", "candidates": "AB-7"}, ANALYST)
    face = questioned("face", "EX-7", "Face 1", "2026-12-08 16:30",
                      "Example text: a placeholder stands for the face.")

    def compared(of, target, at, *said):
        enter(compare.SHOWN, {"questioned": of, "target": target, "by": ANALYST, "at": at}, ANALYST)
        return [enter(compare.COMPARISON, {
            "questioned": of, "target": target, "place": place, "outcome": outcome, "by": by, "at": at,
            "reason": reason}, by) for (place, by), (outcome, reason) in zip(
                ((compare.FIRST, ANALYST), (compare.SECOND, SECOND)), said)]

    covers = compared(mark, f"R{prints}", "2026-12-08 14:30", ("identification", ""),
                      (compare.INCONCLUSIVE, "Example: too few clear features"))
    covers += compared(mark, f"C{listed}:AB-7", "2026-12-08 15:00", ("exclusion", ""), ("exclusion", ""))
    compared(face, f"R{faces}", "2026-12-08 17:00", ("possible lead", ""))  # the second one is missing
    out(result("EX-5", ANALYST, "2026-12-09 09:00", {"id": "fingerprint", "values": LIFT}, covers=covers),
        "2026-12-09 12:00", "2026-12-09 12:30",
        "Example: the two examiners differ, and the result says so")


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
            now = latest()
            book.set_limit(now.id, hours, actor, "Made-up limit for this demo", now.seen, of)
        if number in DNA:
            now = latest()
            book.mark_dna(now.id, True, "Made-up request for this demo", actor, now.seen)
        for at, kind, giver, receiver, seal, *more in events:
            more, permission = (*more, "", "")[:2]
            carried, now = kind == HANDED_OVER, latest()
            book.record(now.id, dict(
                kind=kind, at=moved(at), giver=giver, receiver=receiver, seal=seal,
                reason="" if carried else more, carrier=more if carried else "",
                at_lab=receiver == LAB, permission=permission), actor, now.seen)
        for which, by, at in CONFIRMED.get(number, ()):
            now = latest()
            book.confirm(now.id, now.handovers()[which].sequence, by, moved(at), actor, now.seen)
        if number == "EX-1":
            now = latest()
            wrong = next(e for e in now.current() if e.seal == "S-1010")
            book.record(now.id, dict(
                kind=RECEIVED, at=moved("2026-12-07 12:30"), giver=COLLECTOR, receiver=STORE,
                seal="S-1001", reason="", at_lab=False), actor, now.seen,
                corrects=wrong.sequence, why="Seal number misread; the label says S-1001")
        if number == "EX-2":
            now = latest()
            book.explain(now.id, check(now)[0], "Made-up explanation for this demo: the"
                         " store desk was closed, and the bag stayed in a locked car", actor, now.seen)
    for number, kind, description, at, parent in IN_THE_LAB:
        book.add(load_review(conn, log, case_dir), {
            "number": number, "type": kind, "description": description, "place": "Example laboratory",
            "collected": moved(at), "collected_by": ANALYST, "packaging": "Example folder",
            "seal": f"S-{number[-1]}001", "zone": "Asia/Kolkata",
            "taken_from": next((e.id for e in book.read().exhibits if e.number == parent), None)},
            actor, simulated=True)
    add_lab(conn, log, case_dir, actor, moved)


def add_lab(conn, log, case_dir, actor, moved):
    """Enter the made-up lab record. moved: gives a time as this case has it."""
    desk, review, seen = lab.Lab(log), load_review(conn, log, case_dir), 0

    def enter(kind, data, actor=actor, **correction):
        nonlocal seen
        if "at" in data:
            data = {**data, "at": moved(data["at"]), "zone": "Asia/Kolkata"}
        seen = desk.record(review, kind, data, actor, seen, True, **correction)  # checks the log again
        return seen

    ids = {e.number: e.id for e in Exhibits(log).read().exhibits}
    for text, about in QUESTIONS:
        enter(lab.QUESTION, {"text": text, "exhibits": [ids[n] for n in about]})
    for at, sent, given, enclosed in SUBMISSIONS:
        enter(lab.SUBMISSION, {**dict.fromkeys(lab.LETTER_FIELDS, ""), **given, "at": at,
                               "exhibits": [ids[n] for n in sent],
                               "enclosures": [lab.ENCLOSURES[i] for i in enclosed]})
    for number, choice, at, reason in DECISIONS:
        enter(lab.DECISION, {"exhibit": ids[number], "choice": choice, "by": ANALYST, "at": at,
                             "reason": reason})
    for kind, number, at, text in WORK:
        enter(kind, {"exhibit": ids[number], "by": ANALYST, "at": at,
                     **({} if text is None else {"text": text})}, ANALYST)
        if kind == lab.RESULT:
            result = seen
    about = {"result": result, "by": REVIEWER}
    enter(lab.REVIEW, {**about, "at": REVIEWED, "choice": lab.APPROVED, "reason": ""}, REVIEWER)
    enter(lab.RELEASE, {**about, "at": RELEASED}, REVIEWER)
    _examinations(enter, ids)
