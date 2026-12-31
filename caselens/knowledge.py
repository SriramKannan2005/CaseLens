"""Approved reference PDFs, and page-tagged word search over them.

Only PDFs placed in docs/sources are read, and only approved ones are searched.
Each approval is an entry in a hash-chained log of its own. The entry holds the
hash of a record file, and the record holds the hashes of the kept PDF and of the
text taken from it. All of them are checked on every use.

The search index is built in memory from that checked text each time, so there is
no index file that could go out of date or be changed.
"""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from caselens.config import SOURCES  # noqa: F401  (the folder the screen and commands use)
from caselens.custody import KNOWLEDGE_LOG  # noqa: F401  (the screen's log for this)
from caselens.evidence import read_unloaded
from caselens.parse import has_control_characters
from caselens.pdftext import read_pages

KEPT = "approved"  # the folder inside SOURCES for approved copies, old versions included
APPROVE = "KB_APPROVE"
CURRENT, SUPERSEDED = "current", "superseded"

DOCUMENT_ID = re.compile(r"[a-z0-9_-]{1,64}")
RECORD_PATH = re.compile(KEPT + r"/([0-9a-f]{64})\.record\.([a-z0-9_-]{1,64})\.json")
DETAILS = ("title", "source", "version", "licence")
MAX_DETAIL = 300

PASSAGE_WORDS, PASSAGE_STEP = 150, 120  # neighbouring passages share 30 words
MAX_QUESTION = 1000  # characters

LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"})
LETTER = r"[^\W\d_]"
# Matches only the break itself, so a long run of letters costs nothing extra.
LINE_BREAK_HYPHEN = re.compile(
    rf"(?<={LETTER})[-\u2010\u00ad][^\S\n]*\n\s*(?={LETTER})")
MAX_PART = 50  # letters of a split word that are looked at on each side
INVISIBLE = re.compile("[\u00ad\u200b\ufeff]")

# Too common to help a search. A question made only of these finds nothing.
COMMON = frozenset("""a about an and any are as at be been but by can could did do does for from
had has have how i if in into is it its may me my not of on or our s shall should so t than that
the their them then there these they this those to was we were what when where which who whom
whose why will with would you your""".split())


def _ligatures(text):
    return text.translate(LIGATURES)


def normalise(text):
    """The one form in which text is compared.

    1. Ligatures become letters: U+FB00 to U+FB06 only, so a raised 2 stays as it is.
    2. A word split by a hyphen at a line end is joined. Only between letters, so a
       range such as 5-10 is never turned into 510.
    3. Soft hyphens and zero-width characters are removed.
    4. Any run of spaces, tabs and line breaks becomes one space.
    Nothing else changes: capitals, punctuation and numbers stay.
    """
    text = LINE_BREAK_HYPHEN.sub("", _ligatures(text))
    return " ".join(INVISIBLE.sub("", text).split())


def _searchable(text):
    """Normalised text, plus both parts of each word that was joined at a line end.

    A hyphen at a line end may belong to the word (well-known), so both are found.
    """
    parts, plain = [], _ligatures(text)
    for found in LINE_BREAK_HYPHEN.finditer(plain):
        before = plain[max(0, found.start() - MAX_PART):found.start()]
        after = plain[found.end():found.end() + MAX_PART]
        parts += [re.findall(rf"{LETTER}+", before)[-1], re.match(rf"{LETTER}+", after)[0]]
    return " ".join([normalise(text), *parts])


def query_words(question):
    """The question as plain words: no quote, bracket or operator survives."""
    words = re.findall(r"\w+", normalise(question).lower())
    return [w for w in dict.fromkeys(words) if w not in COMMON]


def passages(text):
    """Overlapping pieces of one page, each an exact copy of part of its text."""
    words = [match.span() for match in re.finditer(r"\S+", text)]
    found = []
    for first in range(0, len(words), PASSAGE_STEP):
        chosen = words[first:first + PASSAGE_WORDS]
        found.append(text[chosen[0][0]:chosen[-1][1]])
        if first + PASSAGE_WORDS >= len(words):
            break
    return found


@dataclass(frozen=True)
class Pending:
    file: str
    sha256: str


@dataclass(frozen=True)
class Preview:
    file: str
    sha256: str
    pages: int
    without_text: list  # page numbers


