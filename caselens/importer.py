"""Import a case: check every file, then store all events or none.

    python -m caselens.importer data/sample_case --case-id demo-1
"""

import argparse
import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from caselens.clock import DIFFERENCE_ERROR, READING_ERROR, estimate_offsets, to_events
from caselens.config import load_settings
from caselens.custody import KNOWLEDGE_LOG, CustodyLog, TamperError
from caselens.db import connect
from caselens.evidence import (read_evidence, read_unloaded, recorded_hash,
                               register_file)
from caselens.parse import SIMULATED, CaseError, parse_case, safe

ANCHOR_DIR = Path(__file__).resolve().parent.parent / "data" / "anchors"
COMPLETE = "IMPORT_COMPLETE"
SCENE_PREFIX = "SCENE_"  # the actions of a scene record
EXHIBIT_PREFIX = "EXHIBIT_"  # the actions of exhibits and their events
EVENT_COLUMNS = ("source_file", "source_line", "module", "description", "subject",
                 "location", "start_time", "end_time", "time_kind")


class AlreadyImported(Exception):
    pass


def _log_failure(log, actor, action, name=None, data=None):
    """Note a failed import. A damaged log refuses entries; keep the first error."""
    try:
        log.append(actor, action, None if name is None else name[:512],
                   None if data is None else hashlib.sha256(data).hexdigest())
    except TamperError:
        pass


class ImportInProgress(Exception):
    pass


@contextmanager
def only_one_change(conn, case_id):
    """Hold a MySQL named lock, so imports and other entries of one case cannot overlap."""
    key = f"{conn.database}/{case_id}".encode("utf-8")
    name = "caselens-" + hashlib.sha256(key).hexdigest()[:40]  # names max out at 64
    with conn.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s, 0)", (name,))
        if cursor.fetchone()[0] != 1:
            raise ImportInProgress(f"case {case_id} is being changed in another window")
    try:
        yield
    finally:
        with conn.cursor() as cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s)", (name,))
            cursor.fetchone()


@dataclass(frozen=True)
class ImportResult:
    case_id: str
    name: str
    events: int
    unknown_times: int
    offsets: list
    data_label: str


def import_case(conn, log, case_dir, actor):
    """conn takes the events. log needs a connection of its own.

    The events are inserted but not committed, then the files are recorded, then
    the events are committed. So a failure leaves no events behind, and a file
    is never recorded as loaded for events the database refused.
    """
    if log.case_id.lower() == KNOWLEDGE_LOG:  # the database ignores capitals
        raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
    if log.conn is conn:
        raise ValueError("the custody log needs its own database connection")
    with only_one_change(conn, log.case_id):
        return _import(conn, log, case_dir, actor)


def _import(conn, log, case_dir, actor):
    case_id = log.case_id
    with conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM `event` WHERE case_id = %s", (case_id,))
        if cursor.fetchone()[0]:
            raise AlreadyImported(f"case {case_id} already has events; use a new case id")
    # This also refuses to work on a damaged custody log.
    if any(entry.action == COMPLETE for entry in log.entries()):  # it may have no events
        raise AlreadyImported(f"case {case_id} was already imported; use a new case id")

    contents = {}
    reading = None

    def read(name):
        nonlocal reading
        reading = name
        if recorded_hash(log, case_dir, name):  # recorded before: must still match
            contents[name] = read_evidence(log, case_dir, name)
        else:
            contents[name] = read_unloaded(case_dir, name)
        return contents[name]

    try:
        case = parse_case(read)
    except TamperError:
        try:
            seen = read_unloaded(case_dir, reading)
        except (OSError, ValueError):  # missing, or now behind a link
            seen = None
        _log_failure(log, actor, "TAMPER_DETECTED", reading, seen)
        raise
    except CaseError as error:
        for name in dict.fromkeys(p.file for p in error.problems):
            _log_failure(log, actor, "IMPORT_FAILED", name, contents.get(name))
        raise

    if case.data_label != SIMULATED and any(
            e.action.startswith((SCENE_PREFIX, EXHIBIT_PREFIX)) for e in log.entries()):
        raise ValueError(f"case {case_id} holds a simulated scene or exhibits, so only a simulated case can"
                         " be imported into it; use a new case id")

    offsets = estimate_offsets(case)
    events = to_events(case, offsets)
    conn.start_transaction()
    try:
        _insert(conn, case_id, events)
        for name in case.files:
            recorded = recorded_hash(log, case_dir, name)
            if recorded is None:
                register_file(log, case_dir, name, actor, data=contents[name])
            elif recorded != hashlib.sha256(contents[name]).hexdigest():
                # The events came from these bytes, so they must be what was recorded.
                raise TamperError([f"{name} was recorded with different contents"])
        conn.commit()
    except Exception as error:
        conn.rollback()
        tampered = isinstance(error, TamperError)
        _log_failure(log, actor, "TAMPER_DETECTED" if tampered else "IMPORT_FAILED")
        raise
    log.append(actor, COMPLETE)
    unknown = sum(1 for e in events if e.start_time is None)
    return ImportResult(case_id, case.name, len(events), unknown, offsets,
                        case.data_label)


