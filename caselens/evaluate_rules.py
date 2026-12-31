"""Evaluation of the custody flags, court rules, release gates and video facts, on SIMULATED cases.

    python -m caselens.evaluate_rules --seeds 100 --video-seeds 20

Each case is made clean, and then one fault is planted in it. What should be found comes from what was
planted, never from the code being tested. Some faults are planted that these rules cannot see, and some
clean cases look unusual, so that misses and false alarms are counted too. Nothing is stored in a database.
"""

import argparse
import random
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from caselens import compare, custodychecks as checks, forms, lab, videofacts
from caselens.exhibits import (COLLECTED, HANDED_OVER, HELD, OPENED, RECEIVED, RESEALED, RETURNED,
                               SEAL_CHECKED, Event, Exhibit, Mark, State as ExhibitState)
from caselens.videowriter import avi_bytes, mov_bytes

ROOT = Path(__file__).resolve().parent.parent
WHO_WROTE = ("The same person wrote these rules, the generator that plants the faults and the tests. This shows"
             " that the code follows its own rules on made-up cases. It is not accuracy on real records.")
OFFICER, STORE, DRIVER, DESK, OTHER = "Officer A", "Store desk", "Driver D", "Lab desk", "Clerk S"
EXAMINER, SECOND, REVIEWER = "Analyst L", "Examiner M", "Reviewer R"
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


@dataclass
class Row:
    """One kind of planted fault, or of clean case, over all seeds."""
    name: str
    tried: int = 0
    found: int = 0  # for a fault: the planted one was found. For a clean case: something was flagged
    also: Counter = field(default_factory=Counter)  # other things that were flagged


@dataclass
class Part:
    title: str
    faults: list
    unseen: list  # faults that the rules cannot see: every one should be a miss
    clean: list


# Custody

@dataclass
class Step:
    """An event before it has an entry number."""
    kind: str
    at: datetime | None
    giver: str
    receiver: str = ""
    seal: str = ""
    at_lab: bool = False
    carrier: str = ""
    permission: str = ""


def _seal(rng):
    return f"S-{rng.randint(1000, 9999)}"


def _written(rng, text):
    """The same seal number or name as somebody else might write it."""
    return rng.choice((text, text.upper(), text.lower(), f" {text}"))


def history(rng, to_lab=None, start=None):
    """A complete chain: collected, to the store, by a carrier to the lab, opened, resealed and back."""
    at = start or datetime(2026, rng.randint(1, 11), rng.randint(1, 28), rng.randint(6, 20),
                           rng.randint(0, 59), tzinfo=timezone.utc)
    seal, steps = _seal(rng), []

    def add(kind, wait, giver, receiver="", **more):
        nonlocal at
        at += wait
        steps.append(Step(kind, at, giver, receiver, more.pop("seal", None) or _written(rng, seal), **more))

    def wait(low, high):
        return MINUTE * rng.randint(low, high)

    add(COLLECTED, timedelta(0), OFFICER, seal=seal)
    first = at
    add(HANDED_OVER, wait(20, 300), OFFICER, STORE)
    add(RECEIVED, timedelta(0), rng.choice((OFFICER, OFFICER.upper())), STORE)
    if rng.random() < .5:
        add(SEAL_CHECKED, wait(5, 60), STORE)
    trip = wait(20, 110)
    at = first + (to_lab or HOUR * rng.randint(8, 40)) - trip
    add(HANDED_OVER, timedelta(0), STORE, DESK, carrier=DRIVER)
    add(RECEIVED, trip, rng.choice((STORE, DRIVER)), DESK, at_lab=True)
    add(SEAL_CHECKED, wait(5, 60), DESK)
    for _ in range(rng.randint(1, 2)):
        add(OPENED, wait(30, 600), DESK)
        seal = _seal(rng)
        add(RESEALED, wait(30, 300), DESK, seal=seal)
    add(HANDED_OVER, wait(600, 3000), DESK, STORE)
    add(RECEIVED, timedelta(0), DESK, STORE)
    if rng.random() < .5:
        add(RETURNED, wait(600, 9000), STORE, "Owner O")
    return steps


def exhibit(steps, **options):
    """An exhibit as the checks get it. Also the entry number of each step, by its id()."""
    numbers = {id(s): n for n, s in enumerate(steps, 10)}
    made = Exhibit(10, {"number": "EX-1", "type": "blood swab", "zone": "Asia/Kolkata"}, [
        Event(numbers[id(s)], s.kind, s.at, s.giver, s.receiver, s.seal, "", s.at_lab, "simulated", NOW,
              carrier=s.carrier, permission=s.permission) for s in steps], **options)
    return made, numbers


