"""Append-only, hash-chained custody log. Tamper-EVIDENT, not tamper-proof.

Each entry's SHA-256 covers its fields and the previous entry's hash. The latest
hash is also saved in a file outside the database, so that removing or adding
entries at the end of a chain shows up too. Someone who can change both the
database and that file can still rewrite history without being noticed.

An entry is saved in two places, so the program can stop between them. Before either
save, the hash of exactly that entry goes into a "pending" file next to the saved
hash. After a stop, only that entry can be accepted, and the log records that it was.
"""

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import mysql.connector

GENESIS = "0" * 64  # previous hash of the first entry
SAVE_WAIT = 5  # seconds to wait for a file, or a case, that is in use elsewhere
SOFTWARE = "CaseLens"  # who records what was found after a stop
RECOVERED, NOT_SAVED = "RECOVERED", "ENTRY_NOT_SAVED"
NOTE_ACTION = re.compile(rf"{RECOVERED} entry [0-9]+|{NOT_SAVED} planned as [0-9]+")
# What a pending file is about: a new entry; one found in the log after a stop, which
# still has to be noted there; or that note itself.
NEW, FOUND, NOTE = "new", "found", "note"
KNOWLEDGE_LOG = "knowledge-base"  # the log of approved sources; no case may use this id
CASE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

COLUMNS = ("case_id", "sequence", "timestamp", "actor", "action", "file_path",
           "file_hash", "previous_entry_hash", "entry_hash")


class TamperError(Exception):
    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


class ImportInProgress(ValueError):
    """Another window is changing this case."""


@contextmanager
def only_one_change(conn, case_id, wait=0):
    """Hold a MySQL named lock, so imports and other entries of one case cannot overlap.

    One connection can take it more than once. wait: seconds to wait for another one.
    """
    key = f"{conn.database}/{case_id}".encode("utf-8")
    name = "caselens-" + hashlib.sha256(key).hexdigest()[:40]  # names max out at 64
    with conn.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s, %s)", (name, wait))
        if cursor.fetchone()[0] != 1:
            raise ImportInProgress(f"case {case_id} is being changed in another window")
    try:
        yield
    finally:
        if conn.is_connected():  # a lost connection has already let go
            with conn.cursor() as cursor:
                cursor.execute("SELECT RELEASE_LOCK(%s)", (name,))
                cursor.fetchone()


@dataclass(frozen=True)
class Entry:
    case_id: str
    sequence: int
    timestamp: datetime
    actor: str
    action: str
    file_path: str | None
    file_hash: str | None
    previous_entry_hash: str
    entry_hash: str


def canonical(case_id, sequence, timestamp, actor, action, file_path, file_hash,
              previous_entry_hash):
    """The exact bytes that get hashed: a JSON list in this order, time in UTC."""
    if timestamp.tzinfo is None:
        raise ValueError("timestamp needs a time zone")
    when = timestamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fields = [case_id, sequence, when, actor, action, file_path, file_hash,
              previous_entry_hash]
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def entry_hash(*args, **kwargs):
    return hashlib.sha256(canonical(*args, **kwargs)).hexdigest()


def check_chain(entries):
    """Problems inside the chain itself, given entries in sequence order."""
    problems = []
    previous = GENESIS
    for expected, entry in enumerate(entries, start=1):
        if entry.sequence != expected:
            problems.append(f"entry {expected} is missing")
            return problems
        fields = asdict(entry)
        stored = fields.pop("entry_hash")
        if entry_hash(**fields) != stored:
            problems.append(f"entry {expected} does not match its hash")
        if entry.previous_entry_hash != previous:
            problems.append(f"entry {expected} does not link to the entry before it")
        previous = stored
    return problems


def _utc_now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Pending:
    stage: str
    sequence: int
    entry_hash: str
    previous_entry_hash: str
    note: dict | None = None  # for NOTE: its action and file_hash, to write it again if lost


