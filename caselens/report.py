"""Build one PDF report of an imported case.

    python -m caselens.report data/sample_case --case-id demo-1

The checks run again for every report. If one fails, the report says so and has
no findings. The report is written as one self-contained HTML page, which a browser on
this computer prints to PDF. The PDF's SHA-256 goes into the custody log. All text
from case files and the database goes through safe() and HTML escaping.
"""

import argparse
import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import mysql.connector

from caselens import (compare, custodychecks, filechecks, forms, lab, scene, vehicles, vehicleview,
                      videofacts)
from caselens.cases import diary_missing, exhibit_fact, open_flags, overview, unconfirmed
from caselens.checklist import INCOMPLETE, NONE_VERIFIED, NOT_NOTHING
from caselens.config import DATA, load_settings
from caselens.contradictions import GAP, HARD, NONE, SOFT, describe
from caselens.custody import CustodyLog, TamperError, interruption
from caselens.db import connect
from caselens.evidence import INGEST, read_evidence
from caselens.exhibits import MISTAKE
from caselens.importer import ANCHOR_DIR
from caselens.labwords import (covers, described, flags_beside, labels, list_source, narrated, not_approved,
                               outcome, statement, steps_of, taken_back, target_name, when)
from caselens.localtime import UTC, local, span
from caselens.parse import OWN_EXPERIMENT, safe
from caselens.printing import make_pdf
from caselens.review import load_review
from caselens.speed import (MARK_ERROR_FRAMES, OWN_MARK_ERROR_FRAMES, action_text,
                            check_speed, check_timed_speed)
from caselens.suggest import (CASE_NOTES, HEADING, SPEED_NOTES, suggest_pair,
                              suggest_speed)
from caselens.version import software_version
from caselens.video import read_frames, read_timed_frames

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = DATA / "reports"
ACTION = "REPORT"
NOT_RELEASED = "results not released"
SPEED_ACTION = re.compile(r"(?:OWN )?SPEED [A-Z]+ f(\d{1,9})-(\d{1,9})(?: \S+)?")
NO_EVIDENCE = "NO EVIDENCE IMPORTED"
PASSED = "FILES AND CUSTODY LOG PASSED"  # and nothing more: flags and findings can be open
COVERS = ("Passed means that the files and the custody log match what was recorded. It does not say"
          " that an entry is true, and it does not settle a flag, a conflict or a gap.")
HASH_COVERS = ("The recorded SHA-256 covers this PDF file exactly as downloaded, not a printed or"
               " re-saved copy.")
# Nothing is loaded and no script runs, whatever the page holds.
POLICY = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\';'
          " style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">")
HASH = re.compile(r"[0-9a-f]{64}")

# Column widths in percent. Each set adds up to 100, so no table is wider than the page.
SUMMARY, FILES, SHARED = (24, 16, 60), (28, 56, 16), (12, 10, 29, 12, 25, 12)
TIMELINE, CUSTODY = (28, 10, 8, 10, 18, 10, 16), (5, 13, 10, 20, 14, 19, 19)
UNVERIFIED = (11, 5, 12, 10, 17, 13, 16, 16)
LISTS, ITEMS = (8, 20, 14, 22, 36), (28, 14, 13, 18, 17, 10)
HISTORY, REGISTER = (6, 13, 13, 18, 10, 14, 14, 12), (30, 14, 56)
FORM, COMPARED, PERSONS = (26, 40, 34), (32, 20, 14, 34), (20, 30, 50)
JOURNEY, SPEEDS = (6, 26, 20, 28, 20), (12, 18, 14, 56)
STORED, BOOKMARKS, FRAMES = (36, 64), (8, 14, 36, 42), (8, 14, 44, 34)
MARKS, PHOTOS = (7, 13, 11, 21, 12, 12, 12, 12), (7, 13, 11, 10, 18, 11, 17, 13)

# Black and white only: meaning is carried by words and borders, never by colour.
STYLE = """
@page { size: A4; margin: 12mm 13mm 16mm;
  @bottom-right { content: "Page " counter(page) " of " counter(pages);
    font: 8pt Arial, sans-serif; } }
body { color: #000; background: #fff; font: 10pt/1.4 Arial, sans-serif; margin: 0; overflow-wrap: anywhere; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; }
table.data { margin: .5em 0 1em; font-size: 8pt; line-height: 1.35; }
table.data th, table.data td { border: 1px solid #000; padding: .3em .45em;
  text-align: left; vertical-align: top; overflow-wrap: anywhere; }
table.data th { border-bottom-width: 2px; }
table.data td.lines { white-space: pre-wrap; }
table.data td.hash { font: 7.5pt/1.35 Consolas, monospace; }
table.page > thead > tr > th { text-align: left; font-weight: normal; padding: 0 0 1em; }
table.page > tbody > tr > td { padding: 0; }
.banner { border: 1.5px solid #000; padding: .4em .7em; font-size: 7.5pt; line-height: 1.35; }
.banner strong { font-size: 11pt; }
.banner p { margin: .1em 0; }
.verdict { border: 2px solid #000; padding: .3em .6em; font-weight: bold; font-size: 11pt; }
.failed { border: 6px double #000; }
.item { border-left: 3px solid #000; padding-left: .8em; margin: 1.1em 0; break-inside: avoid; }
.item.runs { break-inside: auto; orphans: 3; widows: 3; }
.item.runs > p:has(strong) { break-after: avoid; }
p, li { margin: .25em 0; overflow-wrap: anywhere; orphans: 2; widows: 2; }
ul { margin: .4em 0; padding-left: 1.5em; }
h2 { font-size: 14pt; border-bottom: 1px solid #000; margin: 1.4em 0 .6em; break-after: avoid; }
h2:first-of-type { margin-top: 0; }
h3 { font-size: 11.5pt; margin: 1.3em 0 .3em; break-after: avoid; }
.typed { white-space: pre-wrap; border: 1px solid #000; padding: .3em .6em; }
p.lead { break-after: avoid; }
tr { break-inside: avoid; }
table.page > tbody > tr { break-inside: auto; }
""" + vehicleview.MAP_STYLE

