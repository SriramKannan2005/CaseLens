"""A scene record: which checklist items were shown, and what was marked for each.

Everything is an entry in the case's own custody log, with the details in a file
whose hash is in that entry. Nothing is ever edited: a correction is a new entry,
and the earlier mark stays. An item without a mark is NOT MARKED, never "done".

Simulated scenes only. Photos are staged. They are hashed and kept byte for byte,
and never opened, so the location or other metadata inside them is not read.
"""

import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from caselens.answers import keep
from caselens.checklist import ANY, CASE_TYPES, DEVICE_TYPES, MAX_NAME, MAX_TEXT, plain
from caselens.custody import KNOWLEDGE_LOG
from caselens.evidence import read_unloaded
from caselens.importer import SCENE_PREFIX, ImportInProgress, only_one_change
from caselens.localtime import UTC, local
from caselens.parse import OWN_EXPERIMENT

SCENES = Path(__file__).resolve().parent.parent / "data" / "scenes"
LIST, MARK = SCENE_PREFIX + "LIST", SCENE_PREFIX + "MARK"
PHOTO, WITHDRAW = SCENE_PREFIX + "PHOTO STAGED", SCENE_PREFIX + "PHOTO_WITHDRAW"
COLLECTED, NOT_FOUND, NOT_APPLICABLE = "collected", "not found", "not applicable"
STATUSES = (COLLECTED, NOT_FOUND, NOT_APPLICABLE)
NOT_MARKED = "NOT MARKED"
MAX_DEVICES = 20  # of one type
MAX_PHOTO = 20_000_000  # bytes
PHOTO_PATH = re.compile(r"photos/(scene|[0-9a-f]{16})/([a-z0-9-]+)/[^/]+")
WITHDRAW_PATH = re.compile(r"withdrawn/(\d{1,18})/[^/]+")
STAGED_RULE = ("Staged photos of a made-up scene only: no real people, number plates, documents"
               " or personal data.")
METADATA = ("Photos may contain a location, a time and phone details. CaseLens never reads or"
            " shows them, but they stay inside the kept original.")
ENTRY_TIMES = ("Times are when each entry was made here, not when anything was found. Names are"
               " typed, not checked.")


@dataclass(frozen=True)
class Listing:
    sequence: int
    case_type: str
    devices: dict  # device type: how many
    actor: str
    at: datetime


@dataclass(frozen=True)
class Mark:
    sequence: int
    status: str
    reason: str
    why_corrected: str
    actor: str
    at: datetime


@dataclass
class Row:
    """One item, for one device if the item is about a device."""
    item: dict  # as it was when last listed
    device: str  # "" when it is not about one device
    listed: bool = True  # False once a later list no longer has it
    marks: list = field(default_factory=list)

    @property
    def status(self):
        return self.marks[-1].status if self.marks else NOT_MARKED

    @property
    def seen(self):
        """The latest mark's entry, so a mark made elsewhere is noticed."""
        return self.marks[-1].sequence if self.marks else 0


@dataclass(frozen=True)
class Withdrawal:
    reason: str
    actor: str
    at: datetime


@dataclass(frozen=True)
class Photo:
    sequence: int
    sha256: str
    item: str | None  # None: of the whole scene
    device: str
    actor: str
    at: datetime
    withdrawn: Withdrawal | None = None


@dataclass
class State:
    lists: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    photos: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # any of these withholds the record

    def row(self, item, device):
        return next((r for r in self.rows if (r.item["id"], r.device) == (item, device)), None)


def select(items, case_type, devices):
    """The verified items for this case type and these devices."""
    return [i for i in items if i.verified and i.case_type in (case_type, ANY)
            and (i.device_type == ANY or devices.get(i.device_type))]


def _snapshot(item):
    return {"id": item.id, "text": item.text, "case_type": item.case_type,
            "device_type": item.device_type, "document": item.document, "title": item.title,
            "version": item.version, "page": item.page, "quote": item.quote,
            "confirmed_by": item.confirmed_by, "confirmed_at": item.confirmed_at.isoformat()}


def _devices_for(item, devices):
    if item["device_type"] == ANY:
        return [""]
    kind = item["device_type"]
    return [f"{kind} {n}" for n in range(1, devices.get(kind, 0) + 1)]


def outdated(state, items):
    """Whether the verified items are no longer the ones that were listed."""
    latest = state.lists[-1]
    now = {i.id: _snapshot(i) for i in select(items, latest.case_type, latest.devices)}
    return now != {r.item["id"]: r.item for r in state.rows if r.listed}


def usable(state, items):
    """The rows that may be marked: listed, and verified just as they were listed."""
    now = {i.id: _snapshot(i) for i in items if i.verified}
    return [r for r in state.rows if r.listed and now.get(r.item["id"]) == r.item]


