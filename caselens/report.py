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

from caselens import custodychecks, scene
from caselens.cases import diary_missing, exhibit_fact, open_flags, overview, unconfirmed
from caselens.checklist import INCOMPLETE, NONE_VERIFIED, NOT_NOTHING
from caselens.config import DATA, load_settings
from caselens.contradictions import GAP, HARD, NONE, SOFT, describe
from caselens.custody import CustodyLog, TamperError, interruption
from caselens.db import connect
from caselens.evidence import INGEST, read_evidence
from caselens.exhibits import MISTAKE
from caselens.importer import ANCHOR_DIR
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
MARKS, PHOTOS = (7, 13, 11, 21, 12, 12, 12, 12), (7, 13, 11, 10, 18, 11, 17, 13)

# Black and white only: meaning is carried by words and borders, never by colour.
STYLE = """
@page { size: A4; margin: 12mm 13mm 16mm;
  @bottom-right { content: "Page " counter(page) " of " counter(pages);
    font: 8pt Arial, sans-serif; } }
body { color: #000; background: #fff; font: 10pt/1.4 Arial, sans-serif; margin: 0; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; }
table.data { margin: .5em 0 1em; font-size: 8pt; line-height: 1.35; }
table.data th, table.data td { border: 1px solid #000; padding: .3em .45em;
  text-align: left; vertical-align: top; overflow-wrap: anywhere; }
table.data th { border-bottom-width: 2px; }
table.data td.hash { font: 7.5pt/1.35 Consolas, monospace; }
table.page > thead > tr > th { text-align: left; font-weight: normal; padding: 0 0 1em; }
table.page > tbody > tr > td { padding: 0; }
.banner { border: 1.5px solid #000; padding: .4em .7em; font-size: 7.5pt; line-height: 1.35; }
.banner strong { font-size: 11pt; }
.banner p { margin: .1em 0; }
.verdict { border: 2px solid #000; padding: .3em .6em; font-weight: bold; font-size: 11pt; }
.failed { border: 6px double #000; }
.item { border-left: 3px solid #000; padding-left: .8em; margin: 1.1em 0; break-inside: avoid; }
p, li { margin: .25em 0; overflow-wrap: anywhere; orphans: 2; widows: 2; }
ul { margin: .4em 0; padding-left: 1.5em; }
h2 { font-size: 14pt; border-bottom: 1px solid #000; margin: 1.4em 0 .6em; break-after: avoid; }
h2:first-of-type { margin-top: 0; }
h3 { font-size: 11.5pt; margin: 1.3em 0 .3em; break-after: avoid; }
p.lead { break-after: avoid; }
tr { break-inside: avoid; }
table.page > tbody > tr { break-inside: auto; }
"""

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


def _p(value):
    return f"<p>{_text(value)}</p>"


def _bullets(values):
    return "<ul>" + "".join(f"<li>{_text(v)}</li>" for v in values) + "</ul>"


def _lead(value):
    """A line that stays with the table below it."""
    return f'<p class="lead">{_text(value)}</p>'


def _cell(value):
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
            " record and any exhibits are left out, because they could rest on changed evidence.") + _bullets(problems)
    if not review.imported:
        verdict = _p(
            "The custody log and the files of any scene record and any exhibits were checked again"
            " for this report. There is no evidence yet, so there is nothing to compare.")
        name = ""
    else:
        verdict = _p(
            "The custody log, every recorded file, the stored events, every recorded speed"
            " result, and the files of any scene record and any exhibits were checked again for"
            " this report.")
        name = _p(f"Case name: {review.case.name}")
    verdict = f'<p class="verdict">{_text(_verdict(review))}</p>' + verdict + _p(COVERS)
    # The last fact is the check result, which is stated above.
    rows = [(f"{f.label} pairs" if f.label in (HARD, SOFT, GAP) else f.label, f.value, f.note)
            for f in overview(review)[:-1]]
    rows += _exhibit_counts(review)
    if review.lab:
        rows.append(("Lab record", _count(len(review.lab.entries), "entry", "entries"),
                     "Questions, submissions, desk decisions, examination, reviews and releases."
                     " They are listed in the custody log. This report does not show notes or"
                     " results yet, released or not."))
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
    if not problems:
        sections += [("Exhibits", _exhibits(review)), ("Scene record", _scene(review))]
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