LIMITS = (
    "Statement times are treated as exact. People remember times less precisely than that,"
    " so a conflict involving a statement may be a memory error.",
    "A device record places the device, not necessarily the person.",
    "Pairs are judged one at a time. Three records that are only impossible together are not"
    " detected.",
    "Travel times come from the case's table and are not checked.",
    "Each clock reading is assumed to be within 5 s. Clock drift over time is not modelled.",
    "The speed check gives the average speed between two marks, not the peak speed. It relies"
    " on the stated distance and on the picked frames.",
    "The custody log is tamper-evident, not tamper-proof. Someone who can change both the"
    " database and the saved latest hash can rewrite it without being noticed.",
    "A scene record shows what was entered. It cannot show that an entry is true or that the"
    " checklist was complete.",
    "An exhibit's record shows what was entered. It cannot show that an entry is true, or that"
    " nothing was left out. Names are not checked.",
    "Lab results and notes are shown as they were typed. CaseLens does not check them, and a second"
    " person is only a second name.",
    "A description of how an examination was done may have begun as a draft by a local AI model. The report"
    " says so beside it, and shows only the text that the examiner edited and approved.",
    "Vehicle records say what a log or a person recorded. They do not show the way between two records,"
    " and they do not identify the driver. The map and the road distances come from the case's files and"
    " are not checked.",
    "What a video file says about itself can be wrong or changed. Repeated frames and gaps in the frame"
    " times have ordinary causes, and none of them shows that a video was edited or that it was not.",
)


@dataclass(frozen=True)
class Report:
    data: bytes
    sha256: str
    passed: bool
    recorded: bool
    imported: bool
    built_at: datetime
    verdict: str = ""  # what passed, in words; "" if a check failed


def _speed_results(review, log, case_dir):
    """Work out every recorded speed result again. Return (list of (entry, result), problems).

    A difference does not say why: the file, the log or the software may have changed.
    """
    entries = [e for e in review.custody if e.action.startswith(("SPEED", "OWN SPEED"))]
    if not entries:
        return [], []

    def differs(entry):
        return (f"the speed result in custody log entry {entry.sequence} does not match the"
                " one worked out again for this report. The file, the log or the software"
                " version may differ")

    check = review.case and review.case.speed_check
    if check is None:
        return [], [differs(e) for e in entries]
    own = review.data_label == OWN_EXPERIMENT
    try:
        data = read_evidence(log, case_dir, check.video)
        timing, frames = (read_timed_frames if own else read_frames)(data)
    except (TamperError, ValueError, OSError) as error:
        return [], [f"the recorded speed results could not be worked out again: {error}"]
    digest = hashlib.sha256(data).hexdigest()
    results, problems = [], []
    for entry in entries:
        picked = SPEED_ACTION.fullmatch(entry.action)
        start, end = map(int, picked.groups()) if picked else (0, 0)
        if (not picked or max(start, end) >= len(frames)
                or (entry.file_path, entry.file_hash) != (check.video, digest)):
            problems.append(differs(entry))
            continue
        result = (check_timed_speed if own else check_speed)(
            start, end, timing, check.distance_m, check.distance_error_m,
            check.claim_kmh_low, check.claim_kmh_high)
        if action_text(start, end, result, own) != entry.action:
            problems.append(differs(entry))
        results.append((entry, result))
    return results, problems


def _text(value):
    return escape(safe(value))


class Lines(str):
    """Typed text that keeps its lines, spaces and tabs in a table."""


def _lines(text):
    """Hidden characters show as codes, but not lines and tabs."""
    return "\n".join("\t".join(map(_text, line.split("\t"))) for line in text.split("\n"))


def _p(value):
    return f"<p>{_text(value)}</p>"


def _bullets(values):
    return "<ul>" + "".join(f"<li>{_text(v)}</li>" for v in values) + "</ul>"


def _lead(value):
    """A line that stays with the table below it."""
    return f'<p class="lead">{_text(value)}</p>'


def _cell(value):
    if isinstance(value, Lines):
        return f'<td class="lines">{_lines(value)}</td>'
    kind = ' class="hash"' if HASH.fullmatch(str(value)) else ""
    return f"<td{kind}>{_text(value)}</td>"


def _table(columns, rows, widths):
    if len(widths) != len(columns):
        raise ValueError("every column needs a width")
    cols = "".join(f'<col width="{width}%">' for width in widths)
    head = "".join(f"<th>{_text(c)}</th>" for c in columns)
    body = "".join("<tr>" + "".join(map(_cell, row)) + "</tr>"
                   for row in rows)
    return (f'<table class="data"><colgroup>{cols}</colgroup><thead><tr>{head}</tr></thead>'
            f"<tbody>{body}</tbody></table>")


def _advice(suggestions):
    if not suggestions:
        return ""
    return _p(HEADING) + _bullets(f"{s.what} Why: {s.why}" for s in suggestions)


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _verdict(review):
    """What passed, with the number of flags that still need explanation beside it."""
    beside = open_flags(review).upper()
    if counted := unconfirmed(review):
        beside += f". {counted[0]} OF {counted[1]} HANDOVERS WITHOUT RECEIVER CONFIRMATION"
    return (("" if review.imported else f"{NO_EVIDENCE}. ") + PASSED
            + (f". {beside}" if beside else ""))


