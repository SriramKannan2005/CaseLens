"""Files added for analysis, and what was read from them, kept in the case's custody log.

The exact bytes are kept, with an entry of their own, so their hash is in the log. The details,
every check, bookmark and extracted frame are entries too, and none is ever edited.

A file is simulated or the owner's own clip, and one case holds only one kind, so the two are
never pooled. Nothing here is a flag or a finding.
"""

import hashlib
import io
import json
import struct
import zipfile
import zlib
from collections import namedtuple
from dataclasses import dataclass, field
from datetime import datetime, timezone

from caselens.answers import keep, software_version
from caselens.caserecord import CaseRecord, read_files
from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.config import DATA
from caselens.container import AVI, container_of
from caselens.custody import KNOWLEDGE_LOG
from caselens.evidence import read_unloaded
from caselens.importer import ADD, ADD_OWN, FILE_PREFIX
from caselens.parse import OWN_EXPERIMENT, SIMULATED

FILES = DATA / "files"
KEPT, CHECK = FILE_PREFIX + "KEPT", FILE_PREFIX + "CHECK"
BOOKMARK, UNMARK, FRAME = (FILE_PREFIX + n for n in ("BOOKMARK", "UNMARK", "FRAME"))
FOLDERS = {KEPT: "kept", ADD: "added", ADD_OWN: "added", CHECK: "checks", BOOKMARK: "bookmarks", UNMARK: "bookmarks",
           FRAME: "frames"}

VIDEO, IMAGE, DOCUMENT = "video", "image", "document"
FACTS, SCORES, INDICATORS = "video facts", "image scores", "document indicators"
FRAME_SCORES = "video frame scores, experimental"
FRAME_SCORES_ON = False  # neither shown nor recorded until they are measured on the owner's clips
# own: whether it may be the owner's own clip. exhibit: whether it must belong to one
Kind = namedtuple("Kind", "endings limit own exhibit", defaults=(False,))
KINDS = {VIDEO: Kind(("mp4", "m4v", "mov", "avi"), 100_000_000, True),
         IMAGE: Kind(("jpg", "jpeg", "png"), 25_000_000, False, True),
         DOCUMENT: Kind(("pdf", "docx", "xlsx", "pptx", "doc", "xls", "ppt"), 25_000_000, False)}
CHECKS = {FACTS: VIDEO, SCORES: IMAGE, INDICATORS: DOCUMENT, FRAME_SCORES: VIDEO}  # which kind of file each check is for
CLIP_RULE = ("My own clip, filmed for this project, with no people, number plates, documents or"
             " screens in it")
MADE_UP = "This is a made-up, simulated file, with no real person's data in it"
LOCATION = ("A file can hold a location. CaseLens does not show or record it, but it stays inside the"
            " kept original.")


OFFICE = {"word/document.xml": ".docx", "xl/workbook.xml": ".xlsx", "ppt/presentation.xml": ".pptx"}
OLD_OFFICE = {"WordDocument": ".doc", "PowerPoint Document": ".ppt", "Workbook": ".xls", "Book": ".xls"}


def _document(data):
    """The ending of a PDF or Office document, or "". Nothing inside is unpacked."""
    if data.startswith(b"%PDF-"):
        return ".pdf"
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return next((ending for name, ending in OLD_OFFICE.items()
                     if name.encode("utf-16-le") + b"\0\0" in data), "")
    if data.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except (zipfile.BadZipFile, ValueError, NotImplementedError):
            return ""
        return next((ending for name, ending in OFFICE.items() if name in names), "")
    return ""


def kind_of(data):
    """(kind, file ending) from the bytes, not from the name. (None, "") if it is not taken."""
    container = container_of(data)
    if container:
        return VIDEO, ".avi" if container == AVI else ".mov" if data[8:10] == b"qt" else ".mp4"
    for start, ending in ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png")):
        if data.startswith(start):
            return IMAGE, ending
    ending = _document(data)
    return (DOCUMENT, ending) if ending else (None, "")


@dataclass(frozen=True)
class Entry:
    sequence: int
    action: str
    data: dict
    actor: str
    recorded: datetime


