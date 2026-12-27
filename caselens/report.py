"""Build one self-contained HTML report of an imported case.

    python -m caselens.report data/sample_case --case-id demo-1

The checks run again for every report. If one fails, the report says so and has
no findings. The report's SHA-256 goes into the custody log. All text from case
files and the database goes through safe() and HTML escaping.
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

from caselens import scene

from caselens.checklist import INCOMPLETE, NONE_VERIFIED, NOT_NOTHING
from caselens.config import load_settings
from caselens.contradictions import GAP, HARD, NONE, SOFT, describe
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.evidence import INGEST, read_evidence
from caselens.importer import ANCHOR_DIR
from caselens.localtime import UTC, local, span
from caselens.parse import OWN_EXPERIMENT, safe
from caselens.review import load_review
from caselens.speed import (MARK_ERROR_FRAMES, OWN_MARK_ERROR_FRAMES, action_text,
                            check_speed, check_timed_speed)
from caselens.suggest import (CASE_NOTES, HEADING, SPEED_NOTES, suggest_pair,
                              suggest_speed)
from caselens.version import software_version
from caselens.video import read_frames, read_timed_frames

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "data" / "reports"
ACTION = "REPORT"
SPEED_ACTION = re.compile(r"(?:OWN )?SPEED [A-Z]+ f(\d{1,9})-(\d{1,9})(?: \S+)?")
NO_EVIDENCE = "NO EVIDENCE IMPORTED"
HASH_COVERS = "The recorded SHA-256 covers this HTML file only, not a printed PDF of it."

# Black and white only: meaning is carried by words and borders, never by colour.
STYLE = """
body { color: #000; background: #fff; font: 11pt/1.4 sans-serif; margin: 1.5em; }
table { border-collapse: collapse; width: 100%; }
table.data { margin: .5em 0; font-size: 9pt; }
table.data th, table.data td { border: 1px solid #000; padding: .25em .4em;
  text-align: left; vertical-align: top; }
table.data td.long { overflow-wrap: anywhere; }
table.page > thead > tr > th { text-align: left; font-weight: normal; padding: 0 0 .8em; }
table.page > tbody > tr > td { padding: 0; }
.banner { border: 2px solid #000; padding: .5em .7em; }
.banner strong { font-size: 13pt; }
.verdict { border: 2px solid #000; padding: .3em .6em; font-weight: bold; }
.failed { border: 6px double #000; }
.item { border-left: 3px solid #000; padding-left: .7em; margin: 1em 0; break-inside: avoid; }
p, li { margin: .25em 0; overflow-wrap: anywhere; }
h2 { border-bottom: 1px solid #000; break-after: avoid; }
tr { break-inside: avoid; }
table.page > tbody > tr { break-inside: auto; }
@media print { body { margin: 0; } }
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
)


@dataclass(frozen=True)
class Report:
    data: bytes
    sha256: str
    passed: bool
    recorded: bool
    imported: bool
    built_at: datetime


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


def _cell(value):
    # Only hashes and other very long words may be broken, so labels stay readable.
    long = any(len(word) > 20 for word in safe(value).split())
    return ('<td class="long">' if long else "<td>") + _text(value) + "</td>"


def _table(columns, rows):
    head = "".join(f"<th>{_text(c)}</th>" for c in columns)
    body = "".join("<tr>" + "".join(map(_cell, row)) + "</tr>"
                   for row in rows)
    return (f'<table class="data"><thead><tr>{head}</tr></thead>'
            f"<tbody>{body}</tbody></table>")


def _advice(suggestions):
    if not suggestions:
        return ""
    return _p(HEADING) + _bullets(f"{s.what} Why: {s.why}" for s in suggestions)


def _checks(review, problems, log_damaged):
    if problems:
        verdict = '<p class="verdict failed">CHECKS FAILED</p>' + _p(
            "Findings, suggestions, speed results, clock offsets, the timeline and any scene"
            " record are left out, because they could rest on changed evidence.") + _bullets(problems)
    elif not review.imported:
        verdict = f'<p class="verdict">{NO_EVIDENCE}</p>' + _p(
            "The custody log and the scene record were checked again for this report, and passed."
            " There is no evidence yet, so there is nothing to compare.")
    else:
        verdict = '<p class="verdict">ALL CHECKS PASSED</p>' + _p(
            "The custody log, every recorded file, the stored events, every recorded speed"
            " result and any scene record were checked again for this report.")
    latest = review.custody[-1].entry_hash if review.custody else "none"
    if log_damaged:
        recorded = ("NOT RECORDED: the custody log is damaged and accepts no entries, so this"
                    " report's hash is not in it. The latest hash above is as found.")
    else:
        recorded = (f"This report's SHA-256 is recorded in the custody log as a {ACTION} entry,"
                    " made after the report was built. The latest hash above is from before the"
                    f" {ACTION} entry, which is therefore not listed here.")
    return (verdict + _p(f"Custody log entries: {len(review.custody)}")
            + _p(f"Latest custody hash: {latest}") + _p(recorded) + _p(HASH_COVERS)
            + _p("The custody log is append-only and hash-chained: tamper-evident, not"
                 " tamper-proof."))


def _offsets(review):
    if not review.offsets:
        return _p("This case has no clock sources.")
    zone, parts = review.zone, [_p("Offset = source clock minus reference clock.")]
    for o in review.offsets:
        limits = "" if o.low is None else f", {o.low:+d} s to {o.high:+d} s"
        parts.append(_p(f"{o.source}: {o.status}{limits}. {o.message}"))
        if o.shared:
            parts.append(_table(
                ("ref", "source line", "source time", "reference line", "reference time",
                 "difference"),
                [(s.ref, s.source_line, f"{local(s.source_time, zone)} {zone}",
                  s.reference_line, f"{local(s.reference_time, zone)} {zone}",
                  f"{s.difference:+d} s") for s in o.shared]))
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
    return _p("'within' is one moment in the range; 'throughout' is the whole of it.") + _table(
        ("time range", "kind", "subject", "place", "source", "module", "description"),
        [("time unknown" if e.start_time is None
          else span(e.start_time, e.end_time, review.zone),
          e.time_kind or "", e.subject, e.location or "unknown place",
          f"{e.source_file} line {e.source_line}", e.module, e.description) for e in ordered])


def _scene(review):
    state = review.scene
    if state is None:
        return _p("No scene was recorded for this case.")
    parts = [_p(scene.count_unmarked(state)), _p(scene.ENTRY_TIMES),
             _p("Reasons are the officer's own words, not checked."), _p(INCOMPLETE)]
    if not state.rows:
        parts.append(_p(f"{NONE_VERIFIED}. {NOT_NOTHING}"))
    for title, (columns, rows) in (
            ("What was chosen, and when the list was made", scene.list_table(state)),
            ("Items", scene.item_table(state)),
            ("Every mark, corrections included", scene.mark_table(state)),
            ("Photos. They are staged, are not shown here, and were never opened",
             scene.photo_table(state))):
        parts.append(_p(f"{title}:") + (_table(columns, rows) if rows else _p("none")))
    return "".join(parts)


def _custody(review, failed):
    columns = ("#", "time", "actor", "action", "file", "file hash", "entry hash")
    rows = [(e.sequence, f"{local(e.timestamp)} {UTC}", e.actor, e.action, e.file_path or "",
             e.file_hash or "", e.entry_hash) for e in review.custody]
    if failed:
        columns, rows = ("status",) + columns, [("NOT VERIFIED",) + row for row in rows]
    return _table(columns, rows)


def render(review, speeds, problems, log_damaged, commit, built_at):
    """The whole page as text. problems: every failed check, including speed results."""
    sections = [("Checks", _checks(review, problems, log_damaged)),
                ("Files", _table(("file", "SHA-256 recorded on load", "check"), review.files))]
    if not problems and review.imported:
        sections += [("Clock offsets", _offsets(review)), ("Findings", _findings(review)),
                     ("Speed results", _speed(review, speeds)), ("Timeline", _timeline(review))]
    if not problems:
        sections += [("Scene record", _scene(review))]
    sections += [("Custody log", _custody(review, bool(problems))), ("Limits", _bullets(LIMITS))]
    body = "".join(f"<h2>{title}</h2>{content}" for title, content in sections)
    name = "" if problems or not review.imported else _p(f"Case name: {review.case.name}")
    failed = ('<p class="verdict failed">CHECKS FAILED: this report has no findings</p>'
              if problems else "")
    if not problems and not review.imported:
        failed = f'<p class="verdict">{NO_EVIDENCE}</p>'
    # A table head is repeated by browsers at the top of every printed page.
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';'
        " style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        f"<title>CaseLens report {_text(review.case_id)}</title><style>{STYLE}</style></head>"
        '<body><table class="page"><thead><tr><th><div class="banner">'
        f"<strong>{_text(review.data_label)}</strong>{failed}"
        + _p(f"CaseLens report, case {review.case_id}. Built {local(built_at)} {UTC}.")
        + _p(f"Software commit: {commit}")
        + _p("Research prototype. It does not decide who is responsible for anything, and"
             " claims no legal or standards compliance.")
        + f"</div></th></tr></thead><tbody><tr><td>{name}{body}</td></tr></tbody></table>"
        "</body></html>\n")


def build_report(conn, log, case_dir, actor):
    """Check everything, build the page, then record its hash.

    If the hash cannot be recorded there is no report. The one exception is a
    damaged log, which accepts no entries: that report says it is not recorded.
    """
    review = load_review(conn, log, case_dir)
    log_damaged = bool(log.inspect()[1])
    if (not log_damaged and review.scene is None
            and not any(e.action == INGEST for e in review.custody)):
        raise ValueError(f"nothing has been imported for case {log.case_id}")
    problems, speeds = list(review.problems), []
    if not problems:
        speeds, problems = _speed_results(review, log, case_dir)
    built_at = datetime.now(timezone.utc)
    data = render(review, speeds, problems, log_damaged, software_version(),
                  built_at).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    if not log_damaged:
        latest = review.custody[-1].entry_hash
        if log.entries()[-1].entry_hash != latest:
            raise ValueError("the custody log changed while the report was built;"
                             " build the report again")
        log.append(actor, ACTION, None, digest)
    return Report(data, digest, not problems, not log_damaged, review.imported, built_at)


def file_name(case_id, report):
    return f"caselens-report-{case_id}-{report.built_at:%Y%m%dT%H%M%S%fZ}.html"


def main(argv=None, settings=None, anchor_dir=ANCHOR_DIR, report_dir=REPORT_DIR):
    parser = argparse.ArgumentParser(description="Build an HTML report of an imported case.")
    parser.add_argument("case_dir")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--actor", default="analyst")
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    conn, log_conn = connect(settings), connect(settings)
    try:
        log = CustodyLog(log_conn, args.case_id, anchor_dir)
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
        print("ALL CHECKS PASSED" if report.imported else
              f"{NO_EVIDENCE}. The report holds only the scene record.")
    print(f"saved to {path}\nSHA-256 {report.sha256}"
          + ("" if report.recorded else "\nNOT RECORDED: the custody log is damaged"))
    print(HASH_COVERS)
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