def _nth(steps, kind, rng):
    return rng.choice([s for s in steps if s.kind == kind])


def _receipt_missing(steps, rng):
    receipt = _nth(steps, RECEIVED, rng)
    steps.remove(receipt)
    # The one that is left without its receipt is the handover before it.
    return [max((s for s in steps if s.kind == HANDED_OVER and s.at <= receipt.at), key=lambda s: s.at)]


def _handover_missing(steps, rng):
    receipt = _nth(steps, RECEIVED, rng)
    steps.remove(max((s for s in steps if s.kind == HANDED_OVER and s.at <= receipt.at), key=lambda s: s.at))
    return [receipt]


def _late_receipt(steps, rng):
    """Time between a handover and its receipt, with nobody named as the carrier."""
    receipt = next(s for s in steps if s.kind == RECEIVED)
    wait = MINUTE * rng.randint(1, 600)
    for s in steps[steps.index(receipt):]:
        s.at += wait
    return [receipt]


def _unrecorded_holder(steps, rng):
    step = _nth(steps, SEAL_CHECKED, rng)
    step.giver = OTHER
    return [step]


def _seal_missing(steps, rng):
    step = _nth(steps, rng.choice((HANDED_OVER, RECEIVED, OPENED, SEAL_CHECKED)), rng)
    step.seal = ""
    return [step]


def _seal_differs(steps, rng):
    step = _nth(steps, rng.choice((HANDED_OVER, RECEIVED, OPENED, SEAL_CHECKED)), rng)
    old = step.seal.strip()
    step.seal = old[:-1] + str((int(old[-1]) + rng.randint(1, 9)) % 10)  # one digit
    return [step]


def _receipt_first(steps, rng):
    receipt = next(s for s in steps if s.kind == RECEIVED)
    receipt.at -= MINUTE * rng.randint(1, 15)
    return [receipt]


def _opening_missing(steps, rng):
    opened = _nth(steps, OPENED, rng)
    resealed = steps[steps.index(opened) + 1]
    steps.remove(opened)
    return [resealed]


def _after_return(steps, rng):
    if steps[-1].kind != RETURNED:
        steps.append(Step(RETURNED, steps[-1].at + HOUR, STORE, "Owner O", steps[-1].seal))
    steps.append(Step(SEAL_CHECKED, steps[-1].at + MINUTE * rng.randint(1, 900), STORE, "", steps[-1].seal))
    return [steps[-1]]


def _time_unknown(steps, rng):
    step = _nth(steps, rng.choice((HANDED_OVER, RECEIVED, OPENED, SEAL_CHECKED)), rng)
    step.at = None
    return [step]


def _wrong_receiver(steps, rng):
    receipt = _nth(steps, RECEIVED, rng)
    receipt.receiver = OTHER
    return [receipt]


def _nothing(steps, rng):
    return []


def _long_trip(steps, rng):
    return [s for s in steps if s.at_lab]


def _trip_not_recorded(steps, rng):
    """Taken away and brought back, and nobody wrote it down. Nothing in the record shows it."""
    return [steps[0]]


def _opening_not_recorded(steps, rng):
    """Opened and closed again under the same seal number, and nobody wrote it down."""
    return [steps[0]]


def _wrong_pair(steps, rng):
    """The handover and its receipt carry the same wrong time."""
    receipt = [s for s in steps if s.kind == RECEIVED][-1]
    handover = steps[steps.index(receipt) - 1]
    handover.at += MINUTE
    receipt.at = handover.at
    return [handover]