@dataclass
class File:
    entry: Entry
    path: str  # of the kept bytes, inside this case's folder
    checks: list = field(default_factory=list)
    bookmarks: list = field(default_factory=list)  # taken-back ones included
    frames: list = field(default_factory=list)
    unmarked: dict = field(default_factory=dict)  # bookmark: the entry that takes it back

    @property
    def id(self):
        return self.entry.sequence

    @property
    def sha256(self):
        return self.entry.data["sha256"]

    @property
    def kind(self):
        return self.entry.data["kind"]

    @property
    def name(self):
        return self.entry.data["name"]

    def latest(self, check):
        return next((c for c in reversed(self.checks) if c.data["check"] == check), None)

    @property
    def standing(self):
        """The bookmarks that were not taken back."""
        return [b for b in self.bookmarks if b.sequence not in self.unmarked]


@dataclass
class State:
    files: list = field(default_factory=list)
    kept: dict = field(default_factory=dict)  # entry: (path, SHA-256)
    problems: list = field(default_factory=list)
    seen: int = 0  # the latest entry here, so a change made elsewhere is noticed

    @property
    def origin(self):
        """The label of the case's files, or None if there are none."""
        return self.files[0].entry.data["origin"] if self.files else None

    def file(self, number):
        return next((f for f in self.files if f.id == number), None)


def read_state(entries, folder):
    """The files of a case, or None if none was ever added."""
    entries = [e for e in entries if e.action.startswith(FILE_PREFIX)]
    if not entries:
        return None
    state = State(seen=entries[-1].sequence)

    def apply(entry, data):
        if entry.action == KEPT:
            state.kept[entry.sequence] = (entry.file_path, entry.file_hash)
            return
        made = json.loads(data)
        found = Entry(entry.sequence, entry.action, made["data"], entry.actor, entry.timestamp)
        if entry.action in (ADD, ADD_OWN):
            path, digest = state.kept[found.data["kept"]]
            if digest != found.data["sha256"] or (entry.action == ADD_OWN) != (
                    found.data["origin"] == OWN_EXPERIMENT):
                raise ValueError
            state.files.append(File(found, path))
            return
        file = state.file(found.data["file"])
        if entry.action == UNMARK:
            file.unmarked[found.data["bookmark"]] = found
        else:
            {CHECK: file.checks, BOOKMARK: file.bookmarks, FRAME: file.frames}[
                entry.action].append(found)

    read_files(entries, folder, "added", state.problems, apply)
    return state


def png(frame):
    """A frame (blue, green, red) as PNG, without loss and without another package."""
    height, width = frame.shape[:2]
    rows = b"".join(b"\0" + row.tobytes() for row in frame[:, :, ::-1])

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


