"""Scene checklist items, each resting on a quote from an approved source.

A person writes an item in their own words, with a document, page and quote. It
is UNVERIFIED until a person confirms it against the page, and nobody can confirm
it unless the quote is really on that page.

"Verified" is never stored. It is worked out on every read: there is a
confirmation, it was made against the document's current version, and the quote
is still there. So approving a new version makes its items unverified again.

Items, confirmations and withdrawals are files whose hashes are in the knowledge
base log. The log also names the item, so a damaged withdrawal still withdraws.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from caselens.answers import MIN_WORDS, keep, long_enough, verify
from caselens.evidence import read_unloaded
from caselens.knowledge import CURRENT
from caselens.localtime import UTC, local
from caselens.parse import has_control_characters, safe

ADD, CONFIRM, WITHDRAW = "KB_ITEM_ADD", "KB_ITEM_CONFIRM", "KB_ITEM_WITHDRAW"
ABOUT_ITEM = re.compile(r"items/([0-9a-f]{16})/[^/]+")
MAX_TEXT, MAX_NAME = 500, 128

# Removing or renaming a value makes the items that use it unverified.
CASE_TYPES = ("road incident", "theft or burglary", "assault", "online fraud",
              "unauthorised access", "data theft or leak", "other")
DEVICE_TYPES = ("mobile phone", "computer", "storage device", "camera or video recorder",
                "vehicle unit or dashcam", "network device", "online or cloud account", "other")
ANY = "any"  # for items that always apply

NONE_VERIFIED = "no verified checklist items"
NOT_NOTHING = "This does not mean that there is nothing to do."
INCOMPLETE = ("This checklist may be incomplete. It holds only items that were written and"
              " confirmed here, and it does not replace training or instructions.")


@dataclass(frozen=True)
class Item:
    id: str
    text: str  # its author's own words
    case_type: str
    device_type: str
    document: str
    title: str
    version: str  # of the document that page and quote refer to
    page: int
    quote: str
    added_by: str
    added_at: datetime
    verified: bool = False
    why: str = "not confirmed yet"  # why it is not verified
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None


@dataclass
class State:
    items: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # records that failed their check


def _plain(value, name, limit):
    value = " ".join(value.split())
    if not value or len(value) > limit or has_control_characters(value):
        raise ValueError(f"{name} must be 1 to {limit} ordinary characters")
    return value


def type_problem(case_type, device_type):
    """Why these types cannot be used, or None. A near match is never guessed."""
    for name, value, allowed in (("case type", case_type, CASE_TYPES),
                                 ("device type", device_type, DEVICE_TYPES)):
        if value != ANY and value not in allowed:
            return f"the {name} {value!r} is not on the list"
    return None


class Checklist:
    def __init__(self, base, folder):
        self.base, self.log, self.folder = base, base.log, Path(folder)

    def _load(self, entry):
        """A record's contents, only if they still match the log."""
        try:
            data = read_unloaded(self.folder, entry.file_path)
            if hashlib.sha256(data).hexdigest() == entry.file_hash:
                return json.loads(data)
            reason = "has changed"
        except (OSError, ValueError):
            reason = "is missing or cannot be read"
        raise ValueError(f"log entry {entry.sequence} ({entry.action}): its record {reason}")

    def _current(self):
        return {d.document: d for d in self.base.documents() if d.status == CURRENT}

    def quote_problem(self, document, page, quote):
        """Why this quote cannot support an item, or None when it is on the page."""
        if document.problem:
            return f"the document failed its check: {document.problem}"
        if not 1 <= page <= document.pages:
            return f"{document.document} has no page {page}"
        if not long_enough(quote):
            return f"the quote must be at least {MIN_WORDS} words"
        if verify(quote, self.page_text(document, page)) is None:
            return f"the quote is not on page {page}, word for word"
        return None

    def page_text(self, document, page):
        return self.base.page_texts(document)[page - 1]["text"]

    def read(self):
        """Every item that was not withdrawn, with its state worked out now."""
        entries = self.log.entries()
        documents = self.base.documents()
        by_hash = {d.sha256: d for d in documents}
        current = {d.document: d for d in documents if d.status == CURRENT}
        about = {}
        for entry in entries:
            if entry.action in (CONFIRM, WITHDRAW):
                match = ABOUT_ITEM.fullmatch(entry.file_path or "")
                if match:
                    about.setdefault((entry.action, match[1]), []).append(entry)
        state = State()
        for entry in (e for e in entries if e.action == ADD):
            identifier = entry.file_hash[:16]
            if (WITHDRAW, identifier) in about:
                continue
            try:
                record = self._load(entry)
            except ValueError as error:
                state.problems.append(f"{error}. An item is not shown")
                continue
            cited = by_hash[record["document_sha256"]]
            item = Item(identifier, record["text"], record["case_type"], record["device_type"],
                        record["document"], cited.title, cited.version, record["page"],
                        record["quote"], entry.actor, entry.timestamp)
            for confirmed in about.get((CONFIRM, identifier), []):
                try:
                    found = self._load(confirmed)
                except ValueError as error:
                    state.problems.append(f"{error}. That confirmation does not count")
                    continue
                item = self._confirmed(item, confirmed, found, by_hash, current)
            problem = type_problem(item.case_type, item.device_type)
            if problem:
                item = replace(item, verified=False, why=f"{problem}; withdraw this item and"
                                                         " add it again")
            state.items.append(item)
        return state

    def _confirmed(self, item, entry, record, by_hash, current):
        checked, now = by_hash[record["document_sha256"]], current[item.document]
        item = replace(item, title=checked.title, version=checked.version, page=record["page"],
                       quote=record["quote"])
        if checked.sha256 != now.sha256:
            return replace(item, why=f"version {now.version} of the document was approved after"
                                     " it was confirmed; check it again")
        problem = self.quote_problem(now, item.page, item.quote)
        if problem:
            return replace(item, why=problem)
        return replace(item, verified=True, why="", confirmed_by=entry.actor,
                       confirmed_at=entry.timestamp)

    def add(self, *, text, document, page, quote, case_type, device_type, actor):
        """Write an unverified item. Return its id."""
        actor = _plain(actor, "your name", MAX_NAME)
        text = _plain(text, "the item", MAX_TEXT)
        case_type, device_type = case_type.strip().lower(), device_type.strip().lower()
        problem = type_problem(case_type, device_type)
        if problem:
            raise ValueError(problem)
        source = self._current().get(document)
        if source is None:
            raise ValueError(f"{document} is not an approved document")
        problem = self.quote_problem(source, page, quote)
        if problem:
            raise ValueError(problem)
        if any((i.text, i.document, i.case_type, i.device_type)
               == (text, document, case_type, device_type) for i in self.read().items):
            raise ValueError("this item is already on the list")
        return self._keep(ADD, "items", actor, {
            "text": text, "case_type": case_type, "device_type": device_type,
            "document": document, "document_sha256": source.sha256, "page": page,
            "quote": quote})

    def confirm(self, identifier, page, quote, document_sha256, actor):
        """Record that a person checked the item against the page.

        document_sha256 is of the version that was on screen.
        """
        actor = _plain(actor, "your name", MAX_NAME)
        item = self._find(identifier)
        if item.verified:
            raise ValueError("this item is already verified")
        problem = type_problem(item.case_type, item.device_type)
        if problem:
            raise ValueError(problem)
        source = self._current()[item.document]
        if source.sha256 != document_sha256:
            raise ValueError("the document has changed since it was shown; look at it again")
        problem = self.quote_problem(source, page, quote)
        if problem:
            raise ValueError(problem)
        self._keep(CONFIRM, f"items/{identifier}", actor, {
            "item": identifier, "text": item.text, "document": item.document,
            "document_sha256": source.sha256, "page": page, "quote": quote})

    def withdraw(self, identifier, actor):
        """Take an item off the list. Its records and log entries stay."""
        actor = _plain(actor, "your name", MAX_NAME)
        self._keep(WITHDRAW, f"items/{identifier}", actor,
                   {"item": identifier, "text": self._find(identifier).text})

    def _find(self, identifier):
        for item in self.read().items:
            if item.id == identifier:
                return item
        raise ValueError("there is no such item")

    def _keep(self, action, kind, actor, record):
        now = datetime.now(timezone.utc)
        data = json.dumps({**record, "written_at": now.isoformat()}, ensure_ascii=False,
                          indent=2).encode("utf-8")
        keep(self.log, self.folder, action, kind, ".json", data, now, actor)
        return hashlib.sha256(data).hexdigest()[:16]


def format_checklist(items):
    """The verified items as text. An empty list always says what it does not mean."""
    lines, verified = [INCOMPLETE, ""], [i for i in items if i.verified]
    if not verified:
        lines += [f"{NONE_VERIFIED}. {NOT_NOTHING}"]
    for i in verified:
        lines += [safe(f"- {i.text}"),
                  safe(f"    case type: {i.case_type}; device type: {i.device_type}"),
                  safe(f'    "{" ".join(i.quote.split())}"'),
                  safe(f"    {i.title}, version {i.version}, page {i.page}"),
                  safe(f"    confirmed by {i.confirmed_by}, {local(i.confirmed_at)} {UTC}"), ""]
    return "\n".join(lines).rstrip()