CUSTODY = {  # name: (what plants it, the flag it should raise, the options of the exhibit)
    "receipt not recorded": (_receipt_missing, checks.RECEIPT, {}),
    "handover not recorded": (_handover_missing, checks.RECEIPT, {}),
    "receipt by another person": (_wrong_receiver, checks.RECEIPT, {}),
    "time between handover and receipt, no carrier": (_late_receipt, checks.HOLDER, {}),
    "held by somebody it was never handed to": (_unrecorded_holder, checks.HOLDER, {}),
    "seal number not recorded": (_seal_missing, checks.SEAL, {}),
    "one digit of a seal number differs": (_seal_differs, checks.SEAL, {}),
    "receipt before its handover": (_receipt_first, checks.ORDER, {}),
    "resealed, but no opening recorded": (_opening_missing, checks.ORDER, {}),
    "an event after the exhibit was returned": (_after_return, checks.ORDER, {}),
    "a time not known": (_time_unknown, checks.UNTIMED, {}),
    "transit over the limit that was set": (_long_trip, checks.TRANSIT, {"transit_hours": .25}),
    "at the lab after the limit that was set": (_long_trip, checks.LATE, {"limit_hours": 7}),
}
UNSEEN_CUSTODY = {"taken away and back, nothing recorded": _trip_not_recorded,
                  "opened and closed under the same seal, not recorded": _opening_not_recorded,
                  "a handover and its receipt with the same wrong time": _wrong_pair}


def _entered_late(steps, rng):
    """Every event is there, but one was entered after the others. Its time puts it in its place."""
    step = rng.choice(steps[1:])
    steps.remove(step)
    steps.append(step)


CLEAN_CUSTODY = {
    "complete, no limits set": (_nothing, {}),
    "complete, inside both limits": (_nothing, {"limit_hours": 48, "transit_hours": 2}),
    "complete, one event entered late": (_entered_late, {})}


def _count(row, flags, kind=None, touched=()):
    """Whether the planted fault was found: the right flag, naming an entry that it is about."""
    hit = [f for f in flags if f.kind == kind and set(f.events) & set(touched)]
    row.tried += 1
    row.found += bool(hit) if kind else bool(flags)
    row.also.update({f.kind for f in flags if f not in hit})


def custody(seeds):
    faults, unseen, clean = [], [], []
    for name, (plant, kind, options) in CUSTODY.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"custody-{name}-{seed}")
            steps = history(rng)
            touched = plant(steps, rng)
            made, numbers = exhibit(steps, **options)
            _count(row, checks.check(made), kind, [numbers[id(s)] for s in touched])
        faults.append(row)
    for name, plant in UNSEEN_CUSTODY.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"custody-{name}-{seed}")
            steps = history(rng)
            plant(steps, rng)
            _count(row, checks.check(exhibit(steps)[0]))
        unseen.append(row)
    for name, (plant, options) in CLEAN_CUSTODY.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"custody-{name}-{seed}")
            steps = history(rng)
            plant(steps, rng)
            _count(row, checks.check(exhibit(steps, **options)[0]))
        clean.append(row)
    return Part("Custody flags", faults, unseen, clean)


# Court rules: 2025 INSC 845, paragraph 44, directions 2 and 3

DAY = checks.JUDGMENT_DAY


def _hold(steps, rng, open_with=("", ""), before=False):
    """Mark it as held, and open and reseal it after that, or before."""
    work = [s for s in steps if s.kind in (OPENED, RESEALED)]
    last = work[-1]
    seal = _seal(rng)
    at = last.at + HOUR
    held = Step(HELD, at, DESK, "", last.seal)
    place = steps.index(last) + 1
    more = [] if before else [
        Step(OPENED, at + MINUTE * 30, DESK, "", last.seal, permission=open_with[0]),
        Step(RESEALED, at + MINUTE * 60, DESK, "", seal, permission=open_with[1])]
    steps[place:] = [held, *more]
    return more


def _court_case(rng, over, open_with, before, start, dna):
    to_lab = HOUR * 48 + over
    steps = history(rng, to_lab, start)
    opened = _hold(steps, rng, open_with, before)
    marks = [Mark(1, True, "simulated", "simulated", NOW)] if dna else []
    made, numbers = exhibit(steps, marks=marks)
    arrival = next(s for s in steps if s.at_lab)
    return made, numbers, arrival, opened