@dataclass(frozen=True)
class Document:
    document: str
    sha256: str
    status: str  # current or superseded
    approved_at: datetime
    approved_by: str
    problem: str | None = None  # why it cannot be used
    title: str = "unknown"  # the rest is unknown when the record is damaged
    source: str = "unknown"
    version: str = "unknown"
    date: str = "unknown"
    licence: str = "unknown"
    file: str = "unknown"
    pages: int = 0
    without_text: tuple = ()


@dataclass(frozen=True)
class Result:
    document: Document
    page: int  # position in the PDF, counted from 1
    label: str  # the number printed in the PDF's own numbering
    passage: str


@dataclass(frozen=True)
class Search:
    results: list
    not_searched: list  # current documents that failed a check


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _real_date(text):
    for form, length in (("%Y", 4), ("%Y-%m", 7), ("%Y-%m-%d", 10)):
        if len(text) == length:
            try:
                datetime.strptime(text, form)
                return True
            except ValueError:
                return False
    return False


def _check_details(document, date, details):
    if not DOCUMENT_ID.fullmatch(document):
        raise ValueError("document needs a short name: small letters, digits, '-' and '_'")
    for name in DETAILS:
        value = details[name]
        if not value or len(value) > MAX_DETAIL or has_control_characters(value):
            raise ValueError(f"{name} must be 1 to {MAX_DETAIL} ordinary characters")
    if not _real_date(date):
        raise ValueError("date must be YYYY, YYYY-MM or YYYY-MM-DD")


