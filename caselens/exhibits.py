"""Exhibits of any kind, and who had each one, when, and under which seal.

Everything is an entry in the case's own custody log, with the details in a file
whose hash is in that entry. Nothing is ever edited: a correction is a new entry
that names the one it corrects, and both stay in the history.

Whoever holds an exhibit is picked from the people and places registered in the case,
so one holder is always written the same way.

Simulated exhibits only. What is recorded here is what somebody typed. It cannot
show that an entry is true.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from caselens.caserecord import CaseRecord, read_files
from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.config import DATA
from caselens.custody import KNOWLEDGE_LOG
from caselens.importer import EXHIBIT_PREFIX
from caselens.parse import OWN_EXPERIMENT

EXHIBITS = DATA / "exhibits"
ADD, CORRECT = EXHIBIT_PREFIX + "ADD", EXHIBIT_PREFIX + "CORRECT"
EVENT, LIMIT = EXHIBIT_PREFIX + "EVENT", EXHIBIT_PREFIX + "LIMIT"
HOLDER, EXPLAIN = EXHIBIT_PREFIX + "HOLDER", EXHIBIT_PREFIX + "EXPLAIN"
RETIRE, CONFIRM = EXHIBIT_PREFIX + "RETIRE", EXHIBIT_PREFIX + "CONFIRM"
MARK = EXHIBIT_PREFIX + "MARK"
PERSON, PLACE = "person", "place"
LAB_LIMIT, TRANSIT_LIMIT = "lab", "transit"
TYPES = ("phone", "blood swab", "tool mark", "drinking glass", "print lift", "reference sample",
         "tissue", "other")
COLLECTED, SEALED, HANDED_OVER, RECEIVED = "collected", "sealed", "handed over", "received"
SEAL_CHECKED, OPENED, RESEALED = "seal checked", "opened", "resealed"
RETURNED, DISPOSED = "returned", "disposed"
HELD = "held pending trial or appeal"  # only for an exhibit marked for DNA examination
KINDS = (SEALED, HANDED_OVER, RECEIVED, SEAL_CHECKED, OPENED, RESEALED, RETURNED, DISPOSED)
PERMITTED = (OPENED, RESEALED)  # these need a court permission reference while it is held
TRANSFERS = (HANDED_OVER, RECEIVED, RETURNED)  # these need someone at both ends
NEED_REASON = (OPENED, RETURNED, DISPOSED)
MISTAKE = "entered in error"  # only as a correction: the event stops counting
ZONES = ("Asia/Kolkata", "UTC")  # neither changes its clocks, so no typed time is ambiguous
TIME = "%Y-%m-%d %H:%M"
MAX_NUMBER = 40
WHO = ("giver", "receiver", "carrier")  # the fields of an event that name a holder


@dataclass(frozen=True)
class Event:
    sequence: int  # its custody log entry
    kind: str
    at: datetime | None  # None: recorded as not known
    giver: str  # who it came from, or who had it
    receiver: str  # who it went to, for a transfer
    seal: str  # "" when none was recorded
    reason: str
    at_lab: bool
    actor: str  # who made this entry
    entered: datetime
    corrects: int | None = None
    why: str = ""
    carrier: str = ""  # who took a handover from one to the other, if anyone was named
    first_names: tuple = ()  # (field, name) as entered, where that name was replaced later
    permission: str = ""  # court permission reference, for opening and resealing

    def entered_as(self, who):
        return dict(self.first_names).get(who, getattr(self, who))

    def name_of(self, who):
        """The name as it was entered, and the one it was replaced with, if any."""
        first, now = self.entered_as(who), getattr(self, who)
        return first if first == now else f"{first} (now {now})"

    def renamed(self, old, new):
        fields = [f for f in WHO if same_name(getattr(self, f), old)]
        first = {**{f: getattr(self, f) for f in fields}, **dict(self.first_names)}
        return replace(self, **dict.fromkeys(fields, new), first_names=tuple(first.items()))


@dataclass(frozen=True)
class Holder:
    name: str
    kind: str  # PERSON or PLACE
    earlier: tuple = ()  # names this one replaced


@dataclass(frozen=True)
class Retired:
    sequence: int  # its custody log entry
    name: str
    replacement: str  # "" if none
    why: str
    actor: str
    entered: datetime


@dataclass(frozen=True)
class Explanation:
    """What somebody said about a flag. The checks never read it, so it cannot clear one."""
    sequence: int  # its custody log entry
    kind: str  # the flag it answers: its kind, entries and wording at that time
    events: tuple
    flag_text: str
    text: str
    actor: str
    entered: datetime
    diary: str = ""  # case diary reference, for the 48-hour flag only


@dataclass(frozen=True)
class Mark:
    """That an exhibit is for DNA examination, or that this is taken back."""
    sequence: int  # its custody log entry
    on: bool
    why: str
    actor: str
    entered: datetime


@dataclass(frozen=True)
class Confirmation:
    """Who confirmed that a handover arrived. No check reads it, so it cannot clear a flag."""
    sequence: int  # its custody log entry
    handover: int  # the entry it is about
    by: str  # "" if it only takes back the one before
    at: datetime | None  # None: recorded as not known
    actor: str
    entered: datetime
    corrects: int | None = None
    why: str = ""
    first_by: str = ""  # as entered, where that name was replaced later

    @property
    def name(self):
        return f"{self.first_by} (now {self.by})" if self.first_by not in ("", self.by) else self.by


@dataclass
class Exhibit:
    id: int  # the custody log entry that added it
    details: dict
    events: list = field(default_factory=list)  # every one, in the order entered
    limit_hours: float | None = None  # from collection to the lab
    transit_hours: float | None = None  # with a named carrier, from handover to receipt
    explanations: list = field(default_factory=list)
    confirmations: list = field(default_factory=list)  # every one, in the order entered
    marks: list = field(default_factory=list)  # "for DNA examination", every change of it
    seen: int = 0  # its latest entry, so a change made elsewhere is noticed
    taken_from: str = ""  # the number of the exhibit it was taken from, if one was recorded

    def __getattr__(self, name):
        if name in ("number", "type", "description", "place", "packaging", "zone"):
            return self.details[name]
        raise AttributeError(name)

    @property
    def dna(self):
        """Marked for DNA examination. Never guessed from its type."""
        return bool(self.marks) and self.marks[-1].on

    def dna_at(self, sequence):
        """Whether it was marked for DNA examination when this entry was made."""
        before = [m for m in self.marks if m.sequence < sequence]
        return bool(before) and before[-1].on

    @property
    def held(self):
        """The event that marked it as held, if that counts now."""
        return next((e for e in self.current() if e.kind == HELD), None)

    def corrected_by(self, event):
        return next((e for e in self.events if e.corrects == event.sequence), None)

    def standing(self, event):
        """What an event corrects, or is corrected by. "" for one that was never corrected."""
        newer = self.corrected_by(event)
        parts = [f"corrects entry {event.corrects}: {event.why}"] if event.corrects else []
        if newer:
            parts.append(f"corrected by entry {newer.sequence}")
        elif parts and event.kind != MISTAKE:
            parts.append("counts now")
        return "; ".join(parts)

    def confirmation(self, handover):
        """The one that counts for this handover entry, or None."""
        last = next((c for c in reversed(self.confirmations)
                     if c.handover == handover.sequence), None)
        return last if last and last.by else None

    def handovers(self):
        return [e for e in self.current() if e.kind == HANDED_OVER]

    def explained(self, flag):
        """The explanations of this flag. If what the flag says has changed, there are none."""
        return [e for e in self.explanations
                if (e.kind, e.events, e.flag_text) == (flag.kind, flag.events, flag.text)]

    def rename(self, old, new):
        """Write a replaced name the new way, so that it stays the same holder."""
        self.events = [e.renamed(old, new) for e in self.events]
        if same_name(self.details["collected_by"], old):
            self.details = {**self.details, "collected_by": new}
        self.confirmations = [replace(c, by=new, first_by=c.first_by or c.by)
                              if same_name(c.by, old) else c for c in self.confirmations]
        # The flag says the same as before, so its explanation still answers it.
        word = re.compile(rf"(?<!\w){re.escape(old)}(?!\w)")
        self.explanations = [replace(e, flag_text=word.sub(lambda _: new, e.flag_text))
                             for e in self.explanations]

    def current(self):
        """The events that count, each in the place of the one it corrects."""
        latest = []
        for event in (e for e in self.events if e.corrects is None):
            while newer := self.corrected_by(event):
                event = newer
            if event.kind != MISTAKE:
                latest.append(event)
        return latest


@dataclass
class State:
    exhibits: list = field(default_factory=list)
    holders: list = field(default_factory=list)  # registered people and places
    retired: list = field(default_factory=list)  # names that can no longer be picked
    problems: list = field(default_factory=list)  # any of these withholds the record

    def get(self, exhibit_id):
        return next(e for e in self.exhibits if e.id == exhibit_id)

    def registered(self, name, what, kinds=(PERSON, PLACE)):
        """The name as it was registered."""
        for holder in self.holders:
            if same_name(holder.name, name) and holder.kind in kinds:
                return holder.name
        raise ValueError(f"{what}: choose a registered {' or '.join(kinds)}")

    def unused_name(self, name, but=None):
        """Refuse a name that belongs to another holder, or did before it was retired."""
        own = but.earlier if but else ()
        taken = [n for h in self.holders if h != but for n in (h.name, *h.earlier)]
        taken += [r.name for r in self.retired if not any(same_name(r.name, n) for n in own)]
        if any(same_name(n, name) for n in taken):
            raise ValueError(f"{name} is already registered in this case, or was before it was"
                             " retired or replaced")

    def retire(self, entry, record):
        old = next(h for h in self.holders if h.name == record["name"])
        new = record["replacement"]
        place = self.holders.index(old)
        self.holders[place:place + 1] = [Holder(new, old.kind, (*old.earlier, old.name))] if new else []
        if new:
            for exhibit in self.exhibits:
                exhibit.rename(old.name, new)
        self.retired.append(Retired(entry.sequence, old.name, new, record["why"], entry.actor,
                                    entry.timestamp))


# Characters that show nothing: joiners, fillers, variation selectors and format characters.
UNSEEN = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
                    "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e0fff]")


def _name_key(name):
    # Unseen characters go first: one can stand between a letter and its accent. Folding can split letters.
    name = UNSEEN.sub("", name)
    return " ".join(unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold()).split())


def same_name(a, b):
    """Capitals, spaces and how the same letters are stored do not matter. Everything else does."""
    return _name_key(a) == _name_key(b)


def name_now(name, state):
    """A name as it is written now, if it was replaced since."""
    for old in state.retired if state else ():
        if old.replacement and same_name(old.name, name):
            name = old.replacement
    return name


def _time(text, zone):
    """Stored text, or None for a time recorded as not known."""
    return None if text is None else datetime.strptime(text, TIME).replace(
        tzinfo=ZoneInfo(zone)).astimezone(timezone.utc)


def _collected(entry, details, corrects=None, why=""):
    return Event(entry.sequence, COLLECTED, _time(details["collected"], details["zone"]),
                 details["collected_by"], "", details["seal"], "", False, entry.actor,
                 entry.timestamp, corrects, why)


def read_exhibits(entries, folder):
    """The exhibits in a checked custody log, or None if there are none."""
    entries = [e for e in entries if e.action.startswith(EXHIBIT_PREFIX)]
    if not entries:
        return None
    state = State()

    def apply(entry, data):
        record = json.loads(data)
        if entry.action == HOLDER:
            state.holders.append(Holder(record["name"], record["kind"]))
            return
        if entry.action == RETIRE:
            state.retire(entry, record)
            return
        if entry.action == ADD:
            state.exhibits.append(Exhibit(entry.sequence, record["details"],
                                          [_collected(entry, record["details"])]))
            exhibit = state.exhibits[-1]
        else:
            exhibit = state.get(record["exhibit"])
        if entry.action == CORRECT:
            exhibit.details = record["details"]
            exhibit.events.append(_collected(entry, record["details"], record["corrects"],
                                             record["why"]))
        elif entry.action == EVENT:
            exhibit.events.append(Event(
                entry.sequence, record["kind"], _time(record["at"], exhibit.zone),
                record["giver"], record["receiver"], record["seal"], record["reason"],
                record["at_lab"], entry.actor, entry.timestamp, record["corrects"],
                record["why"], record.get("carrier", ""),  # older files have neither
                permission=record.get("permission", "")))
        elif entry.action == LIMIT:
            if record.get("of", LAB_LIMIT) == TRANSIT_LIMIT:  # older files have only the lab's
                exhibit.transit_hours = record["hours"]
            else:
                exhibit.limit_hours = record["hours"]
        elif entry.action == EXPLAIN:
            exhibit.explanations.append(Explanation(
                entry.sequence, record["kind"], tuple(record["events"]), record["flag_text"],
                record["text"], entry.actor, entry.timestamp,
                record.get("diary", "")))  # older files have no case diary reference
        elif entry.action == MARK:
            exhibit.marks.append(Mark(entry.sequence, record["on"], record["why"], entry.actor,
                                      entry.timestamp))
        elif entry.action == CONFIRM:
            exhibit.confirmations.append(Confirmation(
                entry.sequence, record["handover"], record["by"],
                _time(record["at"], exhibit.zone), entry.actor, entry.timestamp,
                record["corrects"], record["why"]))
        elif entry.action != ADD:
            raise ValueError("unknown exhibit entry")
        exhibit.seen = entry.sequence

    read_files(entries, folder, "exhibit", state.problems, apply)
    numbers = {e.id: e.number for e in state.exhibits}
    for exhibit in state.exhibits:  # older files do not have it
        exhibit.taken_from = numbers.get(exhibit.details.get("taken_from"), "")
    return state


def _checked_time(text, name):
    if text is None:
        return None
    try:
        return datetime.strptime(text, TIME).strftime(TIME)
    except ValueError:
        raise ValueError(f"{name}: give a date and time, or say that it is not known") from None


def _optional(value, name):
    return plain(value, name, MAX_NAME) if value.strip() else ""


def _details(given):
    if given["type"] not in TYPES:
        raise ValueError("choose an exhibit type from the list")
    if given["zone"] not in ZONES:
        raise ValueError("choose a time zone from the list")
    return {"number": plain(given["number"], "the exhibit number", MAX_NUMBER),
            "type": given["type"],
            "description": plain(given["description"], "the description", MAX_TEXT),
            "place": plain(given["place"], "where it was collected", MAX_NAME),
            "collected": _checked_time(given["collected"], "time collected"),
            "collected_by": plain(given["collected_by"], "who collected it", MAX_NAME),
            "packaging": plain(given["packaging"], "the packaging", MAX_NAME),
            "seal": _optional(given["seal"], "the seal number"), "zone": given["zone"],
            "taken_from": given.get("taken_from")}


class Exhibits(CaseRecord):
    def __init__(self, log):
        super().__init__(log, EXHIBITS / log.case_id)

    def read(self):
        return read_exhibits(self.log.entries(), self.folder)

    def _open(self, exhibit_id, seen):
        """(state, exhibit) if the record is sound and as it was on screen."""
        state = self.read() or State()
        if state.problems:
            raise ValueError("; ".join(state.problems))
        exhibit = next((e for e in state.exhibits if e.id == exhibit_id), None)
        if exhibit is None:
            raise ValueError("there is no such exhibit")
        if exhibit.seen != seen:
            raise ValueError("this exhibit has changed since it was shown; look at it again")
        return state, exhibit

    @staticmethod
    def _collector(state, details):
        details["collected_by"] = state.registered(
            details["collected_by"], "who collected it", (PERSON,))

    @staticmethod
    def _parent(state, details, own=None):
        """Refuse an exhibit that is not in the case, or that was itself taken from this one."""
        links = {e.id: e.details.get("taken_from") for e in state.exhibits}
        above = details["taken_from"]
        if above is not None and above not in links:
            raise ValueError("taken from: choose an exhibit from this case")
        while above is not None:
            if above == own:
                raise ValueError("taken from: an exhibit cannot come from itself")
            above = links[above]

    @staticmethod
    def _unused(state, number, but=None):
        if any(e.number.casefold() == number.casefold() and e.id != but for e in state.exhibits):
            raise ValueError(f"exhibit number {number} is already used in this case")

    def _ready(self, review):
        """The state, if something new can be put in the case that was on screen."""
        if self.log.case_id.lower() == KNOWLEDGE_LOG.lower():
            raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
        if review.problems and not review.empty:
            raise ValueError("nothing can be added while the case's checks fail")
        if review.data_label == OWN_EXPERIMENT:
            raise ValueError("exhibits are for simulated cases only")
        state = self.read() or State()
        if state.problems:
            raise ValueError("; ".join(state.problems))
        return state

    def register(self, review, name, kind, actor, simulated):
        """Add a person or place that can hold exhibits in this case."""
        if kind not in (PERSON, PLACE):
            raise ValueError("choose a person or a place")
        if not simulated:
            raise ValueError("confirm that this is a made-up name")
        name, actor = plain(name, "the name", MAX_NAME), plain(actor, "your name", MAX_NAME)
        with self._alone():
            self._ready(review).unused_name(name)
            self._keep(HOLDER, "holders", actor, {"simulated": True, "name": name, "kind": kind})

    def retire(self, name, replacement, actor, why, simulated):
        """Stop offering a name, and write a mistyped one the new way from now on.

        What was entered stays in the log. Two registered holders are never made one: that
        could remove a flag. A name still in use needs a replacement.
        """
        actor = plain(actor, "your name", MAX_NAME)
        why = plain(why, "why this name is retired", MAX_TEXT)
        if replacement.strip():
            replacement = plain(replacement, "the new name", MAX_NAME)
            if not simulated:
                raise ValueError("confirm that this is a made-up name")
        else:
            replacement = ""
        with self._alone():
            state = self.read() or State()
            if state.problems:
                raise ValueError("; ".join(state.problems))
            name = state.registered(name, "the name to retire")
            old = next(h for h in state.holders if h.name == name)
            if replacement == name:
                raise ValueError("the new name is the same as the old one")
            if replacement:
                state.unused_name(replacement, but=old)
                # Older entries can hold a typed name that was never registered.
                if not same_name(replacement, name) and any(
                        same_name(getattr(e, f), replacement)
                        for x in state.exhibits for e in x.events for f in WHO):
                    raise ValueError(f"{replacement} is already used in an entry, so it may be"
                                     " another holder")
            used = sorted(e.sequence for x in state.exhibits for e in x.current()
                          if any(same_name(getattr(e, f), name) for f in WHO))
            used += sorted(c.sequence for x in state.exhibits for e in x.handovers()
                           if (c := x.confirmation(e)) and same_name(c.by, name))
            used += self._used_in_lab(name)
            if used and not replacement:
                raise ValueError(
                    f"{name} is used in entry {', '.join(map(str, used))}. Give the right spelling as"
                    " the new name, or correct those entries first if another holder was meant")
            self._keep(RETIRE, "retired", actor, {
                "simulated": True, "name": name, "replacement": replacement, "why": why})

    def _used_in_lab(self, name):
        """The lab entries that name somebody. A name that worked on an exhibit stays that person."""
        from caselens import lab  # it needs this module first

        record = lab.read_lab(self.log.entries(), lab.LABS / self.log.case_id) or lab.State()
        if record.problems:
            raise ValueError("; ".join(record.problems))
        return [e.sequence for e in record.entries if e.data and same_name(e.data.get("by") or "", name)]

    def add(self, review, details, actor, simulated):
        """review: the checked case that was on screen."""
        if not simulated:
            raise ValueError("confirm that this is a made-up, simulated exhibit")
        details, actor = _details(details), plain(actor, "your name", MAX_NAME)
        with self._alone():
            state = self._ready(review)
            self._collector(state, details)
            self._parent(state, details)
            self._unused(state, details["number"])
            self._keep(ADD, "added", actor, {"simulated": True, "details": details})

    def correct(self, exhibit_id, details, actor, why, seen):
        """Correct an exhibit's details, which are also its collected event."""
        details, actor = _details(details), plain(actor, "your name", MAX_NAME)
        why = plain(why, "why this is corrected", MAX_TEXT)
        with self._alone():
            state, exhibit = self._open(exhibit_id, seen)
            self._collector(state, details)
            self._parent(state, details, exhibit_id)
            self._unused(state, details["number"], exhibit_id)
            if details["zone"] != exhibit.zone:
                raise ValueError("the time zone of an exhibit cannot be changed")
            latest = next(e for e in exhibit.current() if e.kind == COLLECTED)
            self._keep(CORRECT, "corrected", actor, {
                "exhibit": exhibit_id, "details": details, "corrects": latest.sequence,
                "why": why})

    def record(self, exhibit_id, event, actor, seen, corrects=None, why=""):
        """Record an event. corrects: the entry it replaces, if it is a correction."""
        kind, actor = event["kind"], plain(actor, "your name", MAX_NAME)
        if kind == MISTAKE:
            if corrects is None:
                raise ValueError("only a correction can say that an event was entered in error")
            event = dict(kind=kind, at=None, giver="", receiver="", seal="", reason="",
                         at_lab=False, carrier="", permission="")
        elif kind not in (*KINDS, HELD):
            raise ValueError("choose an event from the list")
        else:
            reason, permission = event["reason"], event.get("permission", "")
            if permission.strip() and kind not in PERMITTED:
                raise ValueError("the court permission reference is only for opening and resealing")
            event = {
                "kind": kind, "at": _checked_time(event["at"], "time of the event"),
                "giver": plain(event["giver"], "from (who had it)", MAX_NAME),
                "receiver": plain(event["receiver"], "to (who took it)", MAX_NAME)
                if kind in TRANSFERS else "",
                "seal": _optional(event["seal"], "the seal number"),
                "reason": plain(reason, "the reason", MAX_TEXT)
                if reason.strip() or kind in NEED_REASON else "",
                "at_lab": bool(event["at_lab"]) and kind == RECEIVED,
                "carrier": _optional(event.get("carrier", ""), "the carrier")
                if kind == HANDED_OVER else "",
                "permission": _optional(permission, "the court permission reference")}
        if corrects is not None:
            why = plain(why, "why this is corrected", MAX_TEXT)
        with self._alone():
            state, exhibit = self._open(exhibit_id, seen)
            if kind == HELD and not exhibit.dna:
                raise ValueError(f"only an exhibit marked for DNA examination can be {HELD}")
            for role, what in (("giver", "from (who had it)"), ("receiver", "to (who took it)")):
                if event[role]:
                    event[role] = state.registered(event[role], what)
            if event["carrier"]:
                event["carrier"] = state.registered(event["carrier"], "the carrier", (PERSON,))
                if event["carrier"] in (event["giver"], event["receiver"]):
                    raise ValueError("the carrier must be somebody other than from and to; leave"
                                     " it empty if one hands it to the other directly")
            if corrects is not None and corrects not in {
                    e.sequence for e in exhibit.current() if e.kind != COLLECTED}:
                raise ValueError(f"entry {corrects} cannot be corrected here")
            self._keep(EVENT, "events", actor, {
                "exhibit": exhibit_id, **event, "corrects": corrects,
                "why": why if corrects is not None else ""})

    def confirm(self, exhibit_id, handover, by, at, actor, seen, why=""):
        """Record who confirmed that a handover arrived. It is a typed name, not proof.

        handover: its entry. A second one corrects the first, and by="" only takes it back.
        """
        actor = plain(actor, "your name", MAX_NAME)
        at = _checked_time(at, "time of the confirmation") if by else None
        with self._alone():
            state, exhibit = self._open(exhibit_id, seen)
            event = next((e for e in exhibit.handovers() if e.sequence == handover), None)
            if event is None:
                raise ValueError("choose a handover that counts now")
            before = exhibit.confirmation(event)
            if by or not before:
                by = state.registered(by, "who confirmed it", (PERSON,))
                if any(h.kind == PERSON and same_name(h.name, event.receiver)
                       for h in state.holders) and not same_name(by, event.receiver):
                    raise ValueError(f"who confirmed it: {event.receiver} is the receiver, so only"
                                     f" {event.receiver} can confirm")
            self._keep(CONFIRM, "confirmations", actor, {
                "exhibit": exhibit_id, "handover": handover, "by": by, "at": at,
                "corrects": before.sequence if before else None,
                "why": plain(why, "why this is corrected", MAX_TEXT) if before else ""})

    def mark_dna(self, exhibit_id, on, why, actor, seen):
        """Mark an exhibit for DNA examination, or take that back."""
        actor = plain(actor, "your name", MAX_NAME)
        why = plain(why, "why it is marked" if on else "why the mark is taken back", MAX_TEXT)
        with self._alone():
            exhibit = self._open(exhibit_id, seen)[1]
            if exhibit.dna == on:
                raise ValueError(f"this exhibit is already {'' if on else 'not '}marked")
            if not on and exhibit.held:
                raise ValueError("why the mark is taken back: it is still held pending trial or"
                                 f" appeal, so correct entry {exhibit.held.sequence} first")
            self._keep(MARK, "marks", actor, {"exhibit": exhibit_id, "on": on, "why": why})

    def explain(self, exhibit_id, flag, text, actor, seen, diary=""):
        """Record an explanation of a flag. The flag stays.

        diary: where the case diary gives the reason. Only the 48-hour flag asks for it.
        """
        from caselens.custodychecks import DNA_LATE, check  # it needs this module first

        text, actor = plain(text, "the explanation", MAX_TEXT), plain(actor, "your name", MAX_NAME)
        diary = _optional(diary, "the case diary reference")
        if diary and flag.kind != DNA_LATE:
            raise ValueError("the case diary reference is only for the 48-hour flag")
        with self._alone():
            exhibit = self._open(exhibit_id, seen)[1]
            if flag not in check(exhibit):
                raise ValueError("there is no such flag on this exhibit")
            self._keep(EXPLAIN, "explanations", actor, {
                "exhibit": exhibit_id, "kind": flag.kind, "events": flag.events,
                "flag_text": flag.text, "text": text, "diary": diary})

    def set_limit(self, exhibit_id, hours, actor, reason, seen, of=LAB_LIMIT):
        """The longest time to the lab, or in transit, in hours. None: do not check."""
        if of not in (LAB_LIMIT, TRANSIT_LIMIT):
            raise ValueError("choose which limit this is")
        if hours is not None and not (math.isfinite(hours) and hours > 0):
            raise ValueError("the limit must be a number of hours above 0")
        actor, reason = plain(actor, "your name", MAX_NAME), plain(reason, "the reason", MAX_TEXT)
        with self._alone():
            self._open(exhibit_id, seen)
            self._keep(LIMIT, "limits", actor,
                       {"exhibit": exhibit_id, "of": of, "hours": hours, "reason": reason})
