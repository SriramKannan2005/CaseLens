"""What the records say about where a vehicle was, and nothing about where it was in between.

The records are ordinary rows of the case's logs and statements, with corrected clocks, so
the timeline and the conflict rules treat them like any other. This adds three things: the
records of one vehicle in order with every gap named, a map of made-up places without a line
on it, and a comparison with a speed limit that a person set. Without a limit it does not run.
"""

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations

from caselens.caserecord import CaseRecord, read_files
from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.clock import Event
from caselens.config import DATA
from caselens.contradictions import classify
from caselens.importer import VEHICLE_PREFIX

VEHICLES = DATA / "vehicles"
LIMIT = VEHICLE_PREFIX + "LIMIT"
NOT_DRIVER = "A vehicle record does not identify the driver."
NO_ROUTE = ("Where a vehicle was between two records is not known. No route is drawn, and none is"
            " worked out.")
NOT_RUN = "The speed check was not run, because no speed limit was set."
MAP_NOTE = "Made-up places on a made-up map, not to scale. There are no lines, because no route is known."
UNKNOWN, UNORDERED = "not known", "order not known"
NO_TIME, ABOVE, DEPENDS, WITHIN, UNCHECKED = (
    "no time between them", "needs more than the limit", "depends on the times",
    "does not need more than the limit", "not checked")
SPEED_MEANING = ("It compares two records: the shortest road distance in the case's table, over the longest and"
                 " the shortest time that their time ranges allow. It is an average that the two records"
                 " would need, not a measured speed. A pair that does not need more than the limit does not show that"
                 " the vehicle stayed below it. A record, its place, a clock or the table can be"
                 " wrong, and this does not say which. The limit is the number that was typed in, not a"
                 " legal limit that CaseLens knows.")


@dataclass(frozen=True)
class Limit:
    sequence: int
    kmh: float | None  # None: stop checking
    reason: str
    actor: str
    at: object


@dataclass
class State:
    limits: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def seen(self):
        return self.limits[-1].sequence if self.limits else 0


@dataclass(frozen=True)
class Row:
    """A record, or what is between two of them."""
    number: int | None  # None for a gap
    event: Event | None
    gap: str = ""  # UNKNOWN or UNORDERED
    start: object = None
    end: object = None


@dataclass(frozen=True)
class Speed:
    a: int  # record numbers, as in the list
    b: int
    result: str
    metres: int | None
    low: float | None  # km/h; None: no time at all is left between the two
    high: float | None  # None: no upper end
    why: str


def limit_of(state):
    """The limit that counts now, or None."""
    if state is None or not state.limits or state.limits[-1].kmh is None:
        return None
    return state.limits[-1]


def records_of(events, code):
    """(number, event) for one vehicle: timed records in order, then those without a time."""
    ordered = sorted((e for e in events if e.subject == code), key=lambda e: (
        e.start_time is None, e.start_time.timestamp() if e.start_time else 0,
        e.end_time.timestamp() if e.end_time else 0, e.source_file, e.source_line))
    return list(enumerate(ordered, start=1))


def journey(records):
    """The timed records with a row for what lies between each two. Nothing is filled in."""
    rows, last = [], None
    for number, event in records:
        if event.start_time is None:
            continue
        if last is not None:
            if event.start_time > last:
                rows.append(Row(None, None, UNKNOWN, last, event.start_time))
            else:
                rows.append(Row(None, None, UNORDERED))
        rows.append(Row(number, event))
        last = event.end_time if last is None else max(last, event.end_time)
    return rows


def untimed(records):
    return [(number, event) for number, event in records if event.start_time is None]


def _down(value):
    return math.floor(value * 10) / 10


def _up(value):
    return math.ceil(value * 10) / 10


def speeds(records, distances, limit):
    """Every pair of one vehicle's records at different places, against the limit in km/h."""
    found, most = [], limit * (1 + 1e-9)  # so that rounding inside a computer never decides
    for (one, a), (two, b) in combinations(records, 2):
        if a.location is not None and a.location == b.location:
            continue
        pair = frozenset((a.location, b.location))
        metres = distances.get(pair)
        # The conflict rules already work out the longest and shortest time between two records.
        timing = classify(a, b, {pair: 1})
        if timing.best_gap is None or metres is None:
            why = timing.rule if timing.best_gap is None else "The case has no road distance between these places."
            found.append(Speed(one, two, UNCHECKED, metres, None, None, why))
            continue
        low = None if timing.best_gap <= 0 else 3.6 * metres / timing.best_gap
        high = None if timing.closest_gap <= 0 else 3.6 * metres / timing.closest_gap
        if low is None:
            result, why = NO_TIME, "The two records leave no time at all to go from one place to the other."
        elif low > most:
            result, why = ABOVE, f"Even the longest time needs an average of at least {_down(low)} km/h."
        elif high is None or high > most:
            top = "any speed" if high is None else f"{_up(high)} km/h"
            result, why = DEPENDS, (f"The longest time needs {_down(low)} km/h or more, the shortest"
                                    f" {'could need' if high is None else 'needs'} {top}.")
        else:
            result, why = WITHIN, f"Even the shortest time needs no more than {_up(high)} km/h."
        found.append(Speed(one, two, result, metres, low, high, why))
    return found


def counted(found):
    counts = Counter(s.result for s in found)
    return "; ".join(f"{r}: {counts[r]}" for r in (NO_TIME, ABOVE, DEPENDS, WITHIN, UNCHECKED))


def limit_words(limit):
    return f"Limit used: {limit.kmh:g} km/h, set by {limit.actor}. Reason: {limit.reason}"


def read_state(entries, folder):
    """The limits that were set, checked against the log, or None if there are none."""
    entries = [e for e in entries if e.action.startswith(VEHICLE_PREFIX)]
    if not entries:
        return None
    state = State()

    def apply(entry, data):
        record = json.loads(data)
        kmh = record["kmh"]
        if entry.action != LIMIT or not (kmh is None or _allowed(kmh)):
            raise ValueError("not a speed limit")
        state.limits.append(Limit(entry.sequence, kmh, record["reason"], entry.actor, entry.timestamp))

    read_files(entries, folder, "vehicle", state.problems, apply)
    return state


def _allowed(kmh):
    return type(kmh) in (int, float) and math.isfinite(kmh) and kmh > 0


class VehicleBook(CaseRecord):
    def set_limit(self, review, kmh, reason, actor):
        """The speed limit for the vehicles of this case, in km/h. None: stop checking."""
        if kmh is not None and not _allowed(kmh):
            raise ValueError("the limit must be a number of km/h above 0")
        actor, reason = plain(actor, "your name", MAX_NAME), plain(reason, "the reason", MAX_TEXT)
        if review.problems:
            raise ValueError("nothing can be added while the case's checks fail")
        if review.case is None or review.case.vehicles is None:
            raise ValueError("this case has no vehicle records")
        with self._alone():
            state = read_state(self.log.entries(), self.folder) or State()
            if state.problems:
                raise ValueError("; ".join(state.problems))
            if state.seen != (review.vehicles.seen if review.vehicles else 0):
                raise ValueError("the limit has changed since it was shown; look at it again")
            self._keep(LIMIT, "limits", actor, {"kmh": kmh, "reason": reason})