class KnowledgeBase:
    def __init__(self, log, folder):
        self.log = log
        self.folder = Path(folder)

    # Files waiting for approval

    def _read(self, name):
        if "/" in name or "\\" in name or not name.lower().endswith(".pdf"):
            raise ValueError("only PDF files placed directly in docs/sources can be used")
        return read_unloaded(self.folder, name)  # refuses links and other folders

    def pending(self):
        """PDFs in the folder whose exact contents were never approved."""
        approved = {d.sha256 for d in self.documents()}
        if not self.folder.is_dir():
            return []
        found = []
        for path in sorted(self.folder.iterdir()):
            if path.is_file() and path.suffix.lower() == ".pdf":
                try:
                    digest = _sha256(self._read(path.name))
                except (OSError, ValueError):  # a link, or gone since it was listed
                    continue
                if digest not in approved:
                    found.append(Pending(path.name, digest))
        return found

    def preview(self, name):
        data = self._read(name)
        pages = read_pages(data)
        return Preview(name, _sha256(data), len(pages), _without_text(pages))

    def approve(self, name, sha256, actor, *, document, title, source, version, date, licence):
        """Keep a copy and record the approval. sha256 is of the file that was previewed."""
        document, date = document.strip(), date.strip()
        details = {"title": title.strip(), "source": source.strip(),
                   "version": version.strip(), "licence": licence.strip()}
        _check_details(document, date, details)
        data = self._read(name)
        if _sha256(data) != sha256:
            raise ValueError(f"{name} has changed since it was shown; look at it again")
        self._refuse_case_evidence(sha256)
        for known in self.documents():
            if known.sha256 == sha256:
                raise ValueError(f"this file is already approved, as {known.document}")
            if known.document == document and known.version == details["version"]:
                raise ValueError(f"{document} already has a version {known.version}")
        pages = read_pages(data)
        without_text = _without_text(pages)
        if len(without_text) == len(pages):
            raise ValueError("this PDF has no text to search; it may be a scan")

        text = json.dumps(pages, ensure_ascii=False).encode("utf-8")
        record = json.dumps({
            "document": document, **details, "date": date, "file": name, "sha256": sha256,
            "text_sha256": _sha256(text), "pages": len(pages), "without_text": without_text,
        }, ensure_ascii=False, indent=2).encode("utf-8")
        record_path = f"{KEPT}/{sha256}.record.{document}.json"
        (self.folder / KEPT).mkdir(exist_ok=True)
        # Files first: without the log entry they are ignored.
        (self.folder / KEPT / f"{sha256}.pdf").write_bytes(data)
        (self.folder / KEPT / f"{sha256}.text.json").write_bytes(text)
        (self.folder / record_path).write_bytes(record)
        self.log.append(actor, APPROVE, record_path, _sha256(record))

    def _refuse_case_evidence(self, sha256):
        """Anything that a case recorded: its evidence, an added file, a report or a letter."""
        with self.log.conn.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM custody_log WHERE case_id <> %s"
                           " AND file_hash = %s", (self.log.case_id, sha256))
            if cursor.fetchone()[0]:
                raise ValueError("this file is recorded in a case, and case evidence is never indexed")

    # Approved documents

    def documents(self):
        """Every approved version, oldest first, checked against the log."""
        entries = [e for e in self.log.entries() if e.action == APPROVE]
        parsed = [(e, RECORD_PATH.fullmatch(e.file_path or "")) for e in entries]
        # The name comes from the log, so a damaged newest version still replaces the old.
        newest = {match[2]: e.sequence for e, match in parsed if match}
        found = []
        for entry, match in parsed:
            if not match:
                raise ValueError(f"log entry {entry.sequence} does not name a record")
            sha256, document = match.groups()
            status = CURRENT if newest[document] == entry.sequence else SUPERSEDED
            fields = dict(document=document, sha256=sha256, status=status,
                          approved_at=entry.timestamp, approved_by=entry.actor)
            try:
                record = json.loads(self._kept(entry.file_path, entry.file_hash))
                fields.update({k: record[k] for k in (*DETAILS, "date", "file", "pages")},
                              without_text=tuple(record["without_text"]))
                self._kept(f"{KEPT}/{sha256}.pdf", sha256)
                self._kept(f"{KEPT}/{sha256}.text.json", record["text_sha256"])
            except (OSError, ValueError) as error:
                fields["problem"] = str(error)
            found.append(Document(**fields))
        return found

    def _kept(self, path, sha256):
        """A kept file's bytes, only if they still match their recorded hash."""
        try:
            data = read_unloaded(self.folder, path)
        except FileNotFoundError:
            raise ValueError(f"{path} is missing") from None
        if _sha256(data) != sha256:
            raise ValueError(f"{path} has changed since it was approved")
        return data

    def kept_pdf(self, document):
        return self.folder / KEPT / f"{document.sha256}.pdf"

    def page_texts(self, document):
        """The checked text of each page, as {"label", "text"}."""
        record = next(e for e in self.log.entries() if e.action == APPROVE
                      and e.file_path == f"{KEPT}/{document.sha256}.record.{document.document}.json")
        text_hash = json.loads(self._kept(record.file_path, record.file_hash))["text_sha256"]
        return json.loads(self._kept(f"{KEPT}/{document.sha256}.text.json", text_hash))

    # Search

    def search(self, question, limit=5):
        """The best passage of each matching page, best first. Current versions only."""
        if len(question) > MAX_QUESTION:
            raise ValueError(f"the question is too long (more than {MAX_QUESTION} characters)")
        current = [d for d in self.documents() if d.status == CURRENT]
        usable = [d for d in current if d.problem is None]
        not_searched = [d for d in current if d.problem is not None]
        words = query_words(question)
        if not words or not usable:
            return Search([], not_searched)
        with closing(sqlite3.connect(":memory:")) as index:
            index.execute("CREATE VIRTUAL TABLE passage USING fts5(body, original UNINDEXED,"
                          " document UNINDEXED, page UNINDEXED, label UNINDEXED,"
                          " tokenize = 'porter unicode61')")
            for number, document in enumerate(usable):
                index.executemany(
                    "INSERT INTO passage VALUES (?, ?, ?, ?, ?)",
                    [(_searchable(part), part, number, page, content["label"])
                     for page, content in enumerate(self.page_texts(document), start=1)
                     for part in passages(content["text"])])
            # Each word is quoted, which FTS5 reads as text and never as an operator.
            rows = index.execute(
                "SELECT original, document, page, label FROM passage WHERE passage MATCH ?"
                " ORDER BY rank, document, page, rowid",
                (" OR ".join(f'"{word}"' for word in words),))
            best = {}
            for original, number, page, label in rows:
                best.setdefault((number, page), Result(usable[number], page, label, original))
                if len(best) == limit:
                    break
        return Search(list(best.values()), not_searched)


def _without_text(pages):
    return [n for n, page in enumerate(pages, start=1) if not normalise(page["text"])]