def read_scene(entries, folder):
    """The scene in a checked custody log, or None if there is none."""
    entries = [e for e in entries if e.action.startswith(SCENE_PREFIX)]
    if not entries:
        return None
    state = State()
    for entry in entries:
        try:
            data = read_unloaded(folder, entry.file_path)
            if hashlib.sha256(data).hexdigest() != entry.file_hash:
                state.problems.append(f"the scene file of custody log entry {entry.sequence}"
                                      " has changed since it was recorded")
                continue
            if not state.problems:  # else the record is withheld, but every file is checked
                _apply(state, entry, data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            state.problems.append(f"the scene file of custody log entry {entry.sequence}"
                                  " is missing or cannot be read")
    return state


def _apply(state, entry, data):
    if entry.action == PHOTO:
        item, device = PHOTO_PATH.fullmatch(entry.file_path).groups()
        state.photos.append(Photo(
            entry.sequence, entry.file_hash, None if item == "scene" else item,
            "" if device == ANY else device.replace("-", " "), entry.actor, entry.timestamp))
        return
    record = json.loads(data)
    if entry.action == LIST:
        listing = Listing(entry.sequence, record["case_type"], record["devices"], entry.actor,
                          entry.timestamp)
        state.lists.append(listing)
        for row in state.rows:
            row.listed = False
        for item in record["items"]:
            for device in _devices_for(item, listing.devices):
                row = state.row(item["id"], device)
                if row is None:
                    state.rows.append(Row(item, device))
                else:
                    row.item, row.listed = item, True
    elif entry.action == MARK:
        state.row(record["item"], record["device"]).marks.append(Mark(
            entry.sequence, record["status"], record["reason"], record["why_corrected"],
            entry.actor, entry.timestamp))
    elif entry.action == WITHDRAW:
        sequence = int(WITHDRAW_PATH.fullmatch(entry.file_path)[1])
        place = next(i for i, p in enumerate(state.photos) if p.sequence == sequence)
        state.photos[place] = replace(state.photos[place], withdrawn=Withdrawal(
            record["reason"], entry.actor, entry.timestamp))
    else:
        raise ValueError("unknown scene entry")


def _check_choice(case_type, devices):
    if case_type not in CASE_TYPES:
        raise ValueError("choose a case type from the list")
    for kind, count in devices.items():
        if kind not in DEVICE_TYPES:
            raise ValueError(f"the device type {kind!r} is not on the list")
        if not 1 <= count <= MAX_DEVICES:
            raise ValueError(f"the number of each device must be 1 to {MAX_DEVICES}")


class Scene:
    def __init__(self, log):
        self.log, self.folder = log, SCENES / log.case_id

    def read(self):
        return read_scene(self.log.entries(), self.folder)

    @contextmanager
    def _alone(self):
        """No import or other scene entry can come between the checks and the entry."""
        try:
            with only_one_change(self.log.conn, self.log.case_id):
                yield
        except ImportInProgress as error:
            raise ValueError(f"{error}; try again") from None

    def _started(self):
        state = self.read()
        if state is None:
            raise ValueError("no scene has been started for this case")
        if state.problems:
            raise ValueError("; ".join(state.problems))
        return state

    def _keep(self, action, kind, actor, record):
        now = datetime.now(timezone.utc)
        data = json.dumps({**record, "written_at": now.isoformat()}, ensure_ascii=False,
                          indent=2).encode("utf-8")
        keep(self.log, self.folder, action, kind, ".json", data, now, actor)

    def _list(self, case_type, devices, actor, items):
        self._keep(LIST, "lists", actor, {
            "simulated": True, "case_type": case_type, "devices": devices,
            "items": [_snapshot(i) for i in select(items, case_type, devices)]})

    def start(self, review, case_type, devices, actor, simulated, items):
        """review: the checked case that was on screen. items: the whole checklist."""
        if self.log.case_id.lower() == KNOWLEDGE_LOG.lower():
            raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
        if not simulated:
            raise ValueError("confirm that this is a made-up, simulated scene")
        _check_choice(case_type, devices)
        actor = plain(actor, "your name", MAX_NAME)
        with self._alone():
            entries = self.log.entries()
            if any(e.action.startswith(SCENE_PREFIX) for e in entries):
                raise ValueError("a scene has already been started for this case")
            if review.problems and not review.empty:
                raise ValueError("a scene cannot be started while the case's checks fail")
            if review.data_label == OWN_EXPERIMENT:
                raise ValueError("scene records are for simulated cases only")
            if [e.entry_hash for e in entries] != [e.entry_hash for e in review.custody]:
                raise ValueError("the case has changed since it was shown; look at it again")
            self._list(case_type, devices, actor, items)

    def update(self, case_type, devices, actor, items):
        """List the items again, for example after the checklist or the devices changed."""
        _check_choice(case_type, devices)
        actor = plain(actor, "your name", MAX_NAME)
        with self._alone():
            before = self._started().lists[-1].devices
            # A number used again could give one device the marks of another.
            if any(devices.get(kind, 0) < count for kind, count in before.items()):
                raise ValueError("a device cannot be removed; mark its items not applicable")
            self._list(case_type, devices, actor, items)

    def mark(self, item, device, status, actor, reason, why_corrected, seen, items):
        """Record a status. seen: the row's latest mark that was on screen, or 0."""
        actor = plain(actor, "your name", MAX_NAME)
        with self._alone():
            state = self._started()
            row = state.row(item, device)
            if row is None or not row.listed:
                raise ValueError("this item is not on the list")
            if item not in {i.id for i in items if i.verified}:
                raise ValueError("this item is no longer verified; update the list")
            if row not in usable(state, items):
                raise ValueError("this item was confirmed again since; update the list")
            if row.seen != seen:
                raise ValueError("this item was marked again since it was shown; look again")
            # Taking a mark back is a correction too, so it needs a mark to correct.
            if status not in STATUSES and not (status == NOT_MARKED and row.marks):
                raise ValueError("choose collected, not found or not applicable")
            if reason.strip() or status in (NOT_FOUND, NOT_APPLICABLE):
                reason = plain(reason, "the reason", MAX_TEXT)
            if row.marks:
                why_corrected = plain(why_corrected, "why this is corrected", MAX_TEXT)
            self._keep(MARK, "marks", actor, {
                "item": item, "text": row.item["text"], "device": device, "status": status,
                "reason": reason.strip(),
                "why_corrected": why_corrected if row.marks else "", "corrects": seen or None})

    def add_photo(self, data, item, device, actor, staged):
        """Keep a photo's exact bytes. item None: of the whole scene. Return its SHA-256."""
        actor = plain(actor, "your name", MAX_NAME)
        if not staged:
            raise ValueError("confirm that this photo is staged for this made-up scene")
        if data.startswith(b"\xff\xd8\xff"):
            suffix = ".jpg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            suffix = ".png"
        else:
            raise ValueError("a photo must be a JPEG or PNG file")
        if len(data) > MAX_PHOTO:
            raise ValueError("a photo may be up to 20 MB")
        digest = hashlib.sha256(data).hexdigest()
        with self._alone():
            state = self._started()
            row = state.row(item, device) if item else None
            if item and (row is None or not row.listed):
                raise ValueError("this item is not on the list")
            if any((p.sha256, p.item, p.device) == (digest, item, device) and not p.withdrawn
                   for p in state.photos):
                raise ValueError("this photo is already recorded here")
            place = f"photos/{item or 'scene'}/{device.replace(' ', '-') or ANY}"
            keep(self.log, self.folder, PHOTO, place, suffix, data,
                 datetime.now(timezone.utc), actor)
        return digest

    def withdraw_photo(self, sequence, actor, reason):
        """Say that a photo should not count. The photo and its entry stay."""
        actor = plain(actor, "your name", MAX_NAME)
        reason = plain(reason, "the reason", MAX_TEXT)
        with self._alone():
            photo = next((p for p in self._started().photos
                          if p.sequence == sequence and not p.withdrawn), None)
            if photo is None:
                raise ValueError("there is no such photo, or it was already withdrawn")
            self._keep(WITHDRAW, f"withdrawn/{sequence}", actor,
                       {"photo_sha256": photo.sha256, "reason": reason})


# The same tables for the screen and the report: (columns, rows)

def _when(at):
    return f"{local(at)} {UTC}"


def count_unmarked(state):
    unmarked = sum(r.status == NOT_MARKED for r in state.rows)
    return (f"{NOT_MARKED}: {unmarked} of {len(state.rows)}. That does not say whether the work"
            " was done, only that nothing was recorded.")


def list_table(state):
    return (("entry", "time", "by", "case type", "devices"), [
        (s.sequence, _when(s.at), s.actor, s.case_type,
         ", ".join(f"{count} x {kind}" for kind, count in s.devices.items()) or "none")
        for s in state.lists])


def item_table(state):
    return (("item", "device", "status", "reason", "source", "list"), [
        (r.item["text"], r.device, r.status, r.marks[-1].reason if r.marks else "",
         f"{r.item['title']}, version {r.item['version']}, page {r.item['page']}",
         "on the list" if r.listed else "no longer on the list") for r in state.rows])


def mark_table(state):
    marks = sorted(((m, r) for r in state.rows for m in r.marks), key=lambda x: x[0].sequence)
    return (("entry", "time", "by", "item", "device", "status", "reason", "why corrected"), [
        (m.sequence, _when(m.at), m.actor, r.item["text"], r.device, m.status, m.reason,
         m.why_corrected) for m, r in marks])


def photo_table(state):
    texts = {r.item["id"]: r.item["text"] for r in state.rows}
    return (("entry", "time", "by", "kind", "of", "device", "SHA-256", "withdrawn"), [
        (p.sequence, _when(p.at), p.actor, "STAGED",
         texts[p.item] if p.item else "the whole scene", p.device, p.sha256,
         f"by {p.withdrawn.actor}, {_when(p.withdrawn.at)}: {p.withdrawn.reason}"
         if p.withdrawn else "") for p in state.photos])