def court(seeds):
    after = lambda rng: DAY.astimezone(timezone.utc) + MINUTE * rng.randint(0, 600_000)  # noqa: E731
    before = lambda rng: DAY.astimezone(timezone.utc) - MINUTE * rng.randint(1, 600_000)  # noqa: E731
    late = lambda rng: MINUTE * rng.choice((1, rng.randint(2, 9000)))  # noqa: E731
    early = lambda rng: -MINUTE * rng.choice((0, rng.randint(1, 2400)))  # noqa: E731
    ref = ("Made-up order 1", "Made-up order 1")
    cases = {  # name: (over 48 h, permissions, only opened before, start, marked, flag, which step)
        "over 48 hours to the FSL, from 1 minute over": (late, ref, False, after, True, checks.DNA_LATE, "arrival"),
        "opened while held, no permission": (early, ("", ref[0]), False, after, True, checks.HELD_OPEN, 0),
        "resealed while held, no permission": (early, (ref[0], ""), False, after, True, checks.HELD_OPEN, 1)}
    clean = {
        "within 48 hours, exactly 48 included": (early, ref, False, after, True),
        "opened only before it was held": (early, ref, True, after, True),
        "late and opened, collected before the judgment": (late, ("", ""), False, before, True),
        "late and opened, not marked for DNA examination": (late, ("", ""), False, after, False)}
    unseen = {
        "over 48 hours, but nobody marked it for DNA examination": (late, ref, False, after, False, False),
        "over 48 hours, but the collection time is not known": (late, ref, False, after, True, True)}
    part = Part("Court rules", [], [], [])
    for name, (over, refs, only, start, dna, kind, which) in cases.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"court-{name}-{seed}")
            made, numbers, arrival, opened = _court_case(rng, over(rng), refs, only, start(rng), dna)
            step = arrival if which == "arrival" else opened[which]
            _count(row, checks.check(made), kind, [numbers[id(step)]])
        part.faults.append(row)
    for name, (over, refs, only, start, dna) in clean.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"court-{name}-{seed}")
            _count(row, checks.check(_court_case(rng, over(rng), refs, only, start(rng), dna)[0]))
        part.clean.append(row)
    for name, (over, refs, only, start, dna, unknown) in unseen.items():
        row = Row(name)
        for seed in seeds:
            rng = random.Random(f"court-{name}-{seed}")
            made = _court_case(rng, over(rng), refs, only, start(rng), dna)[0]
            if unknown:
                made.events[0] = replace(made.events[0], at=None)
            flags = checks.check(made)
            row.tried += 1
            row.found += any(f.kind == checks.DNA_LATE for f in flags)
            row.also.update({f.kind for f in flags if f.kind != checks.DNA_LATE})
        part.unseen.append(row)
    return part


# Release gates

PASSED = {"outcome": "passed", "reason": ""}
CONTROLS = ("blank", "positive", "negative")