def _summary(review, speeds, problems):
    if problems:
        return '<p class="verdict failed">CHECKS FAILED</p>' + _p(
            "Findings, suggestions, speed results, clock offsets, the timeline, any scene"
            " record, any exhibits, any lab record and any added files are left out, because they could rest on changed evidence.") + _bullets(problems)
    if not review.imported:
        verdict = _p(
            "The custody log, the files of any scene record, any exhibits and any lab record, and any"
            " added files were checked again for this report. There is no evidence yet, so there is nothing to compare.")
        name = ""
    else:
        verdict = _p(
            "The custody log, every recorded file, the stored events, every recorded speed"
            " result, the files of any scene record, any exhibits and any lab record, and any added"
            " files were checked again for this report.")
        name = _p(f"Case name: {review.case.name}")
    verdict = f'<p class="verdict">{_text(_verdict(review))}</p>' + verdict + _p(COVERS)
    # The last fact is the check result, which is stated above.
    rows = [(f"{f.label} pairs" if f.label in (HARD, SOFT, GAP) else f.label, f.value, f.note)
            for f in overview(review)[:-1]]
    rows += _exhibit_counts(review)
    if review.lab:
        rows.append(("Lab record", _count(len(review.lab.entries), "entry", "entries"),
                     f"Results released: {_released(review)}. Only results and notes that were"
                     " released are shown, under Lab workflow. Identity is not verified."))
    if review.added:
        rows.append(("Added files", _count(len(review.added.files), "file", "files"),
                     "What was read and marked in videos is shown under Videos. What was checked in images"
                     " and documents is not in this report."))
    if review.imported:
        rows.append(("Speed results", f"{len(speeds)} recorded" if review.case.speed_check
                     else "No claim", "; ".join(entry.action for entry, _ in speeds)))
    return (name + verdict + _table(("what", "result", "note"), rows, SUMMARY)
            + _p("Read this with the limits at the end of the report."))


def _custody_notes(review, log_damaged):
    latest = review.custody[-1].entry_hash if review.custody else "none"
    if log_damaged:
        recorded = ("NOT RECORDED: the custody log is damaged and accepts no entries, so this"
                    " report's hash is not in it. The latest hash above is as found.")
    else:
        recorded = (f"This report's SHA-256 is recorded in the custody log as a {ACTION} entry,"
                    " made after the report was built. The latest hash above is from before the"
                    f" {ACTION} entry, which is therefore not listed here.")
    return (_p(f"Custody log entries: {len(review.custody)}")
            + _p(f"Latest custody hash: {latest}") + _p(recorded) + _p(HASH_COVERS)
            + _p("The custody log is append-only and hash-chained: tamper-evident, not"
                 " tamper-proof."))


def _offsets(review):
    if not review.offsets:
        return _p("This case has no clock sources.")
    zone, parts = review.zone, [_p("Offset = source clock minus reference clock.")]
    for o in review.offsets:
        limits = "" if o.low is None else f", {o.low:+d} s to {o.high:+d} s"
        parts.append((_lead if o.shared else _p)(f"{o.source}: {o.status}{limits}. {o.message}"))
        if o.shared:
            parts.append(_table(
                ("ref", "source line", "source time", "reference line", "reference time",
                 "difference"),
                [(s.ref, s.source_line, f"{local(s.source_time, zone)} {zone}",
                  s.reference_line, f"{local(s.reference_time, zone)} {zone}",
                  f"{s.difference:+d} s") for s in o.shared], SHARED))
    return "".join(parts)


def _findings(review):
    if review.data_label == OWN_EXPERIMENT:
        return _p("This case holds only a speed clip, so there are no records to compare.")
    counts = Counter(f.label for f in review.findings)
    parts = [_p(f"Pairs compared: {len(review.findings)}. Consistent pairs, not listed:"
                f" {counts[NONE]}."),
             _p("HARD means the two records cannot both be correct; it does not say which is"
                " wrong. SOFT means some allowed times conflict and others do not. GAP means"
                " something needed is unknown.")]
    if counts[SOFT] or counts[GAP]:
        parts.append(_bullets(CASE_NOTES))
    for label in (HARD, SOFT, GAP):
        for f in (f for f in review.findings if f.label == label):
            travel = "none used" if f.travel is None else f"{f.travel} s"
            parts.append(
                f'<div class="item"><p><strong>{label}</strong> subject {_text(f.a.subject)}</p>'
                + _p(f"A: {describe(f.a, review.zone)}") + _p(f"B: {describe(f.b, review.zone)}")
                + _p(f"Travel time: {travel}") + _p(f"Rule: {f.rule}")
                + _advice(suggest_pair(f, review.offsets)) + "</div>")
    return "".join(parts)


def _speed(review, speeds):
    check = review.case.speed_check
    if check is None:
        return _p("This case has no speed claim.")
    rule = (f"+/- {OWN_MARK_ERROR_FRAMES} frames, using each frame's own time"
            if review.data_label == OWN_EXPERIMENT
            else f"+/- {MARK_ERROR_FRAMES} frame, at the video's steady frame rate")
    parts = [_p(f"Claim: {check.claim_kmh_low:.1f} to {check.claim_kmh_high:.1f} km/h."
                f" Distance between the marks: {check.distance_m} m,"
                f" +/- {check.distance_error_m} m. Video: {check.video}."),
             _p(f"Allowed error in each picked frame: {rule}."),
             _p(f"{len(speeds)} recorded result{'' if len(speeds) == 1 else 's'}. Every"
                " recorded attempt is listed.")]
    advised = False
    for entry, result in speeds:
        advice = _advice(suggest_speed(result, check))
        advised = advised or bool(advice)
        parts.append(f'<div class="item"><p><strong>{_text(entry.action)}</strong></p>'
                     + _p(f"Custody log entry {entry.sequence},"
                          f" {local(entry.timestamp)} {UTC}")
                     + _p(result.reason) + advice + "</div>")
    return "".join(parts) + (_bullets(SPEED_NOTES) if advised else "")