class Files(CaseRecord):
    def __init__(self, log):
        super().__init__(log, FILES / log.case_id)

    def read(self):
        return read_state(self.log.entries(), self.folder) or State()

    def add(self, review, data, name, origin, confirmed, actor, exhibit=None, note=""):
        """Keep a file's exact bytes and its details. Return the number of its entry."""
        actor = plain(actor, "your name", MAX_NAME)
        name = plain(name, "the file name", MAX_NAME)
        note = plain(note, "the note", MAX_TEXT) if note.strip() else ""
        kind, ending = kind_of(data)
        if kind is None:
            raise ValueError("this file cannot be added: its contents are not one of the formats listed")
        if len(data) > KINDS[kind].limit:
            raise ValueError(f"this kind of file ({kind}) may be up to {KINDS[kind].limit // 1_000_000} MB")
        if origin not in (SIMULATED, OWN_EXPERIMENT):
            raise ValueError("say whether this file is simulated or your own clip")
        if origin == OWN_EXPERIMENT and not KINDS[kind].own:
            raise ValueError(f"this file ({kind}) must be simulated; only video clips may be your own")
        if KINDS[kind].exhibit and exhibit is None:
            raise ValueError(f"this file ({kind}) must belong to an exhibit; add the exhibit first")
        if not confirmed:
            raise ValueError("confirm what this file is")
        digest = hashlib.sha256(data).hexdigest()
        with self._alone():
            state = self._ready(review)
            if any(f.sha256 == digest for f in state.files):
                raise ValueError("this file was already added to this case")
            holds = state.origin or (review.data_label if review.imported or review.entered_here
                                     else None)
            if holds not in (None, origin):
                raise ValueError("simulated files and own clips are kept apart, and this case holds the"
                                 " other kind; use a new case")
            held = {e.id for e in review.exhibits.exhibits} if review.exhibits else set()
            if exhibit is not None and exhibit not in held:
                raise ValueError("this exhibit is not in the case")
            kept = self._bytes(data, ending, actor)
            action = ADD_OWN if origin == OWN_EXPERIMENT else ADD
            return self._put(action, actor, {"kept": kept, "sha256": digest, "size": len(data),
                                          "kind": kind, "name": name, "origin": origin,
                                          "exhibit": exhibit, "note": note})

    def data(self, file):
        """The bytes of a file, checked against the log again."""
        data = read_unloaded(self.folder, file.path)
        if hashlib.sha256(data).hexdigest() != file.sha256:
            raise ValueError(f"{file.name} has changed since it was added")
        return data

    def record_check(self, review, number, check, result, actor):
        """Record what a check found. Run again, it is a new entry and the earlier one stays."""
        actor = plain(actor, "your name", MAX_NAME)
        with self._alone():
            file = self._file(review, number)
            if CHECKS.get(check) != file.kind:
                raise ValueError(f"this check is not for a {file.kind} file")
            if check == FRAME_SCORES and not FRAME_SCORES_ON:
                raise ValueError("scores for video frames are switched off until they are measured on video")
            if check == FRAME_SCORES and file.latest(FACTS) is None:
                raise ValueError("read the facts of this video first")
            return self._put(CHECK, actor, {"file": number, "sha256": file.sha256, "check": check,
                                            "software": software_version(), "result": result})

    def bookmark(self, review, number, frame, note, actor):
        actor = plain(actor, "your name", MAX_NAME)
        note = plain(note, "the note", MAX_TEXT)
        with self._alone():
            file = self._file(review, number)
            return self._put(BOOKMARK, actor, {"file": number, "note": note, **_place(file, frame)})

    def take_back(self, review, number, bookmark, why, actor):
        """Say that a bookmark should not count. Both entries stay."""
        actor = plain(actor, "your name", MAX_NAME)
        why = plain(why, "why it is taken back", MAX_TEXT)
        with self._alone():
            file = self._file(review, number)
            if bookmark not in {b.sequence for b in file.standing}:
                raise ValueError("there is no such bookmark, or it was already taken back")
            return self._put(UNMARK, actor, {"file": number, "bookmark": bookmark, "why": why})

    def add_frame(self, review, number, frame, picture, actor):
        """Keep one decoded frame as PNG, with its number, its time and the video's hash."""
        actor = plain(actor, "your name", MAX_NAME)
        data = png(picture)
        with self._alone():
            file = self._file(review, number)
            place = _place(file, frame)
            if any(f.data["frame"] == frame for f in file.frames):
                raise ValueError(f"frame {frame} was already extracted")
            kept = self._bytes(data, ".png", actor)
            return self._put(FRAME, actor, {
                "file": number, **place, "video_sha256": file.sha256, "kept": kept,
                "sha256": hashlib.sha256(data).hexdigest()})

    def _file(self, review, number):
        file = self._ready(review).file(number)
        if file is None:
            raise ValueError("this file is not in the case")
        return file

    def _ready(self, review):
        """The files, read again, if something new can be put in this case."""
        if self.log.case_id.lower() == KNOWLEDGE_LOG.lower():
            raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
        if review.problems and not review.empty:
            raise ValueError("nothing can be added while the case's checks fail")
        entries = self.log.entries()
        if [e.entry_hash for e in entries] != [e.entry_hash for e in review.custody]:
            raise ValueError("the case has changed since it was shown; look at it again")
        state = read_state(entries, self.folder) or State()
        if state.problems:
            raise ValueError("; ".join(state.problems))
        return state

    def _bytes(self, data, ending, actor):
        keep(self.log, self.folder, KEPT, FOLDERS[KEPT], ending, data, datetime.now(timezone.utc), actor)
        return self.log.entries()[-1].sequence

    def _put(self, action, actor, data):
        self._keep(action, FOLDERS[action], actor, {"data": data})
        return self.log.entries()[-1].sequence


def _place(file, frame):
    """The frame and its time, if the video has it. The facts are recorded first, so this is known."""
    facts = file.latest(FACTS)
    if facts is None:
        raise ValueError("read the facts of this video first")
    if not isinstance(frame, int) or not 0 <= frame < facts.data["result"]["decoded"]:
        raise ValueError("this video has no frame with that number")
    times = facts.data["result"]["times"]
    return {"frame": frame, "seconds": times[frame] if times else None}