class Desk:
    """A lab record made in memory, ready to be released, that one thing can then be taken from."""

    def __init__(self, rng, kind):
        self.rng, self.kind, self.state, self.last = rng, kind, lab.State(), 20
        self.exhibit = Exhibit(5, {"number": "EX-1", "type": "blood swab", "zone": "Asia/Kolkata"}, [])
        self.held = ExhibitState(exhibits=[self.exhibit])
        self.at = NOW
        self.enter(lab.DECISION, DESK, choice=lab.ACCEPTED, reason="")
        if kind != "plain":
            self.enter(lab.ASSIGNMENT, EXAMINER)
        form = more = None
        if kind == "dna":
            self.mark(True)
            form = self.dna_form()
        if kind == "print":
            more = {"covers": self.comparison()}
            form = forms.filled("fingerprint", {})
        self.version = self.result(form, **(more or {}))
        self.review()

    def next(self):
        """A number that nothing else in the log has."""
        self.last += self.rng.randint(1, 3)
        return self.last

    def enter(self, what, by, actor=None, corrects=None, **data):
        self.at += MINUTE * self.rng.randint(1, 500)
        local = (self.at + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M")
        entry = lab.Entry(self.next(), what, {
            "exhibit": self.exhibit.id, "by": by, "at": local, "zone": "Asia/Kolkata", **data},
            actor or by, NOW, corrects, "simulated" if corrects else "")
        self.state.entries.append(entry)
        return entry

    def mark(self, on):
        self.exhibit.marks.append(Mark(self.next(), on, "simulated", OFFICER, NOW))

    def dna_form(self, **changes):
        """changes: None leaves a control not recorded."""
        values = {**{c: PASSED for c in CONTROLS}, **changes}
        return forms.filled("dna", {name: v for name, v in values.items() if v})

    def result(self, form, corrects=None, **more):
        return self.enter(lab.RESULT, EXAMINER, corrects=corrects, text="Example text", form=form, **more)

    def review(self, by=REVIEWER, choice=lab.APPROVED, version=None):
        return self.enter(lab.REVIEW, by, result=(version or self.version).sequence, choice=choice, reason="")

    def comparison(self):
        """A questioned print, a reference shown after it, and the outcomes of both examiners."""
        held = self.enter(compare.REFERENCE, OFFICER, kind="fingerprint", person="P-1", authority="Order 1")
        self.print = self.enter(compare.QUESTIONED, EXAMINER, kind="fingerprint", item="Mark A", text="Loop")
        self.target = f"R{held.sequence}"
        about = {"questioned": self.print.sequence, "target": self.target, "kind": "fingerprint"}
        self.enter(compare.SHOWN, EXAMINER, entry=held.sequence, **about)
        self.outcomes = [self.enter(compare.COMPARISON, by, place=place, outcome="exclusion", reason="", **about)
                         for by, place in ((EXAMINER, compare.FIRST), (SECOND, compare.SECOND))]
        return [e.sequence for e in self.outcomes]

    def drop(self, kind):
        self.state.entries = [e for e in self.state.entries if e.kind != kind]

    def again(self, form, **more):
        """A corrected version with its own approval."""
        self.version = self.result(form, corrects=self.version.sequence, **more)
        self.review()

    def blocked(self):
        return lab.blocked(self.state, self.held, self.version)


def _same_person(desk):
    """The examiner approves, under the same name written another way."""
    name = desk.rng.choice((EXAMINER, EXAMINER.upper(), f" {EXAMINER} ", "Analyst\u200d L", "\uff21nalyst L"))
    desk.drop(lab.REVIEW)
    desk.review(name)


def _failed_control(desk):
    control = desk.rng.choice(CONTROLS)
    desk.again(desk.dna_form(**{control: {"outcome": "failed", "reason": ""}}))


def _missing_control(desk):
    desk.again(desk.dna_form(**{desk.rng.choice(CONTROLS): None}))


def _taken_from(desk):
    """The mark is taken back after a run that failed."""
    _failed_control(desk)
    desk.again(None)
    desk.mark(False)


def _withdrawn(desk):
    out = desk.enter(lab.RELEASE, REVIEWER, result=desk.version.sequence)
    desk.enter(lab.WITHDRAWAL, REVIEWER, release=out.sequence, result=desk.version.sequence, reason="Example")


def _described_again(desk):
    data = {k: v for k, v in desk.print.data.items() if k not in ("by", "at", "zone", "exhibit")}
    desk.enter(compare.QUESTIONED, EXAMINER, corrects=desk.print.sequence, **{**data, "text": "Whorl"})


def _one_outcome(desk):
    desk.state.entries.remove(desk.outcomes[desk.rng.randrange(2)])


GATES = {  # name: (kind of record, what plants it, words of the reason that should be given)
    "exhibit never accepted": ("plain", lambda d: d.drop(lab.DECISION), lab.NOT_ACCEPTED),
    "exhibit returned after the approval": ("plain", lambda d: d.enter(
        lab.DECISION, DESK, choice=lab.SENT_BACK, reason="Seal torn"), lab.NOT_ACCEPTED),
    "no review": ("plain", lambda d: d.drop(lab.REVIEW), lab.NO_APPROVAL),
    "approved, then sent back": ("plain", lambda d: d.review(choice=lab.REJECTED), lab.NO_APPROVAL),
    "corrected after the approval": ("plain", lambda d: setattr(d, "version", d.result(
        None, corrects=d.version.sequence)), lab.NO_APPROVAL),
    "approved by the examiner, name written another way": ("plain", _same_person, lab.NOT_SECOND),
    "approved by somebody else, typed by the examiner": ("plain", lambda d: (
        d.drop(lab.REVIEW), d.enter(lab.REVIEW, REVIEWER, EXAMINER, result=d.version.sequence,
                                    choice=lab.APPROVED, reason="")), lab.NOT_SECOND),
    "withdrawn, no new review": ("plain", _withdrawn, lab.NEW_REVIEW),
    "DNA: no form": ("dna", lambda d: d.again(None), lab.NO_FORM),
    "DNA: a control failed": ("dna", _failed_control, "failed"),
    "DNA: a control not recorded": ("dna", _missing_control, "not recorded"),
    "DNA: another form, no statement": ("dna", lambda d: d.again(forms.filled("fingerprint", {})), lab.NOT_SAID),
    "DNA: mark taken back after a failed run": ("dna", _taken_from, lab.NO_FORM),
    "print: an examiner's outcome is missing": ("print", _one_outcome, "no outcome of both examiners"),
    "print: the result does not list an outcome": ("print", lambda d: d.again(
        forms.filled("fingerprint", {}), covers=[d.outcomes[0].sequence]), "does not list comparison"),
    "print: nothing was compared": ("print", lambda d: (d.drop(compare.SHOWN), d.drop(compare.COMPARISON)),
                                    "nothing was compared"),
    "print: described again after the approval": ("print", _described_again, "changed after the approval"),
}
UNSEEN_GATES = {
    "the examiner approves under quite another name": ("plain", lambda d: (
        d.drop(lab.REVIEW), d.review("A. Lal"))),
    "\"this is not a DNA result\" is stated, and is not true": ("dna", lambda d: d.again(
        forms.filled("fingerprint", {}), not_dna=True)),
    "a control that failed is recorded as passed": ("dna", lambda d: d.again(d.dna_form()))}
CLEAN_GATES = {
    "plain result, everything in place": ("plain", lambda d: None),
    "DNA result, controls passed": ("dna", lambda d: None),
    "DNA rerun after a failed run": ("dna", lambda d: (_failed_control(d), d.again(d.dna_form()))),
    "DNA: a control not applicable, with a reason": ("dna", lambda d: d.again(d.dna_form(
        blank={"outcome": "not applicable", "reason": "Example reason"}))),
    "sent back, corrected and approved": ("plain", lambda d: (d.review(choice=lab.REJECTED), d.again(None))),
    "print, both outcomes listed": ("print", lambda d: None)}


def gates(seeds):
    part = Part("Release gates", [], [], [])

    def run(name, kind, plant, words=None):
        row = Row(name)
        for seed in seeds:
            desk = Desk(random.Random(f"gate-{name}-{seed}"), kind)
            plant(desk)
            said = desk.blocked()
            row.tried += 1
            row.found += any(words in s for s in said) if words else bool(said)
        return row

    part.faults = [run(name, *how) for name, how in GATES.items()]
    part.unseen = [run(name, *how) for name, how in UNSEEN_GATES.items()]
    part.clean = [run(name, *how) for name, how in CLEAN_GATES.items()]
    return part


# Video facts

def _times(gaps):
    times = [0]
    for gap in gaps:
        times.append(times[-1] + gap)
    return times


def _phone(rng, count, low=25, high=45):
    """The uneven gaps of a phone, in ms, around 33."""
    return [rng.randint(low, high) for _ in range(count - 1)]


def _clip(rng, gaps=None):
    """(the brightness of each frame, its times). No brightness is used twice."""
    count = rng.randint(30, 60)
    return rng.sample(range(0, 250, 2), count), _times(gaps(rng, count) if gaps else [40] * (count - 1))


def _repeat(rng, shift=0):
    shades, times = _clip(rng)
    at, more = rng.randint(1, len(shades) - 8), rng.randint(1, 5)
    for n in range(at + 1, at + 1 + more):
        shades[n] = shades[at] + shift * (n - at) % 2
    return mov_bytes(times, shades=shades), lambda f: [at, at + more] in f["repeats"]


def _sequence(rng):
    shades, times = _clip(rng)
    size = rng.randint(3, 8)
    first = rng.randint(0, len(shades) - 2 * size - 2)
    second = rng.randint(first + size + 1, len(shades) - size)
    shades[second:second + size] = shades[first:first + size]
    return mov_bytes(times, shades=shades), lambda f: [second, second + size - 1, first] in f["again"]


def _cut(rng, gaps=None, low=1, high=5):
    """(shades, times, the frame before the cut, how many are missing)."""
    shades, times = _clip(rng, gaps)
    many = rng.randint(low, high)
    at = rng.randint(1, len(shades) - many - 3)
    return shades[:at + 1] + shades[at + 1 + many:], times[:at + 1] + times[at + 1 + many:], at, many


def _missing(rng, gaps=None):
    shades, times, at, _ = _cut(rng, gaps)
    return mov_bytes(times, shades=shades), lambda f: any(b["after"] == at for b in f["breaks"])


def _jump(rng):
    shades, times = _clip(rng)
    at, more = rng.randint(1, len(shades) - 3), rng.randint(1000, 60_000)
    times = times[:at + 1] + [t + more for t in times[at + 1:]]
    return mov_bytes(times, shades=shades), lambda f: any(
        b["after"] == at and b["kind"] == "jump" for b in f["breaks"])


def _smoothed(rng):
    """Frames cut out, and the times written new so that they are even."""
    shades, times, at, _ = _cut(rng)
    return mov_bytes([n * 40 for n in range(len(times))], shades=shades), lambda f: any(
        b["after"] == at for b in f["breaks"])


def _avi(rng):
    shades, _, at, _ = _cut(rng)
    return avi_bytes([bytes([n]) * (16 * 8 * 3) for n in shades], 16, 8, 25), lambda f: any(
        b["after"] == at for b in f["breaks"] or ())


def _whole(rng, gaps=None, still=False):
    shades, times = _clip(rng, gaps)
    if still:
        at = rng.randint(0, len(shades) - 10)
        shades[at:at + 8] = [shades[at]] * 8
    return mov_bytes(times, shades=shades), lambda f: bool(f["repeats"] or f["again"] or f["breaks"])


VIDEO = {"1 to 5 repeated frames": _repeat,
         "a sequence of 3 to 8 frames there twice": _sequence,
         "1 to 5 missing frames, even rate": _missing,
         "1 to 5 missing frames, uneven rate like a phone's": lambda r: _missing(r, _phone),
         "a time jump of 1 to 60 s": _jump}
UNSEEN_VIDEO = {"repeated frames that differ by one brightness level": lambda r: _repeat(r, 1),
                "missing frames, with the times written new": _smoothed,
                "missing frames in an AVI, which holds no frame times": _avi}
CLEAN_VIDEO = {"even rate": _whole,
               "uneven rate, 25 to 45 ms": lambda r: _whole(r, _phone),
               "very uneven rate, 15 to 60 ms": lambda r: _whole(r, lambda g, n: _phone(g, n, 15, 60)),
               "8 frames of a still scene": lambda r: _whole(r, still=True)}


def videos(seeds):
    def run(name, make):
        row = Row(name)
        for seed in seeds:
            data, found = make(random.Random(f"video-{name}-{seed}"))
            row.tried += 1
            row.found += found(videofacts.examine(data))
        return row
    return Part("Video facts", *([run(*item) for item in group.items()]
                                 for group in (VIDEO, UNSEEN_VIDEO, CLEAN_VIDEO)))


# The report

def _table(head, rows):
    return [f"| {' | '.join(head)} |", "|" + "---|" * len(head),
            *(f"| {' | '.join(str(c) for c in row)} |" for row in rows), ""]


def _also(row):
    return ", ".join(f"{kind} ({n})" for kind, n in sorted(row.also.items())) or "none"


def lines(part):
    tried, found = sum(r.tried for r in part.faults), sum(r.found for r in part.faults)
    clean, alarms = sum(r.tried for r in part.clean), sum(r.found for r in part.clean)
    flags = any(r.also for r in part.faults)
    out = [f"### {part.title}", "",
           f"Planted faults that the rules are for: {found} of {tried} found, {tried - found} missed."
           f" Clean cases: {alarms} false alarms in {clean}.", ""]
    out += _table(["planted fault", "tried", "found", "missed"] + ["other flags on the same case"] * flags,
                  [(r.name, r.tried, r.found, r.tried - r.found, *([_also(r)] * flags)) for r in part.faults])
    out += _table(["fault that these rules cannot see", "tried", "found", "missed"],
                  [(r.name, r.tried, r.found, r.tried - r.found) for r in part.unseen])
    seen = any(r.also for r in part.clean)
    out += _table(["clean case", "tried", "false alarms"] + ["what was flagged"] * seen,
                  [(r.name, r.tried, r.found, *([_also(r)] * seen)) for r in part.clean])
    return out


def report(seeds, video_seeds):
    out = ["**SIMULATED DATA.** " + WHO_WROTE, "",
           f"Seeds 0 to {seeds - 1}; for videos 0 to {video_seeds - 1}. A fault counts as found only if the"
           " right flag or fact names the place where it was planted.", ""]
    for part in (custody(range(seeds)), court(range(seeds)), gates(range(seeds)), videos(range(video_seeds))):
        out += lines(part)
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate the CaseLens rules on SIMULATED cases.")
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--video-seeds", type=int, default=20, help="each video is decoded in a process of its own")
    parser.add_argument("--out", default=str(ROOT / "data" / "evaluation_rules.md"))
    args = parser.parse_args(argv)
    text = report(args.seeds, args.video_seeds)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