def _timeline(review):
    if not review.events:
        return _p("This case holds only a speed clip, so there are no events.")
    ordered = sorted(review.events, key=lambda e: (
        e.start_time is None, e.start_time.timestamp() if e.start_time else 0,
        e.source_file, e.source_line))
    return _lead("'within' is one moment in the range; 'throughout' is the whole of it.") + _table(
        ("time range", "kind", "subject", "place", "source", "module", "description"),
        [("time unknown" if e.start_time is None
          else span(e.start_time, e.end_time, review.zone),
          e.time_kind or "", e.subject, e.location or "unknown place",
          f"{e.source_file} line {e.source_line}", e.module, e.description) for e in ordered], TIMELINE)


def _vehicles(review):
    """Each vehicle's records in order, every gap between them, and the speed check if a limit is set."""
    fleet, limit = review.case.vehicles, vehicles.limit_of(review.vehicles)
    parts = [_p(vehicles.NOT_DRIVER), _p(vehicles.NO_ROUTE), _p("What a witness said is a person's account, not a measurement."),
             _p(vehicles.limit_words(limit) + f". Entry {limit.sequence}, {local(limit.at)} {UTC}." if limit
                else vehicles.NOT_RUN)]
    if limit:
        parts.append(_p(vehicles.SPEED_MEANING))
    if review.vehicles and (earlier := [x for x in review.vehicles.limits if x is not limit]):
        parts += [_p("Other limit entries:"), _bullets(
            f"Entry {x.sequence}, by {x.actor}, {local(x.at)} {UTC}:"
            f" {'checking stopped' if x.kmh is None else f'{x.kmh:g} km/h'}. Reason: {x.reason}" for x in earlier)]
    for code in fleet.codes:
        parts.append(f"<h3>{_text(code)}</h3>")
        records = vehicles.records_of(review.events, code)
        if not records:
            parts.append(_p("No record names this vehicle."))
            continue
        rows = [("", vehicleview.gap_words(r, review.zone), "", "", "") if r.event is None
                else _vehicle_row(r.number, r.event, review.zone) for r in vehicles.journey(records)]
        if later := vehicles.untimed(records):
            rows.append(("", vehicleview.UNTIMED, "", "", ""))
            rows += [_vehicle_row(number, event, review.zone) for number, event in later]
        parts += [_table(("#", "time", "place", "what was recorded", "source"), rows, JOURNEY),
                  _lead(vehicles.MAP_NOTE), vehicleview.map_html(fleet.places, records)]
        if limit:
            found = vehicles.speeds(records, fleet.distances, limit.kmh)
            parts.append(_p(f"Pairs of records at different or unknown places: {vehicles.counted(found)}."))
            listed = [(f"{s.a} and {s.b}", s.result, f"{s.metres} m" if s.metres else "not known", s.why)
                      for s in found if s.result != vehicles.WITHIN]
            if listed:
                parts.append(_table(("records", "result", "road", "why"), listed, SPEEDS))
    return "".join(parts)


def _vehicle_row(number, event, zone):
    return (number, vehicleview.when(event, zone), event.location or "unknown place", event.description,
            f"{event.source_file} line {event.source_line}")


def _scene(review):
    state = review.scene
    if state is None:
        return _p("No scene was recorded for this case.")
    parts = [_p(scene.count_unmarked(state)), _p(scene.ENTRY_TIMES),
             _p("Reasons are the officer's own words, not checked."), _p(INCOMPLETE)]
    if not state.rows:
        parts.append(_p(f"{NONE_VERIFIED}. {NOT_NOTHING}"))
    for title, (columns, rows), widths in (
            ("What was chosen, and when the list was made", scene.list_table(state), LISTS),
            ("Items", scene.item_table(state), ITEMS),
            ("Every mark, corrections included", scene.mark_table(state), MARKS),
            ("Photos. They are staged, are not shown here, and were never opened",
             scene.photo_table(state), PHOTOS)):
        parts.append(_lead(f"{title}:") + (_table(columns, rows, widths) if rows
                                           else _p("none")))
    return "".join(parts)


def _held(review):
    return review.exhibits.exhibits if review.exhibits else []


def _exhibit_counts(review):
    held = _held(review)
    fact = exhibit_fact(review)
    if not held:
        return [(fact.label, fact.value, fact.note)]
    explained = sum(bool(e.explained(f)) for e in held for f in custodychecks.check(e))
    missing = diary_missing(review)
    return [("Exhibits", len(held), ", ".join(e.number for e in held)),
            (fact.label, fact.value,
             f"{fact.note} {explained} with an explanation recorded"
             + (f", {missing} without a case diary reference" if missing else "")
             + ". An explained flag stays.")] + (
        [("Handovers without receiver confirmation", f"{counted[0]} of {counted[1]}",
          "Shown for information. A missing confirmation is not a flag.")]
        if (counted := unconfirmed(review)) else [])


def _entries(numbers):
    return ("entry " if len(numbers) == 1 else "entries ") + ", ".join(map(str, numbers))


def _said(explanation):
    e = explanation
    return _p(f"Explanation by {e.actor}, {local(e.entered)} {UTC}, entry {e.sequence}: {e.text}")


