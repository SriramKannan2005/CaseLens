"""What evidence or measurement could help settle a result, and why. Rules only.

Suggestions come from the records and numbers behind a result, not from its
wording. They are offered for GAP, SOFT and speed UNDETERMINED results only.
Nothing here says that a suggestion will settle anything, or which way.
"""

import math
from dataclasses import dataclass

from caselens.clock import READING_ERROR
from caselens.contradictions import GAP, SOFT
from caselens.parse import safe
from caselens.speed import FEW_FRAMES, NO_SPARE_FRAMES, NOT_LATER, PARTIAL

# A record on the reference clock still has a range this long (the reading error
# either way), so a "within" range is "wide" only when it is longer than this.
NARROWEST = 2 * READING_ERROR  # seconds

HEADING = "Could help settle this. It may not, and it could point either way."
_NEW_CASE = ("New evidence or measurements change the case files, so they are imported under a"
             " new case id. The new case has its own custody log, which does not link to this one.")
CASE_NOTES = (
    f"The {READING_ERROR} s reading error of every clock is an assumption of the method and"
    f" cannot be narrowed. A 'within' range is called wide when it is longer than"
    f" {NARROWEST} s, the range that error leaves.", _NEW_CASE)
SPEED_NOTES = (_NEW_CASE,)


@dataclass(frozen=True)
class Suggestion:
    what: str
    why: str


def is_wide(event):
    """Only a "within" range can be narrowed, and never a single moment."""
    return (event.time_kind == "within" and event.start_time is not None
            and (event.end_time - event.start_time).total_seconds() > NARROWEST)


def _name(event):
    return f"{event.source_file} line {event.source_line}"


def _unknown_time(event, offset):
    if offset.status == "no shared events":
        return Suggestion(
            f"One event recorded by both {event.source_file} and the reference clock.",
            "This clock shares no event with the reference clock, so its times cannot be"
            " corrected.")
    if offset.status == "disagreeing":
        return Suggestion(
            f"Check that the shared events of {event.source_file} are matched correctly, and"
            " look for a clock change or reset.",
            "Its shared events disagree too much for one correction. More shared events alone"
            " cannot fix that.")
    return Suggestion(
        f"For {_name(event)}: a timed record of the same event, or asking the person again"
        " without suggesting a time.",
        "No time is given, so the gap between the records cannot be worked out.")


def _gap(finding, offsets):
    found = []
    for event in (finding.a, finding.b):
        if event.location is None:
            found.append(Suggestion(
                f"For {_name(event)}: another record of the same event that names the place.",
                "The place is unknown, so no travel time applies."))
        if event.start_time is None:
            found.append(_unknown_time(event, offsets[event.source_file]))
        elif event.time_kind is None:
            found.append(Suggestion(
                f"For {_name(event)}: find out if the person was there for the whole period or"
                " at one moment in it.",
                "The two are judged differently, and the record does not say which."))
    if finding.travel is None and finding.a.location and finding.b.location:
        found.append(Suggestion(
            "Measure the shortest possible travel time between the two places.",
            "The case has none, and it is the value the gap is compared with."))
    return found


def _soft(finding, offsets):
    found = []
    for event in filter(is_wide, (finding.a, finding.b)):
        offset = offsets[event.source_file]
        if offset.status == "stated":
            found.append(Suggestion(
                f"For {_name(event)}: a timed record of the same event.",
                "The stated time range is wide, and only some moments in it leave enough time"
                " to travel."))
            continue
        found.append(Suggestion(
            f"For {_name(event)}: a record of the same event on the reference clock.",
            "The range is wide because this clock had to be corrected. More shared events"
            " cannot narrow it under the rule used here."))
        if offset.status == "unchecked":
            found.append(Suggestion(
                f"A second event recorded by both {event.source_file} and the reference clock.",
                "The correction rests on one shared event. A second one checks it, but does not"
                " narrow the range."))
    found.append(Suggestion(
        "Check how the travel time was measured; if re-measuring, do it without looking at"
        " this result.",
        "The result depends on it, and knowing the result could sway the measurement."))
    return found


def suggest_pair(finding, offsets):
    """Suggestions for one compared pair, each different one once."""
    rules = {GAP: _gap, SOFT: _soft}.get(finding.label)
    if rules is None:
        return []
    return list(dict.fromkeys(rules(finding, {o.source: o for o in offsets})))


def suggest_speed(result, check):
    """Suggestions for a speed result. check holds the distance and the claim."""
    apart = ("Marks further apart (the new distance must be measured), or other footage of the"
             " same passage with more frames per second.")
    if result.cause == NOT_LATER:
        return [Suggestion("Check the two picked frames.",
                           "The second is not after the first, so there is no time to measure.")]
    if result.cause == FEW_FRAMES:
        return [Suggestion(apart, "There are too few frames between the marks for the allowed"
                                  " error in the picks.")]
    if result.cause == NO_SPARE_FRAMES:
        return [Suggestion("The original, untrimmed clip.",
                           "The rule needs the times of the frames just before the first mark"
                           " and just after the second.")]
    if result.cause != PARTIAL:
        return []
    # The range's high/low ratio is the product of these two parts.
    from_frames = math.log(result.longest / result.shortest)
    from_distance = math.log((check.distance_m + check.distance_error_m)
                             / (check.distance_m - check.distance_error_m))
    if from_frames >= from_distance:
        found = [Suggestion(apart, "Most of the uncertainty comes from the picked frames.")]
    else:
        found = [Suggestion("Measure the distance between the marks more precisely.",
                            "Most of the uncertainty comes from the distance.")]
    if check.claim_kmh_high - check.claim_kmh_low < result.high - result.low:
        found.append(Suggestion(
            "With these marks, this footage cannot support the claim.",
            "The claim is narrower than the measured range, so the range cannot fit inside it."))
    return found


def format_suggestions(suggestions):
    """Plain text, with anything from a case file escaped. Empty if there are none."""
    if not suggestions:
        return ""
    return "\n".join([HEADING] + [safe(f"  - {s.what} Why: {s.why}") for s in suggestions])