def _insert(conn, case_id, events):
    if not events:  # an own experiment holds only a speed clip
        return

    def naive_utc(when):
        return None if when is None else when.replace(tzinfo=None)

    columns = ", ".join(("case_id",) + EVENT_COLUMNS)
    marks = ", ".join(["%s"] * (len(EVENT_COLUMNS) + 1))
    rows = [(case_id, e.source_file, e.source_line, e.module, e.description, e.subject,
             e.location, naive_utc(e.start_time), naive_utc(e.end_time), e.time_kind)
            for e in events]
    with conn.cursor() as cursor:
        cursor.executemany(f"INSERT INTO `event` ({columns}) VALUES ({marks})", rows)


def format_report(result):
    """Plain text showing how each source's offset range was worked out."""
    lines = [result.data_label, f"{result.name} -> case {result.case_id}"]
    if result.data_label != SIMULATED:
        lines.append("speed clip recorded; it has no events. Check it on the screen.")
        return "\n".join(safe(line) for line in lines)
    lines += [
        f"{result.events} events stored, {result.unknown_times} with unknown time",
        "",
        "Clock offset = source clock minus reference clock.",
        f"Range = smallest difference - {DIFFERENCE_ERROR} s to largest difference"
        f" + {DIFFERENCE_ERROR} s; each corrected reading then gets +/-{READING_ERROR} s.",
    ]
    for offset in result.offsets:
        lines += ["", f"{offset.source}: {offset.status}"]
        if offset.low is not None and offset.status != "reference":
            lines.append(f"  offset {offset.low:+d} s to {offset.high:+d} s")
        lines.append(f"  {offset.message}")
        for s in offset.shared:
            lines.append(
                f"    {s.ref}  line {s.source_line} at {s.source_time:%H:%M:%S}, reference line"
                f" {s.reference_line} at {s.reference_time:%H:%M:%S} UTC:"
                f" difference {s.difference:+d} s")
    return "\n".join(safe(line) for line in lines)


def main(argv=None, settings=None, anchor_dir=ANCHOR_DIR):
    parser = argparse.ArgumentParser(description="Import a case folder.")
    parser.add_argument("case_dir")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--actor", default="analyst")
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    conn, log_conn = connect(settings), connect(settings)
    try:
        log = CustodyLog(log_conn, args.case_id, anchor_dir)
        print(format_report(import_case(conn, log, args.case_dir, args.actor)))
        return 0
    except CaseError as error:
        print("Nothing was imported. Problems found:")
        for problem in error.problems:
            print(f"  {problem}")
    except (AlreadyImported, ImportInProgress, TamperError, ValueError) as error:
        print(f"Nothing was imported: {safe(error)}")
    finally:
        conn.close()
        log_conn.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