def _flag(exhibit, number, flag):
    """What is missing, the entries behind it, and what was asked and said. Never a cause."""
    given = exhibit.explained(flag)
    said = "".join(map(_said, given)) + (
        _p("In that person's own words, not checked. The flag stays.") if given else "")
    diary = custodychecks.diary(exhibit, flag)
    if diary is not None:
        said += _p(f"Case diary reference: {diary}. {custodychecks.NOT_THE_DIARY}")
    return (f'<div class="item"><p>Flag {number}: {_text(flag.kind)}. '
            f'<strong>{"EXPLANATION RECORDED" if given else "NEEDS EXPLANATION"}</strong></p>'
            + _p(flag.text) + _p(f"Question: {flag.ask}")
            + _p(f"From custody log {_entries(flag.events)}.") + said + "</div>")


def _confirmations(exhibit):
    """Each handover that counts, then every confirmation that was corrected or left behind."""
    handovers = exhibit.handovers()
    counting = [exhibit.confirmation(e) for e in handovers]
    lines = []
    for e, c in zip(handovers, counting):
        line = f"Handover to {e.receiver}, entry {e.sequence}. {custodychecks.confirmed(exhibit, e)}"
        if c and c.corrects:
            line += f", corrects entry {c.corrects}: {c.why}"
        lines.append(line)
    for c in exhibit.confirmations:
        if c not in counting:
            when = (f"{local(c.at, exhibit.zone).removesuffix(':00')} {exhibit.zone}" if c.at
                    else "time not known")
            what = f"confirmation by {c.name}, {when}" if c.by else (
                f"takes back the confirmation in entry {c.corrects}: {c.why}")
            lines.append(f"Does not count now: entry {c.sequence}, about handover entry"
                         f" {c.handover}, {what}")
    return _lead(f"{custodychecks.CONFIRMATION}") + _bullets(lines) if lines else ""


def _reason(event):
    return ". ".join(filter(None, (event.reason, event.permission and
                                   f"Court permission reference: {event.permission}")))


def _old_marks(exhibit):
    """Every earlier change of the DNA mark, and the latest one if it took the mark back."""
    marks = exhibit.marks[:-1] if exhibit.dna else exhibit.marks
    return [f"Entry {m.sequence}: {'marked' if m.on else 'mark taken back'}, for DNA examination, by"
            f" {m.actor}, {local(m.entered)} {UTC}: {m.why}" for m in marks]


def _exhibit(exhibit):
    def when(event):
        if event.at is None:
            return "not known"
        return f"{local(event.at, exhibit.zone).removesuffix(':00')} {exhibit.zone}"

    flags = custodychecks.check(exhibit)
    parts = [f"<h3>Exhibit {_text(exhibit.number)}: {_text(exhibit.type)}</h3>",
             _lead(f"Description: {exhibit.description}"),
             *([_lead(f"Taken from: exhibit {exhibit.taken_from}")] if exhibit.taken_from else []),
             _lead(f"Collected at: {exhibit.place}. Packaging: {exhibit.packaging}."),
             _lead(f"Has it now, going by the record: {custodychecks.holder_now(exhibit)}."),
             _lead("Every custody entry, in the order entered, corrections included:"),
             _table(("entry", "event", "time", "from and to", "seal", "reason", "correction",
                     "entered"),
                    [(e.sequence, e.kind + (" at the FSL" if e.at_lab else ""),
                      "" if e.kind == MISTAKE else when(e), _between(e),
                      "" if e.kind == MISTAKE else e.seal or "not recorded",
                      _reason(e), exhibit.standing(e),
                      f"{local(e.entered)} {UTC} by {e.actor}") for e in exhibit.events], HISTORY),
             _confirmations(exhibit),
             _bullets([custodychecks.late_note(exhibit), *custodychecks.transit_notes(exhibit),
                       *custodychecks.court_notes(exhibit), *_old_marks(exhibit)])]
    if flags:
        parts += [_flag(exhibit, n, f) for n, f in enumerate(flags, start=1)]
    else:
        parts.append(_p("No flags. The entries agree with each other. That does not show that they"
                        " are true or complete."))
    for old in exhibit.explanations:
        if not any(old in exhibit.explained(f) for f in flags):
            parts.append('<div class="item">' + _p(
                f"An explanation was recorded about the flag '{old.kind}' on"
                f" {_entries(old.events)}. The record has changed since, and that flag is no longer"
                " shown.") + _said(old) + "</div>")
    return "".join(parts)


def _between(event):
    """Who had it, or who gave it to whom, with the carrier if one was named."""
    text = event.name_of("giver")
    if event.receiver:
        text += f" to {event.name_of('receiver')}"
    return text + (f", carried by {event.name_of('carrier')}" if event.carrier else "")


def _exhibits(review):
    if not _held(review):
        return _p("No exhibits were added to this case.")
    state = review.exhibits
    parts = [_p(custodychecks.MEANING),
             _p("Entry numbers are those of the custody log, which lists the hash of each entry."),
             *map(_exhibit, state.exhibits)]
    if state.holders or state.retired:
        rows = [(h.name, h.kind, "Before: " + ", ".join(h.earlier) if h.earlier else "")
                for h in state.holders]
        rows += [(r.name, "retired name", (f"Replaced by {r.replacement}. " if r.replacement else "")
                  + f"Reason: {r.why}. By {r.actor}, {local(r.entered)} {UTC},"
                    f" entry {r.sequence}") for r in state.retired]
        parts += ["<h3>People and places registered in this case</h3>",
                  _table(("name", "kind", "note"), rows, REGISTER)]
    return "".join(parts)


