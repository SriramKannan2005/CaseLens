"""Append-only, hash-chained custody log. Tamper-EVIDENT, not tamper-proof.

Each entry's SHA-256 covers its fields and the previous entry's hash. The latest
hash is also saved in a file outside the database, so that removing or adding
entries at the end of a chain shows up too. Someone who can change both the
database and that file can still rewrite history without being noticed.
"""

import hashlib
import json
import os
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64  # previous hash of the first entry
SAVE_WAIT = 5  # seconds to keep trying while another program has the saved hash file open
KNOWLEDGE_LOG = "knowledge-base"  # the log of approved sources; no case may use this id
CASE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

COLUMNS = ("case_id", "sequence", "timestamp", "actor", "action", "file_path",
           "file_hash", "previous_entry_hash", "entry_hash")


class TamperError(Exception):
    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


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


class CustodyLog:
    def __init__(self, conn, case_id, anchor_dir, clock=_utc_now):
        if not CASE_ID.fullmatch(case_id):
            raise ValueError("case_id may use letters, digits, '-' and '_' (1 to 64)")
        self.conn = conn
        self.case_id = case_id
        self.anchor_path = Path(anchor_dir) / f"{case_id}.anchor.json"
        self.clock = clock

    def inspect(self):
        """Return (entries, problems), so a damaged log can still be shown."""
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
        return entries, check_chain(entries) + self._check_anchor(entries)

    def entries(self):
        """Every read checks the whole log."""
        entries, problems = self.inspect()
        if problems:
            raise TamperError(problems)
        return entries

    def append(self, actor, action, file_path=None, file_hash=None):
        # entries() refuses a damaged log, so a new saved hash never hides damage.
        existing = self.entries()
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
        values = asdict(entry)
        values["timestamp"] = entry.timestamp.astimezone(timezone.utc).replace(tzinfo=None)
        columns = ", ".join(f"`{name}`" for name in COLUMNS)
        marks = ", ".join(["%s"] * len(COLUMNS))
        with self.conn.cursor() as cursor:
            cursor.execute(f"INSERT INTO custody_log ({columns}) VALUES ({marks})",
                           [values[name] for name in COLUMNS])
        self._save_anchor(entry)
        return entry

    def _save_anchor(self, entry):
        self.anchor_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.anchor_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(
            {"sequence": entry.sequence, "entry_hash": entry.entry_hash}), encoding="utf-8")
        # The entry is already in the log, so giving up here fails the case for good.
        # Windows refuses the swap while another program has the file open.
        give_up = time.monotonic() + SAVE_WAIT
        while True:
            try:
                os.replace(temporary, self.anchor_path)  # never leaves a half-written file
                return
            except PermissionError:
                if time.monotonic() > give_up:
                    raise
                time.sleep(0.05)

    def _check_anchor(self, entries):
        if not self.anchor_path.exists():
            return ["there is no saved latest hash for this log"] if entries else []
        try:
            saved = json.loads(self.anchor_path.read_text(encoding="utf-8"))
            sequence, digest = int(saved["sequence"]), saved["entry_hash"]
        except (OSError, ValueError, KeyError, TypeError):
            return ["the saved latest hash file cannot be read"]
        match = next((e for e in entries if e.sequence == sequence), None)
        if match is None:
            return [f"entries up to {sequence} were saved, but newer ones have been removed"]
        if match.entry_hash != digest:
            return [f"entry {sequence} does not match the saved latest hash"]
        if entries[-1].sequence > sequence:
            return [f"entries were added after the saved latest hash (entry {sequence})"]
        return []