def _write_file(path, record):
    """Replace a small file as a whole, and only once it is really on the disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(json.dumps(record))
        file.flush()
        os.fsync(file.fileno())
    # Windows refuses the swap while another program has the file open.
    give_up = time.monotonic() + SAVE_WAIT
    while True:
        try:
            os.replace(temporary, path)  # never leaves a half-written file
            return
        except PermissionError:
            if time.monotonic() > give_up:
                raise
            time.sleep(0.05)


class CustodyLog:
    def __init__(self, conn, case_id, anchor_dir, clock=_utc_now):
        if not CASE_ID.fullmatch(case_id):
            raise ValueError("case_id may use letters, digits, '-' and '_' (1 to 64)")
        self.conn = conn
        self.case_id = case_id
        self.anchor_path = Path(anchor_dir) / f"{case_id}.anchor.json"
        self.pending_path = Path(anchor_dir) / f"{case_id}.pending.json"
        self.clock = clock

    def inspect(self):
        """Return (entries, problems), so a damaged log can still be shown.

        In the middle of a save the two places differ. So a problem counts only if it is
        still there when nobody else is changing the case.
        """
        entries, problems = self._look()
        if problems:
            with self._alone():
                entries, problems = self._look()
        return entries, problems

    def entries(self):
        """Every read checks the whole log."""
        entries, problems = self.inspect()
        if problems:
            raise TamperError(problems)
        return entries

    def append(self, actor, action, file_path=None, file_hash=None):
        with self._alone():
            self._settle()
            # entries() refuses a damaged log, so a new saved hash never hides damage.
            return self._add(self.entries(), NEW, actor, action, file_path, file_hash)

    def recover(self):
        """Settle a save that was cut off by a stop. Return the entry that notes it, if any.

        A log that is damaged in any other way is left as it is, and still fails its check.
        """
        if not self.pending_path.exists():
            return None
        with self._alone():
            return self._settle()

    def _alone(self):
        return only_one_change(self.conn, self.case_id, SAVE_WAIT)

    def _read(self):
        columns = ", ".join(f"`{name}`" for name in COLUMNS)
        with self.conn.cursor() as cursor:
            cursor.execute(f"SELECT {columns} FROM custody_log WHERE case_id = %s"
                           " ORDER BY `sequence`", (self.case_id,))
            rows = cursor.fetchall()
        entries = []
        for row in rows:
            fields = dict(zip(COLUMNS, row))
            fields["timestamp"] = fields["timestamp"].replace(tzinfo=timezone.utc)
            entries.append(Entry(**fields))
        return entries

    def _look(self):
        entries = self._read()
        problems = check_chain(entries) + self._check_anchor(entries)
        try:
            pending = self._read_pending()
        except ValueError as error:
            return entries, problems + [str(error)]
        if pending is not None:
            standing = self._standing(entries, pending)
            if standing in ("behind", "lost", "noted"):
                problems = [f"saving entry {pending.sequence} did not finish, because CaseLens"
                            " stopped; open the case again to settle it"]
            elif standing is None and not problems:
                problems = ["the pending file does not fit this log"]
        return entries, problems

    def _add(self, existing, stage, actor, action, file_path=None, file_hash=None):
        """Save an entry in both places. existing: the log, already checked."""
        fields = dict(
            case_id=self.case_id,
            sequence=len(existing) + 1,
            timestamp=self.clock(),
            actor=actor,
            action=action,
            file_path=file_path,
            file_hash=file_hash,
            previous_entry_hash=existing[-1].entry_hash if existing else GENESIS,
        )
        entry = Entry(**fields, entry_hash=entry_hash(**fields))
        note = dict(action=action, file_hash=file_hash) if stage == NOTE else None
        _write_file(self.pending_path, asdict(Pending(
            stage, entry.sequence, entry.entry_hash, entry.previous_entry_hash, note)))
        try:
            self._insert(entry)
        except mysql.connector.Error:
            self._forget_refused(entry, stage)
            raise
        self._save_anchor(entry)
        self._clear_pending()
        return entry

    def _insert(self, entry):
        values = asdict(entry)
        values["timestamp"] = entry.timestamp.astimezone(timezone.utc).replace(tzinfo=None)
        columns = ", ".join(f"`{name}`" for name in COLUMNS)
        marks = ", ".join(["%s"] * len(COLUMNS))
        with self.conn.cursor() as cursor:
            cursor.execute(f"INSERT INTO custody_log ({columns}) VALUES ({marks})",
                           [values[name] for name in COLUMNS])

    def _forget_refused(self, entry, stage):
        """The caller is told about a refused entry. If the connection was lost, nobody
        knows whether it was saved, so the pending file stays."""
        try:
            saved = len(self._read()) >= entry.sequence
        except mysql.connector.Error:
            return
        if not saved and stage == NEW:
            self._clear_pending()

    def _clear_pending(self):
        try:
            self.pending_path.unlink(missing_ok=True)
        except PermissionError:
            pass  # in use elsewhere. The entry is saved, so a file left behind does no harm.

    def _read_pending(self):
        try:
            record = json.loads(self.pending_path.read_text(encoding="utf-8"))
            pending = Pending(**record)
            hashes = [pending.entry_hash, pending.previous_entry_hash]
            if (pending.stage not in (NEW, FOUND, NOTE) or type(pending.sequence) is not int
                    or not all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes)):
                raise ValueError
            if pending.stage == NOTE and not (
                    NOTE_ACTION.fullmatch(pending.note["action"])
                    and re.fullmatch(r"[0-9a-f]{64}", pending.note["file_hash"])):
                raise ValueError
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError("the pending file of this log cannot be read or was changed") from None
        return pending

    def _standing(self, entries, pending):
        """How far the pending entry got: "lost", "behind" (only in the database), "noted"
        (in both, but its recovery is not noted yet) or "done". None: it does not fit."""
        saved = self._saved_hash()
        if saved is None or check_chain(entries):
            return None
        sequence, digest = saved
        hashes = [GENESIS] + [e.entry_hash for e in entries]
        last, number = len(entries), pending.sequence
        if sequence > last or hashes[sequence] != digest:
            return None
        if 1 <= number <= last and hashes[number] == pending.entry_hash:
            if sequence == last:
                return "noted" if pending.stage == FOUND and number == last else "done"
            return "behind" if number == last == sequence + 1 else None
        if (number == last + 1 == sequence + 1 and pending.stage != FOUND
                and pending.previous_entry_hash == digest):
            return "lost"
        return None

    def _settle(self):
        """Finish or note an interrupted save. Every step can itself be cut off."""
        try:
            pending = self._read_pending()
        except ValueError:
            return None  # the check reports it
        if pending is None:
            return None
        entries = self._read()
        standing = self._standing(entries, pending)
        number, digest = pending.sequence, pending.entry_hash
        if standing == "done":
            self._clear_pending()
        elif standing == "lost":
            if pending.stage == NOTE:
                action, digest = pending.note["action"], pending.note["file_hash"]
            else:
                action = f"{NOT_SAVED} planned as {number}"
            return self._add(entries, NOTE, SOFTWARE, action, None, digest)
        elif standing in ("behind", "noted"):
            if pending.stage == NEW:
                # Written down first, so that a stop after the next step is not silent.
                _write_file(self.pending_path, {**asdict(pending), "stage": FOUND})
            if standing == "behind":
                self._save_anchor(entries[-1])
            if pending.stage != NOTE:
                return self._add(entries, NOTE, SOFTWARE, f"{RECOVERED} entry {number}", None,
                                 digest)
            self._clear_pending()
            return entries[-1]
        return None

    def _save_anchor(self, entry):
        _write_file(self.anchor_path,
                    {"sequence": entry.sequence, "entry_hash": entry.entry_hash})

    def _saved_hash(self):
        """(sequence, hash) of the latest saved entry, or None if the file cannot be read."""
        if not self.anchor_path.exists():
            return 0, GENESIS
        try:
            saved = json.loads(self.anchor_path.read_text(encoding="utf-8"))
            return int(saved["sequence"]), saved["entry_hash"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _check_anchor(self, entries):
        if not self.anchor_path.exists():
            return ["there is no saved latest hash for this log"] if entries else []
        saved = self._saved_hash()
        if saved is None:
            return ["the saved latest hash file cannot be read"]
        sequence, digest = saved
        match = next((e for e in entries if e.sequence == sequence), None)
        if match is None:
            return [f"entries up to {sequence} were saved, but newer ones have been removed"]
        if match.entry_hash != digest:
            return [f"entry {sequence} does not match the saved latest hash"]
        if entries[-1].sequence > sequence:
            return [f"entries were added after the saved latest hash (entry {sequence})"]
        return []


def interruption(entry):
    """What a note about an interrupted save means, or None for any other entry."""
    if not NOTE_ACTION.fullmatch(entry.action):
        return None
    number = entry.action.rsplit(" ", 1)[1]
    if entry.action.startswith(RECOVERED):
        return (f"CaseLens stopped while it was saving entry {number}. That entry is in the log and"
                " is exactly the one being saved, so the save was finished.")
    return (f"CaseLens stopped while it was saving an entry, planned as entry {number}, and that"
            " entry is not in the log. Nothing was filled in. If something is missing, enter it"
            " again. An entry removed at that moment would look the same, so please explain why"
            " CaseLens stopped.")
