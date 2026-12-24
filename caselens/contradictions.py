"""Rule-based check: can one subject have been where two records say?

best gap    = the most travel time any allowed choice of moments leaves
closest gap = the distance between the two time ranges
HARD: best gap < travel time. No allowed times make both records true.
SOFT: best gap >= travel time > closest gap. Some allowed times conflict.
GAP:  something needed is unknown. Nothing is filled in by guessing.
"""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from caselens.clock import Event
from caselens.localtime import UTC, span
from caselens.parse import safe

HARD, SOFT, GAP, NONE = "HARD", "SOFT", "GAP", "NONE"
BLAMELESS = "This does not say which is wrong or that anyone lied."


@dataclass(frozen=True)
class Finding:
    label: str
    a: Event
    b: Event
    travel: int | None
    best_gap: float | None  # seconds
    closest_gap: float | None
    rule: str


def classify(first, second, travel):
    """Judge two events of one subject. The order they are given in does not matter."""
    a, b = sorted((first, second), key=lambda e: (e.source_file, e.source_line))
    same_place = a.location is not None and a.location == b.location
    seconds = None
    if a.location is not None and b.location is not None:
        seconds = travel.get(frozenset((a.location, b.location)))

    def result(label, rule, best=None, closest=None):
        return Finding(label, a, b, seconds, best, closest, rule)

    if same_place:
        return result(NONE, "Both records name the same place.")
    if a.location is None or b.location is None:
        return result(GAP, "A place is unknown.")
    if a.start_time is None or b.start_time is None:
        return result(GAP, "A time is unknown.")
    if a.time_kind is None or b.time_kind is None:
        return result(GAP, "A time kind not recorded: within or throughout.")
    if seconds is None:
        return result(GAP, "The case has no travel time between these places.")

    def latest_start(e):
        return e.end_time if e.time_kind == "within" else e.start_time

    def earliest_end(e):
        return e.start_time if e.time_kind == "within" else e.end_time

    best = max((latest_start(b) - earliest_end(a)).total_seconds(),
               (latest_start(a) - earliest_end(b)).total_seconds())
    closest = max(0.0, (b.start_time - a.end_time).total_seconds(),
                  (a.start_time - b.end_time).total_seconds())

    if best < seconds:
        if best >= 0:
            found = f"Best gap {best:.0f} s is less than the travel time {seconds} s"
        else:
            # not -best: one period can sit inside the other
            shared = (min(a.end_time, b.end_time)
                      - max(a.start_time, b.start_time)).total_seconds()
            found = (f"The periods overlap by {shared:.0f} s" if shared > 0 else
                     "One record's time falls inside the other's period")
            found += f" and the travel time is {seconds} s"
        return result(HARD, f"{found}, so the two records cannot both be correct. {BLAMELESS}",
                      best, closest)
    if closest < seconds:
        return result(SOFT, f"Some allowed times leave under {seconds} s to travel and others"
                            f" do not (closest {closest:.0f} s, best {best:.0f} s).",
                      best, closest)
    return result(NONE, f"Every allowed time leaves at least {seconds} s to travel.",
                  best, closest)


def compare(events, travel):
    """Every pair of one subject's events that does not name the same place.

    Pairs are judged one at a time. Three records can each fit in pairs and
    still be impossible together; that is not detected.
    """
    by_subject = defaultdict(list)
    for e in events:
        if e.subject.casefold() != "unknown":  # unknown people are not one person
            by_subject[e.subject].append(e)
    findings = []
    for subject in sorted(by_subject):
        ordered = sorted(by_subject[subject], key=lambda e: (e.source_file, e.source_line))
        for a, b in combinations(ordered, 2):
            if a.location is None or a.location != b.location:
                findings.append(classify(a, b, travel))
    return findings


def describe(event, zone=UTC):
    """One record as text: where it came from, the place and the time compared."""
    if event.start_time is None:
        when = "time unknown"
    else:
        when = (f"{event.time_kind or 'kind not recorded'} "
                f"{span(event.start_time, event.end_time, zone)}")
    return safe(f"{event.source_file} line {event.source_line}: "
                f"{event.location or 'unknown place'}, {when}")


def format_finding(finding, zone=UTC):
    travel = "none used" if finding.travel is None else f"{finding.travel} s"
    return "\n".join([
        f"{finding.label}  subject {safe(finding.a.subject)}",
        f"  A: {describe(finding.a, zone)}",
        f"  B: {describe(finding.b, zone)}",
        f"  travel time: {travel}",
        f"  rule: {finding.rule}",
    ])
