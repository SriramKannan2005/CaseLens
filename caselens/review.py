"""A checked view of an imported case, for the command line and the screen.

    python -m caselens.review data/sample_case --case-id demo-1

The custody log and every recorded file are checked on each read. If anything
fails, no findings are shown, because they could rest on changed evidence.
"""

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import timezone

from caselens.clock import Event, estimate_offsets, to_events
from caselens.config import load_settings
from caselens import exhibits, filechecks, lab, scene, vehicles
from caselens.contradictions import NONE, compare, format_finding
from caselens.custody import CustodyLog, ImportInProgress, TamperError, interruption
from caselens.db import connect
from caselens.evidence import INGEST, read_evidence
from caselens.importer import (ANCHOR_DIR, COMPLETE, EVENT_COLUMNS, EXHIBIT_PREFIX,
                               FILE_PREFIX, LAB_PREFIX, SCENE_PREFIX, VEHICLE_PREFIX)
from caselens.localtime import UTC
from caselens.parse import (CASE_FILE, OWN_EXPERIMENT, SIMULATED, CaseError, parse_case,
                            safe)

NO_EVIDENCE = "no evidence imported"
NOT_VERIFIED = "DATA TYPE NOT VERIFIED"
ENTERED_HERE = (SCENE_PREFIX, EXHIBIT_PREFIX, LAB_PREFIX, FILE_PREFIX, VEHICLE_PREFIX)  # records typed into CaseLens itself
LEGACY = ("these events were imported before time kinds were recorded and cannot be"
          " checked against the files; import the case again under a new case id")


@dataclass
class Review:
    case_id: str
    custody: list = field(default_factory=list)
    files: list = field(default_factory=list)  # (path, recorded hash, status)
    events: list = field(default_factory=list)  # as stored in the database
    offsets: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # anything here withholds findings
    case: object = None
    data_label: str = NOT_VERIFIED
    imported: bool = False
    scene: object = None  # the scene record, if one was started
    exhibits: object = None  # the exhibits, if any were added
    lab: object = None  # the lab workflow, if anything was entered
    added: object = None  # the files added for analysis, if any
    vehicles: object = None  # the speed limits set for vehicles, if any

    @property
    def empty(self):
        """Nothing was ever recorded as evidence here, so there is nothing to fail a check."""
        return not self.imported and not any(
            e.action == INGEST or e.action.startswith(ENTERED_HERE) for e in self.custody)

    @property
    def entered_here(self):
        """The records that were typed into CaseLens itself."""
        return [r for r in (self.scene, self.exhibits, self.lab, self.added, self.vehicles)
                if r is not None]

    @property
    def zone(self):
        """The case's zone, but UTC when the case file has not passed the checks."""
        return UTC if self.problems or self.case is None else self.case.display_timezone


def stored_events(conn, case_id):
    columns = ", ".join(EVENT_COLUMNS)
    with conn.cursor() as cursor:
        cursor.execute(f"SELECT {columns} FROM `event` WHERE case_id = %s", (case_id,))
        rows = cursor.fetchall()
    events = []
    for row in rows:
        values = dict(zip(EVENT_COLUMNS, row))
        for name in ("start_time", "end_time"):
            if values[name] is not None:
                values[name] = values[name].replace(tzinfo=timezone.utc)
        events.append(Event(**values))
    return events


def _declared_label(log, case_dir):
    """The kind of data, from a case file that still matches its recorded hash.

    Read apart from the other checks, so a changed video cannot lose the label.
    """
    try:
        case = json.loads(read_evidence(log, case_dir, CASE_FILE).decode("utf-8-sig"))
        return SIMULATED if case.get("data_origin") is None else OWN_EXPERIMENT
    except (TamperError, ValueError, OSError, AttributeError):
        return NOT_VERIFIED