def _released(review):
    """How many results stand as released now."""
    return sum(review.lab.released_now(r) is not None for r in review.lab.current(lab.RESULT))


def _typed(text):
    """Kept with its lines, spaces and tabs. Hidden characters show as codes."""
    return f'<div class="typed">{_lines(text)}</div>'


def _form(review, version):
    """The form of a released version, with what was said about its flags before the release."""
    form = version.data.get("form")
    parts = [_lead(f"{forms.title(form)}. {lab.AS_TYPED}"),
             _table(("field", "recorded", "source of the field"),
                    [(label, value if HASH.fullmatch(value) else Lines(value), source)
                     for label, value, source in forms.lines(form)], FORM)] if form else [
                         _p(lab.NO_FORM_USED)]
    for name, text in lab.form_flags(version).items():
        given, later = review.lab.explained_until(
            version, name, review.lab.last_release(version))
        parts.append(f"<p>{_text(text)}. <strong>"
                     f"{'EXPLANATION RECORDED' if given else 'NEEDS EXPLANATION'}</strong></p>")
        parts += [_p(f"Explanation by {lab.named(e.data['by'], review.exhibits)}, {when(e)}:"
                     f" {e.data['text']}. Entry {e.sequence}. The flag stays.") for e in given]
        if later:
            parts.append(_p(f"{_count(later, 'explanation', 'explanations')} entered after the release"
                            f" {'is' if later == 1 else 'are'} not shown."))
    if not form:
        return "".join(parts)
    notes = [f"{n}." for n in forms.unchecked(form, lab.examined_on(version))]
    if left := forms.missing(form):
        notes.append(f"Needed fields that are not recorded: {', '.join(left)}.")
    return "".join(parts + [_p(n) for n in notes + forms.rules(form["definition"])])


def _narrative(review, version):
    """How the examination was done, as the examiner approved it before the release. Never a draft."""
    if entry := review.lab.narrative(version):
        return _lead("How the examination was done") + _typed(entry.data["text"]) + _p(narrated(entry, review))
    return _p(said) if (said := not_approved(version, review)) else ""


def _reruns(review, version):
    """One line for each earlier version that this one stands in for, without its results."""
    return "".join(_p(f"Version {number} (entry {v.sequence}) was replaced and never released."
                      f" {'; '.join(wrong)}. Its results are not shown.")
                   for number, v, wrong in review.lab.replaced(version))


def _compared(review, version):
    """What a released version covers: each item as described by then, and the exact outcomes it lists."""
    state, listed = review.lab, compare.covered(review.lab, version)
    if not listed:
        return ""
    last = state.last_release(version)
    parts = [_p(labels(version, review))] if labels(version, review) else []
    parts += [_p(f"{covers(version)} {compare.NO_ALGORITHM} {compare.SCREENS_ONLY}")]
    for first in dict.fromkeys(e.data["questioned"] for e in listed):
        q = [e for e in state.versions(compare.item(state, first)) if e.sequence <= last]
        targets = {t.key: t for t in compare.targets(state, first)}
        mine = [e for e in listed if e.data["questioned"] == first]
        parts.append(f"<p><strong>{_text(compare.DISCIPLINES[q[-1].data['kind']].name)} comparison:"
                     f" {_text(q[-1].data['item'])}</strong></p>")
        for e in q:
            parts += [_typed(e.data["text"]), _p(described(e, review))]
        lists = {targets[e.data["target"]].entry.sequence: targets[e.data["target"]].entry for e in mine}
        parts += [_p(list_source(e, review)) for e in lists.values() if e.kind == compare.CANDIDATES]
        parts.append(_table(("compared with", "by", "outcome", "note"),
                            [(target_name(targets[e.data["target"]], review), *outcome(e, review))
                             for e in mine], COMPARED))
    return "".join(parts)


def _persons(review):
    """The case codes and their roles. The Lab screen shows the examiners the codes only."""
    people = review.lab.current(compare.PERSON)
    return _lead("Persons, by case code:") + _table(
        ("case code", "role", "entry"),
        [(e.data["code"], e.data["role"], e.sequence) for e in people], PERSONS) if people else ""


def _lab_result(review, result, beside):
    """Every version of a result that was released, and nothing of a newer one."""
    state, parts = review.lab, []
    for version, label in state.shown(result):
        if label == lab.UNRELEASED:
            continue
        last = state.last_step(version)
        number = state.versions(result).index(version) + 1
        parts.append(
            f"<p><strong>Version {number}: {_text(label)}</strong></p>"
            + _typed(version.data["text"])
            + _form(review, version) + _narrative(review, version) + _reruns(review, version)
            + _compared(review, version)
            + _p(f"By {lab.named(version.data['by'], review.exhibits)}, {when(version)}. Entry"
                 f" {version.sequence}. {lab.AS_TYPED}")
            + (_p(said) if (said := statement(version, review)) else "")
            + "".join(_p(text) for e, text in steps_of(version, review) if e.sequence <= last))
    return (f'<div class="item runs"><p><strong>Result {state.number(result)}</strong></p>'
            + _p(f"{beside}. Flags do not block a release. {lab.NOT_VERIFIED}")
            + "".join(parts) + "</div>")


def _lab_note(review, note, label, releases):
    return (f'<div class="item"><p><strong>Note {review.lab.number(note)}: {_text(label)}</strong>'
            "</p>" + _typed(note.data["text"])
            + _p(f"By {lab.named(note.data['by'], review.exhibits)}, {when(note)}. Entry"
                 f" {note.sequence}. {lab.AS_TYPED} Part of the release in"
                 f" {_entries([r.sequence for r in releases])}.") + "</div>")


