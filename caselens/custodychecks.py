"""Fixed rules that look for gaps in the recorded custody of one exhibit. No AI.

A flag says that the record is incomplete or does not agree with itself, names
the entries behind it, and asks for an explanation. It gives no cause: a missing
note and a missing exhibit look the same in a record.

Events are taken in the order of their recorded times. An event whose time is not
known is taken where it was entered, and no length of time is worked out from it.
A handover entered after its receipt, with the same time, is taken first; see _handover_first.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from caselens.exhibits import (COLLECTED, DISPOSED, HANDED_OVER, HELD, OPENED, PERMITTED, RECEIVED, RESEALED,
                               RETURNED, SEAL_CHECKED, SEALED, same_name as _same)
from caselens.localtime import local

HOLDER = "Time with no recorded holder"
TRANSIT = "Transit not confirmed, or over the limit"
SEAL = "Seal number missing or different"
RECEIPT = "Handover and receipt do not match"
ORDER = "Events out of order"
LATE = "Late arrival at the lab"
DNA_LATE = "More than 48 hours from collection to the FSL"
HELD_OPEN = "Opened or resealed while held, with no court permission reference"
UNTIMED = "Time not recorded"
CHECKS = (HOLDER, TRANSIT, SEAL, RECEIPT, ORDER, LATE, DNA_LATE, HELD_OPEN, UNTIMED)
MEANING = ("A flag means that the record is incomplete or does not agree with itself. It does not"
           " say why, and it says nothing about any person.")
NOT_RECORDED = "not recorded"
# Kattavellai @ Devakar v State of Tamil Nadu. The only limit that CaseLens brings itself.
JUDGMENT = "2025 INSC 845"
JUDGMENT_DAY = datetime(2025, 7, 15, tzinfo=ZoneInfo("Asia/Kolkata"))
FSL_LIMIT = timedelta(hours=48)
NOT_COMPLIANCE = ("This looks only at what was recorded. It is not a check of legal compliance.")
NOT_THE_DIARY = ("A typed explanation here is not the case diary, and CaseLens cannot look in the"
                 " case diary.")
CONFIRMATION = ("A receiver confirmation is a typed name and a time. It is not proof of who confirmed,"
                " and a missing one is not a flag.")


@dataclass(frozen=True)
class Flag:
    kind: str
    events: tuple  # custody log entries behind it, in order
    text: str
    ask: str


def _same_seal(a, b):
    return "".join(a.split()).casefold() == "".join(b.split()).casefold()


def length(delta):
    minutes = int(delta.total_seconds() // 60)
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    return " ".join(f"{n} {unit}" for n, unit in ((days, "d"), (hours, "h"), (minutes, "min"))
                    if n) or "0 min"


def in_order(events):
    """The collection, then the rest by time, and by entry where times are equal.

    One exception where they are equal: a handover comes before its own receipt.
    """
    keyed, last = [], None
    for place, event in enumerate(events):
        last = event.at or last
        keyed.append((last, place, event))
    first = [e for e in events if e.kind == COLLECTED]
    # Only events entered before any known time have no key; they stay in front.
    rest = sorted((k for k in keyed if k[2].kind != COLLECTED),
                  key=lambda k: (k[0] is not None, k[0].timestamp() if k[0] else 0, k[1]))
    return _handover_first(first + [k[2] for k in rest])


def _handover_first(events):
    """Take a handover before the receipt just in front of it, if only the order of typing differs.

    That needs the same known time, the same two people and the same recorded seal, and that the
    receipt belongs to no other handover. In every other case the order stays, and so do its flags.
    """
    events, pairs = list(events), _pairs(events)
    for i, (r, h) in enumerate(zip(events, events[1:])):
        if (r.kind == RECEIVED and h.kind == HANDED_OVER and pairs.get(h.sequence) is r
                and r.at and r.at == h.at and _same(r.giver, h.giver) and _same(r.receiver, h.receiver)
                and r.seal and h.seal and _same_seal(r.seal, h.seal)):
            events[i:i + 2] = h, r
    return events


def _confirms(receipt, handover):
    """The named recipient gives the receipt, for an exhibit from the giver or the carrier."""
    return _same(receipt.receiver, handover.receiver) and (
        _same(receipt.giver, handover.giver)
        or bool(handover.carrier) and _same(receipt.giver, handover.carrier))


def _pairs(events):
    """Match each handover to its receipt. Return {handover entry: receipt} by entry number."""
    place = {e.sequence: i for i, e in enumerate(events)}
    handovers = [e for e in events if e.kind == HANDED_OVER]
    receipts = [e for e in events if e.kind == RECEIVED]
    pairs, used = {}, set()

    def take(handover, choices):
        for receipt in choices:
            if receipt.sequence not in used:
                used.add(receipt.sequence)
                pairs[handover.sequence] = receipt
                return

    def between(low, high):
        return [r for r in receipts if low < place[r.sequence] < high]

    for i, h in enumerate(handovers):  # the same two people
        def same(other):
            return _same(h.giver, other.giver) and _same(h.receiver, other.receiver)
        before = [place[x.sequence] for x in handovers[:i] if same(x)]
        after = [place[x.sequence] for x in handovers[i + 1:] if same(x)]
        here = place[h.sequence]
        take(h, [r for r in between(here, min(after, default=len(events))) if same(r)]
             + [r for r in reversed(between(max(before, default=-1), here)) if same(r)])
    for only_confirmed in (True, False):  # then from the carrier, then the next one at all
        for i, h in enumerate(handovers):
            if h.sequence not in pairs:
                after = handovers[i + 1] if i + 1 < len(handovers) else None
                take(h, [r for r in between(
                    place[h.sequence], place[after.sequence] if after else len(events))
                    if _confirms(r, h) or not only_confirmed])
    return pairs


class _Checker:
    def __init__(self, exhibit):
        self.exhibit, self.flags = exhibit, []
        self.events = in_order(exhibit.current())
        self.pairs = _pairs(self.events)
        self.handover = {r.sequence: e for e in self.events
                         if (r := self.pairs.get(e.sequence))}

    def flag(self, kind, events, text, ask):
        self.flags.append(Flag(kind, tuple(sorted({e.sequence for e in events})), text, ask))

    def when(self, event):
        return f"{local(event.at, self.exhibit.zone)} {self.exhibit.zone}"

    def times(self):
        for e in self.events:
            if e.at is None:
                self.flag(UNTIMED, [e], f"The time of '{e.kind}' is recorded as not known, so"
                          " gaps and order around it cannot be fully checked.",
                          "Is there another record of when this happened?")

    def order(self):
        first = self.events[0]
        end = None
        for e in self.events[1:]:
            if e.at and first.at and e.at < first.at:
                self.flag(ORDER, [first, e], f"'{e.kind}' has an earlier time ({self.when(e)})"
                          f" than the collection ({self.when(first)}).",
                          "Which time is right, and where does it come from?")
            if end:
                self.flag(ORDER, [end, e], f"'{e.kind}' comes after the exhibit was {end.kind}.",
                          "Was the exhibit still held after that, or is a time wrong?")
            elif e.kind in (RETURNED, DISPOSED):
                end = e
        for h in self.events:
            r = self.pairs.get(h.sequence)
            if r and h.at and r.at and r.at < h.at:
                self.flag(ORDER, [h, r], f"The receipt ({self.when(r)}) has an earlier time than"
                          f" the handover ({self.when(h)}).",
                          "Which time is right, and where does it come from?")

    def receipts(self):
        for e in self.events:
            if e.kind == HANDED_OVER:
                r = self.pairs.get(e.sequence)
                if r is None:
                    self.flag(RECEIPT, [e], f"The handover from {e.giver} to {e.receiver} has no"
                              " receipt recorded.",
                              f"Did {e.receiver} receive the exhibit, and is there a record of it?")
                elif not _confirms(r, e):
                    self.flag(RECEIPT, [e, r], f"The handover is from {e.giver} to {e.receiver},"
                              f" but the next receipt is from {r.giver} to {r.receiver}.",
                              "Do both entries describe the same handover?")
            elif e.kind == RECEIVED and e.sequence not in self.handover:
                self.flag(RECEIPT, [e], f"{e.receiver} received the exhibit from {e.giver}, but no"
                          " matching handover is recorded.", "Is there a record of the handover?")

    def _gap(self, a, b, what):
        """A flag for the time from a to b."""
        if a.at and b.at and b.at > a.at:
            span = f" from {self.when(a)} to {self.when(b)} ({length(b.at - a.at)})"
        else:
            span = f" between entries {a.sequence} and {b.sequence}"
        self.flag(HOLDER, [a, b], f"No holder is recorded{span}{what}.",
                  "Who had the exhibit in that time, and where was it kept?")

    def holder(self):
        """Follow the exhibit from person to person. Return who has it at the end, or None.

        A named carrier has it between the handover and the receipt; see transit().
        """
        last = self.events[0]
        holder = last.giver
        for e in self.events[1:]:
            pair = self.pairs.get(e.sequence) or self.handover.get(e.sequence)
            if e.kind == HANDED_OVER and pair and pair.at and e.at and pair.at < e.at:
                continue  # its receipt was already followed; the order is flagged
            released = last if last.kind == HANDED_OVER and holder is None else None
            if e.kind == RECEIVED:
                h = self.handover.get(e.sequence)
                if h and h.carrier:
                    pass  # transit() looks at this trip
                elif h and h.at and e.at and e.at > h.at:
                    self._gap(h, e, ", between the handover and the receipt")
                elif not h and released:
                    self._gap(released, e, ", after a handover without a receipt")
                elif holder and not _same(holder, e.giver):
                    self._moved(last, holder, e)
                holder = e.receiver
            else:
                if holder is None:
                    self._gap(released or last, e, f", and then {e.giver} had it")
                elif not _same(holder, e.giver):
                    self._moved(last, holder, e)
                holder = (e.carrier or None) if e.kind == HANDED_OVER else {
                    DISPOSED: None, RETURNED: e.receiver}.get(e.kind, e.giver)
            last = e
            if e.kind in (RETURNED, DISPOSED):
                break  # anything later is flagged as out of order
        return holder

    def _moved(self, last, holder, e):
        self.flag(HOLDER, [last, e], f"{holder} had the exhibit at entry {last.sequence} and"
                  f" {e.giver} had it at entry {e.sequence}, with no handover recorded between"
                  " them.", f"How did it pass from {holder} to {e.giver}, and when?")

    def seals(self):
        setter = self.events[0]
        closed, number = bool(setter.seal), setter.seal

        def compare(e):
            if not e.seal:
                self.flag(SEAL, [e], f"No seal number is recorded for '{e.kind}'"
                          + (f". The last one recorded is {number} (entry {setter.sequence})."
                             if number else "."), "What was the seal number?")
            elif number and not _same_seal(e.seal, number):
                self.flag(SEAL, [setter, e], f"Entry {setter.sequence} records seal {number}, and"
                          f" '{e.kind}' records seal {e.seal}.",
                          "Was the seal changed or misread, and is there a record of it?")

        for e in self.events[1:]:
            if e.kind in (SEALED, RESEALED):
                if closed:
                    self.flag(ORDER, [setter, e], f"'{e.kind}' is recorded while the exhibit was"
                              " already sealed, with no opening between them.",
                              "Was it opened in between, or is an entry missing?")
                elif e.kind == RESEALED and setter.kind != OPENED:
                    self.flag(ORDER, [e], "'resealed' is recorded, but no opening before it.",
                              "Is an earlier entry missing?")
                if not e.seal:
                    self.flag(SEAL, [e], f"No seal number is recorded for '{e.kind}'.",
                              "What was the seal number?")
                closed, number, setter = True, e.seal, e
            elif e.kind in (OPENED, SEAL_CHECKED):
                if closed:
                    compare(e)
                else:
                    self.flag(ORDER, [e], f"'{e.kind}' is recorded, but the exhibit has no"
                              " recorded seal at that time.",
                              "When was it sealed, and with which number?")
                if e.kind == OPENED:
                    closed, number, setter = False, "", e
            elif e.kind in (HANDED_OVER, RECEIVED):
                if closed:
                    compare(e)
                elif e.seal:
                    self.flag(SEAL, [setter, e], f"'{e.kind}' records seal {e.seal}, but no"
                              " sealing with that number is recorded before it.",
                              "When was it sealed, and by whom?")
                else:
                    self.flag(SEAL, [e], f"'{e.kind}' is recorded with no seal.",
                              "Was the exhibit sealed when it changed hands?")
            elif e.seal and closed:
                compare(e)

    def trips(self):
        """(handover, receipt or None) for each handover with a named carrier."""
        return [(e, self.pairs.get(e.sequence)) for e in self.events if e.carrier]

    def transit(self):
        """Runs after seals(), whose flags decide whether the seal matches."""
        limit = self.exhibit.transit_hours
        unsure = {n for f in self.flags if f.kind == SEAL for n in f.events}
        for h, r in self.trips():
            if not (r and h.at and r.at and r.at > h.at):
                continue  # no receipt, an unknown time or a wrong order has its own flag
            taken, why = r.at - h.at, []
            if not _confirms(r, h):
                why.append(f"the receipt is not from {h.giver} or {h.carrier} to {h.receiver}")
            if {h.sequence, r.sequence} & unsure or not _same_seal(h.seal, r.seal):
                why.append("the seal numbers do not match the record")
            if limit is not None and taken.total_seconds() > limit * 3600:
                why.append(f"the limit set for this exhibit is {limit:g} h")
            if why:
                self.flag(TRANSIT, [h, r], f"{h.carrier} is named as the carrier from"
                          f" {self.when(h)} to {self.when(r)} ({length(taken)}), but"
                          f" {', and '.join(why)}.",
                          "What happened on the way, and is there a record of it?")

    def late(self):
        limit, first = self.exhibit.limit_hours, self.events[0]
        arrival = next((e for e in self.events if e.at_lab), None)
        if limit is None or arrival is None or not (arrival.at and first.at):
            return
        taken = arrival.at - first.at
        if taken.total_seconds() > limit * 3600:
            self.flag(LATE, [first, arrival], f"It reached the lab {length(taken)} after it was"
                      f" collected. The limit set for this exhibit is {limit:g} h.",
                      "Why did it take longer than the limit, and how was it stored?")


    def dna_late(self):
        if covered(self.exhibit) and (taken := to_fsl(self.exhibit)) and taken[1] > FSL_LIMIT:
            self.flag(DNA_LATE, [self.events[0], taken[0]], "This exhibit is marked for DNA"
                      f" examination, and it reached the FSL {length(taken[1])} after it was"
                      f" collected. {JUDGMENT}, paragraph 44, direction 2, gives 48 hours.",
                      "What reason does the case diary give, and what is its reference?")

    def held_open(self):
        """Only what comes after the mark, so earlier lab work is never flagged."""
        mark = next((e for e in self.events if e.kind == HELD), None)
        if not (mark and covered(self.exhibit)):
            return
        for e in self.events[self.events.index(mark) + 1:]:
            if e.kind in PERMITTED and not e.permission:
                self.flag(HELD_OPEN, [mark, e], f"'{e.kind}' is recorded after the exhibit was marked"
                          f" as {HELD}, with no court permission reference. {JUDGMENT}, paragraph 44,"
                          " direction 3, asks for the Trial Court's authorisation.",
                          "Is there a court permission for this, and what is its reference?")


def covered(exhibit):
    """Whether the court directions are applied. None: the collection time is not known."""
    at = in_order(exhibit.current())[0].at
    return exhibit.dna and (None if at is None else at >= JUDGMENT_DAY)


def to_fsl(exhibit):
    """(first arrival at the FSL, time from collection), or None if it cannot be worked out."""
    events = in_order(exhibit.current())
    arrival = next((e for e in events if e.at_lab), None)
    if not (arrival and arrival.at and events[0].at) or arrival.at < events[0].at:
        return None
    return arrival, arrival.at - events[0].at


def diary(exhibit, flag):
    """The case diary references given for a 48-hour flag, in words. None for other flags."""
    if flag.kind != DNA_LATE:
        return None
    return "; ".join(e.diary for e in exhibit.explained(flag) if e.diary) or NOT_RECORDED


def _fsl_note(exhibit):
    if not any(e.at_lab for e in exhibit.current()):
        return "No arrival at the FSL is recorded, so the 48 hours cannot be checked yet."
    taken = to_fsl(exhibit)
    if taken is None:
        return "The 48 hours to the FSL cannot be checked from the recorded times."
    return f"It reached the FSL {length(taken[1])} after collection, " + (
        "which is more than 48 hours. See the flag." if taken[1] > FSL_LIMIT
        else "within 48 hours.")


def _held_note(exhibit):
    if not exhibit.held:
        return f"Not marked as {HELD}, so opening and resealing need no court permission reference."
    return (f"{HELD.capitalize()}, entry {exhibit.held.sequence}. Opening or resealing after that needs"
            " a court permission reference. CaseLens does not check the permission itself.")


def court_notes(exhibit):
    """What the checks from court directions did, so that silence is not read as "in order"."""
    if not exhibit.dna:
        return ["This exhibit is not marked for DNA examination, so the 48-hour check is not run."
                ] if exhibit.type == "blood swab" else []
    mark, applies = exhibit.marks[-1], covered(exhibit)
    notes = [f"Marked for DNA examination by {mark.actor}, entry {mark.sequence}: {mark.why}"]
    if applies:
        notes += [_fsl_note(exhibit), _held_note(exhibit)]
    elif applies is None:
        notes.append(f"The checks from {JUDGMENT} cannot be checked, because the collection time is"
                     " not known.")
    else:
        notes.append(f"Collected before 15 July 2025, the date of the judgment ({JUDGMENT}) that"
                     " these checks come from. Its directions are for cases after it, so the checks"
                     " are not applied and raise no flag.")
    return [*notes, f"Source: {JUDGMENT}, paragraph 44. {NOT_COMPLIANCE}"]


def check(exhibit):
    """Every flag for one exhibit, grouped in the order of CHECKS."""
    checker = _Checker(exhibit)
    for rule in (checker.holder, checker.seals, checker.transit, checker.receipts, checker.order, checker.late,
                 checker.dna_late, checker.held_open, checker.times):
        rule()
    return sorted(checker.flags, key=lambda f: (CHECKS.index(f.kind), f.events))


def holder_now(exhibit):
    """Who has it, going by the record."""
    last = in_order(exhibit.current())[-1]
    if last.kind == DISPOSED:
        return "disposed of"
    if last.carrier:
        return f"{last.carrier}, on the way to {last.receiver}"
    return _Checker(exhibit).holder() or NOT_RECORDED


def transit_notes(exhibit):
    """One line for each trip with a named carrier, flagged or not."""
    checker, limit, notes = _Checker(exhibit), exhibit.transit_hours, []
    checker.seals()
    checker.transit()
    flagged = {f.events for f in checker.flags if f.kind == TRANSIT}
    for h, r in checker.trips():
        entries = f"Entry {h.sequence}" if r is None else f"Entries {h.sequence} and {r.sequence}"
        line = f"{entries}: {h.carrier} named as carrier from {h.giver} to {h.receiver}. "
        if r is None:
            line += "No receipt is recorded."
        elif not (h.at and r.at) or r.at < h.at:
            line += "The time in transit cannot be worked out from the recorded times."
        else:
            line += f"Time in transit: {length(r.at - h.at)}. "
            if tuple(sorted((h.sequence, r.sequence))) in flagged:
                line += "See the flag."
            elif limit is None:
                line += "No transit limit is set, so the time is not checked."
            else:
                line += f"This is within the limit of {limit:g} h set for this exhibit."
        notes.append(line)
    return notes


def confirmed(exhibit, handover):
    """Who confirmed a handover, in words. A missing one is shown, and is not a flag."""
    found = exhibit.confirmation(handover)
    if found is None:
        return f"Receiver confirmation: {NOT_RECORDED}"
    when = (f"{local(found.at, exhibit.zone).removesuffix(':00')} {exhibit.zone}" if found.at
            else "time not known")
    return f"Receiver confirmation: {found.name}, {when} (entry {found.sequence})"


def late_note(exhibit):
    """What the lab limit check did, so that silence is not read as "in time"."""
    if exhibit.limit_hours is None:
        return "No lab limit is set, so late arrival is not checked."
    arrival = next((e for e in exhibit.current() if e.at_lab), None)
    if arrival is None:
        return f"Lab limit: {exhibit.limit_hours:g} h. No arrival at the lab is recorded yet."
    if not arrival.at or not in_order(exhibit.current())[0].at:
        return (f"Lab limit: {exhibit.limit_hours:g} h. It cannot be checked, because a time is"
                " not known.")
    return f"Lab limit: {exhibit.limit_hours:g} h from collection, as set for this exhibit."