def load_review(conn, log, case_dir):
    review = Review(log.case_id)
    review.custody, review.problems = log.inspect()
    log_damaged = bool(review.problems)

    for entry in (e for e in review.custody if e.action == INGEST):
        status = "not checked: the custody log is damaged"
        if not log_damaged:
            try:
                read_evidence(log, case_dir, entry.file_path)
                status = "matches"
            except (TamperError, ValueError, OSError) as error:
                status = str(error)
                review.problems.append(status)
        review.files.append((entry.file_path, entry.file_hash, status))

    if not log_damaged:
        review.data_label = _declared_label(log, case_dir)
        review.scene = scene.read_scene(review.custody, scene.SCENES / log.case_id)
        review.exhibits = exhibits.read_exhibits(review.custody,
                                                 exhibits.EXHIBITS / log.case_id)
        review.lab = lab.read_lab(review.custody, lab.LABS / log.case_id)
        review.added = filechecks.read_state(review.custody, filechecks.FILES / log.case_id)
        review.vehicles = vehicles.read_state(review.custody, vehicles.VEHICLES / log.case_id)
        for record in review.entered_here:
            review.problems += record.problems
        if review.entered_here and not any(
                e.action == INGEST and e.file_path == CASE_FILE for e in review.custody):
            # Only an own clip is not simulated, and it is the only thing in its case.
            review.data_label = (review.added.origin if review.added else None) or SIMULATED
    review.events = stored_events(conn, log.case_id)
    finished = any(e.action == COMPLETE for e in review.custody)
    review.imported = finished or bool(review.events)
    clip_only = review.data_label == OWN_EXPERIMENT and finished
    # What was entered here may come before the evidence. That is not a failed check.
    waiting = bool(review.entered_here) and not review.imported
    if not review.events and not clip_only and not waiting:
        review.problems.append(f"nothing has been imported for case {log.case_id}")
    if review.problems or not review.imported:
        return review

    def read(name):
        return read_evidence(log, case_dir, name)

    # No row content can switch this check off: the app user can add rows.
    if review.events and all(e.time_kind is None for e in review.events):
        review.problems.append(LEGACY)
        return review
    try:
        review.case = parse_case(read)
    except CaseError as error:
        review.problems += [str(p) for p in error.problems]
        return review
    except TamperError as error:
        review.problems += error.problems
        return review
    review.offsets = estimate_offsets(review.case)
    if Counter(to_events(review.case, review.offsets)) != Counter(review.events):
        review.problems.append("the stored events do not match the evidence files")
        return review

    review.findings = compare(review.events, review.case.travel)
    return review


def format_review(review, show_all=False):
    lines = [review.data_label, f"case {review.case_id}"]
    if review.problems:
        lines.append("CHECKS FAILED. No findings are shown.")
        return "\n".join(lines + [f"  {safe(p)}" for p in review.problems])
    if not review.imported:
        return "\n".join(lines + [f"{NO_EVIDENCE}; the case holds only what was entered here."])
    if review.data_label == OWN_EXPERIMENT:
        return "\n".join(lines + ["speed clip only, no events. Check it on the screen."])
    shown = [f for f in review.findings if show_all or f.label != NONE]
    counts = Counter(f.label for f in review.findings)
    lines.append("pairs compared: " + ", ".join(
        f"{counts[label]} {label}" for label in ("HARD", "SOFT", "GAP", "NONE")))
    for finding in shown:
        lines += ["", format_finding(finding, review.zone)]
    return "\n".join(lines)


def main(argv=None, settings=None, anchor_dir=ANCHOR_DIR):
    parser = argparse.ArgumentParser(description="Show the findings for an imported case.")
    parser.add_argument("case_dir")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--all", action="store_true", help="include consistent pairs")
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    conn, log_conn = connect(settings), connect(settings)
    try:
        log = CustodyLog(log_conn, args.case_id, anchor_dir)
        settled = log.recover()
        if settled:
            print(interruption(settled))
        result = load_review(conn, log, args.case_dir)
        print(format_review(result, args.all))
        return 1 if result.problems else 0
    except ImportInProgress as error:
        print(f"{error}; try again in a moment")
        return 1
    finally:
        conn.close()
        log_conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