def _lab_exhibit(review, exhibit):
    state, held = review.lab, review.exhibits

    def said(entry, text):
        return f"{text}. Entry {entry.sequence}"

    asked = [f"{state.number(q)}. {q.data['text']}" for q in state.questions(exhibit.id)]
    sent = [said(s, when(s)) for s in state.submissions(exhibit.id)]
    desk = [said(d, f"{d.data['choice'].capitalize()} by {lab.named(d.data['by'], held)}, {when(d)}"
                 + (f". Reason: {d.data['reason']}" if d.data["reason"] else ""))
            for d in state.decisions(exhibit.id)]
    given = [said(a, f"{lab.named(a.data['by'], held)}, {when(a)}")
             for a in state.about(lab.ASSIGNMENT, exhibit.id)]
    results = state.about(lab.RESULT, exhibit.id)
    out = [r for r in results if state.releases(r)]
    parts = [f"<h3>Exhibit {_text(exhibit.number)} in the lab</h3>", _bullets([
        f"Questions: {'; '.join(asked) or lab.NO_QUESTION}",
        f"Submitted: {'; '.join(sent) or lab.NOT_RECORDED}",
        f"Receiving desk: {'; '.join(desk) or lab.NOT_RECORDED}",
        f"Examiner: {'; '.join(given) or lab.NOT_RECORDED}"])]
    told = {e.data["questioned"] for r in out for v, _, _ in state.releases(r)
            for e in compare.covered(state, v)}
    if waiting := sum(state.first(q).sequence not in told for q in compare.items(state, exhibit.id)):
        parts.append(_p(f"{_count(waiting, 'comparison record', 'comparison records')} on this exhibit"
                        f" {'is' if waiting == 1 else 'are'} not released, so not shown."))
    if not out:
        return "".join(parts) + f"<p><strong>{NOT_RELEASED}</strong></p>"
    parts += [_lab_result(review, r, flags_beside(exhibit)) for r in out]
    parts += [_p(taken_back(*found)) for found in state.taken_back(exhibit.id)]
    if left := len(results) - len(out):
        parts.append(_p(f"{left} more {'result' if left == 1 else 'results'} on this exhibit"
                        f" {'is' if left == 1 else 'are'} not released, so not shown."))
    parts += [_lab_note(review, *n) for n in state.released_notes(exhibit.id)]
    return "".join(parts)


def _lab(review):
    """What was asked, sent and decided, and only the results and notes that were released."""
    state = review.lab
    loose = [f"{state.number(q)}. {q.data['text']}" for q in state.current(lab.QUESTION)
             if not q.data["exhibits"]]
    return (_p(f"{lab.NOT_VERIFIED} The entries as they stand now. The custody log lists every"
               " entry, corrections included.")
            + _p("Only results and notes that were released are shown. The notes on an exhibit are"
                 " released with its result, as they stood then.")
            + (_p("Questions with no exhibit chosen:") + _bullets(loose) if loose else "")
            + _persons(review) + "".join(_lab_exhibit(review, e) for e in _held(review)))


def _by(entry):
    return f"Entry {entry.sequence}, by {entry.actor}, {local(entry.recorded)} {UTC}"


def _video(review, file):
    """One video: what was read from it, its bookmarks and the frames taken out of it."""
    data = file.entry.data
    exhibit = next((e.number for e in _held(review) if e.id == data["exhibit"]), "none recorded")
    parts = [f"<h3>Video: {_text(file.name)}</h3>", _bullets([
        f"{data['origin']}. {data['size']} bytes", f"Exhibit: {exhibit}",
        *([f"Note: {data['note']}"] if data["note"] else []),
        f"SHA-256: {file.sha256}", f"Added: {_by(file.entry)}"])]
    read = [c for c in file.checks if c.data["check"] == filechecks.FACTS]
    if not read:
        return "".join(parts) + _p("The facts of this video were not read, so there is nothing to show.")
    facts = read[-1].data["result"]
    parts += [_lead(f"What the file says about itself: {facts['container']['format']}"),
              _table(("fact", "as stored in the file"), facts["container"]["facts"], STORED)]
    for heading, short, lines, note in videofacts.words(facts):
        parts += [_p(f"{heading}: {short}.")] + ([_bullets(lines)] if lines else []) + (
            [_p(note)] if note else [])
    parts.append(_p(f"Facts read: {_by(read[-1])}."))
    if earlier := [c.sequence for c in read[:-1]]:
        parts.append(_p(f"They were also read before, in {_entries(earlier)}. Only the latest are shown."))
    marks = [(m.data["frame"], videofacts.at(m.data["seconds"]), Lines(m.data["note"]),
              f"{_by(m)}." + (f" Taken back: {gone.data['why']}. {_by(gone)}."
                              if (gone := file.unmarked.get(m.sequence)) else ""))
             for m in file.bookmarks]
    parts += [_lead("Bookmarks, the notes as they were typed:"),
              _table(("frame", "time", "note", "entry"), marks, BOOKMARKS)] if marks else [_p("No bookmarks.")]
    frames = [(f.data["frame"], videofacts.at(f.data["seconds"]), f.data["sha256"], _by(f))
              for f in file.frames]
    parts += [_lead("Extracted frames, each kept as a PNG. The pictures are not shown here:"),
              _table(("frame", "time", "SHA-256 of the PNG", "entry"), frames, FRAMES)] if frames else [
                  _p("No frames were extracted.")]
    return "".join(parts)


def _videos(review):
    """Only what was read from videos. What was checked in images and documents stays on the screen."""
    held = [f for f in review.added.files if f.kind == filechecks.VIDEO]
    others = Counter(f.kind for f in review.added.files if f.kind != filechecks.VIDEO)
    left = " and ".join(_count(others[k], k, f"{k}s") for k in (filechecks.IMAGE, filechecks.DOCUMENT)
                        if others[k])
    return (_p(f"{videofacts.MEANING} They are not flags or findings.")
            + _p("Frames are counted from 0. Times are those stored in the file.")
            + "".join(_video(review, f) for f in held)
            + (_p(f"Also added: {left}. What was checked in them is not in this report.") if left else ""))


def _custody(review, failed):
    columns = ("#", "time", "actor", "action", "file", "file hash", "entry hash")
    rows = [(e.sequence, f"{local(e.timestamp)} {UTC}", e.actor, e.action, e.file_path or "",
             e.file_hash or "", e.entry_hash) for e in review.custody]
    if failed:
        columns, rows = ("status",) + columns, [("NOT VERIFIED",) + row for row in rows]
    return _table(columns, rows, UNVERIFIED if failed else CUSTODY)


def render(review, speeds, problems, log_damaged, commit, built_at):
    """The whole page as text. problems: every failed check, including speed results."""
    sections = [("Summary", _summary(review, speeds, problems))]
    if not problems and review.imported:
        sections += [("Findings", _findings(review)), ("Speed results", _speed(review, speeds)),
                     ("Timeline", _timeline(review))]
        sections += [("Vehicle records", _vehicles(review))] if review.case.vehicles else []
    if not problems:
        sections += [("Exhibits", _exhibits(review))]
        sections += [("Lab workflow", _lab(review))] if review.lab else []
        if review.added and any(f.kind == filechecks.VIDEO for f in review.added.files):
            sections += [("Videos", _videos(review))]
        sections += [("Scene record", _scene(review))]
    if not problems and review.imported:
        sections += [("Clock offsets", _offsets(review))]
    sections += [("Files", _table(("file", "SHA-256 recorded on load", "check"), review.files,
                                  FILES)),
                 ("Custody log", _custody_notes(review, log_damaged)
                  + _custody(review, bool(problems))), ("Limits", _bullets(LIMITS))]
    body = "".join(f"<h2>{title}</h2>{content}" for title, content in sections)
    failed = ('<p class="verdict failed">CHECKS FAILED: this report has no findings</p>'
              if problems else "")
    if not problems and not review.imported:
        failed = f'<p class="verdict">{NO_EVIDENCE}</p>'
    # A table head is repeated by browsers at the top of every printed page.
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"{POLICY}"
        f"<title>CaseLens report {_text(review.case_id)}</title><style>{STYLE}</style></head>"
        '<body><table class="page"><thead><tr><th><div class="banner">'
        f"<strong>{_text(review.data_label)}</strong>{failed}"
        + _p(f"CaseLens report, case {review.case_id}. Built {local(built_at)} {UTC}.")
        + _p(f"Software commit: {commit}")
        + _p("Research prototype. It does not decide who is responsible for anything, and"
             " claims no legal or standards compliance.")
        + f"</div></th></tr></thead><tbody><tr><td>{body}</td></tr></tbody></table>"
        "</body></html>\n")


def build_report(conn, log, case_dir, actor):
    """Check everything, build the PDF, then record its hash.

    If the hash cannot be recorded there is no report. The one exception is a
    damaged log, which accepts no entries: that report says it is not recorded.
    """
    review = load_review(conn, log, case_dir)
    log_damaged = bool(log.inspect()[1])
    if (not log_damaged and not review.entered_here
            and not any(e.action == INGEST for e in review.custody)):
        raise ValueError(f"nothing has been imported for case {log.case_id}")
    problems, speeds = list(review.problems), []
    if not problems:
        speeds, problems = _speed_results(review, log, case_dir)
    built_at = datetime.now(timezone.utc)
    page = render(review, speeds, problems, log_damaged, software_version(), built_at)
    data = make_pdf(page.encode("utf-8"),
                    [review.data_label] + (["CHECKS FAILED"] if problems else []))
    digest = hashlib.sha256(data).hexdigest()
    if not log_damaged:
        latest = review.custody[-1].entry_hash
        if log.entries()[-1].entry_hash != latest:
            raise ValueError("the custody log changed while the report was built;"
                             " build the report again")
        log.append(actor, ACTION, None, digest)
    return Report(data, digest, not problems, not log_damaged, review.imported, built_at,
                  "" if problems else _verdict(review))


def file_name(case_id, report):
    return f"caselens-report-{case_id}-{report.built_at:%Y%m%dT%H%M%S%fZ}.pdf"


def main(argv=None, settings=None, anchor_dir=ANCHOR_DIR, report_dir=REPORT_DIR):
    parser = argparse.ArgumentParser(description="Build a PDF report of an imported case.")
    parser.add_argument("case_dir")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--actor", default="analyst")
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    conn, log_conn = connect(settings), connect(settings)
    try:
        log = CustodyLog(log_conn, args.case_id, anchor_dir)
        settled = log.recover()
        if settled:
            print(interruption(settled))
        report = build_report(conn, log, args.case_dir, args.actor)
        path = Path(report_dir) / file_name(args.case_id, report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(report.data)  # exactly the bytes that were hashed
    except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
        print(f"No report was saved: {safe(error)}")
        return 1
    finally:
        conn.close()
        log_conn.close()
    if not report.passed:
        print("CHECKS FAILED. The report has no findings.")
    else:
        print(report.verdict)
        if not report.imported:
            print("The report holds only what was entered in CaseLens.")
    print(f"saved to {path}\nSHA-256 {report.sha256}"
          + ("" if report.recorded else "\nNOT RECORDED: the custody log is damaged"))
    print(HASH_COVERS)
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
