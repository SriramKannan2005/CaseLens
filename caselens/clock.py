"""Correct each device clock against the reference clock, as a range.

Offset = source clock minus reference clock, in seconds. Two assumptions:
every clock reading is uncertain by 5 seconds, so a difference between two
readings is uncertain by 10, and a corrected reading gets 5 more either way.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

READING_ERROR = 5  # seconds
DIFFERENCE_ERROR = 2 * READING_ERROR
MAX_SPREAD = 20  # differences further apart than this cannot share one offset


@dataclass(frozen=True)
class SharedEvent:
    ref: str
    source_line: int
    source_time: datetime
    reference_line: int
    reference_time: datetime
    difference: int  # seconds, source minus reference


@dataclass(frozen=True)
class Offset:
    source: str
    status: str  # reference, estimated, unchecked, stated, no shared events, disagreeing
    low: int | None
    high: int | None
    shared: tuple = ()
    message: str = ""


@dataclass(frozen=True)
class Event:
    source_file: str
    source_line: int
    module: str
    description: str
    subject: str
    location: str | None  # None: unknown place
    start_time: datetime | None  # both None: the time is unknown
    end_time: datetime | None
    time_kind: str | None = None  # "within" or "throughout"


def estimate_offsets(case):
    """One Offset for each source, with the shared events it was worked out from."""
    reference = {r.ref: r for r in case.records
                 if r.ref and r.source_file == case.reference_source}
    offsets = []
    for source in case.sources:
        if source.kind == "text":
            offsets.append(Offset(source.file, "stated", None, None,
                                  message="times stated by a person are used as written"))
            continue
        if source.file == case.reference_source:
            offsets.append(Offset(source.file, "reference", 0, 0,
                                  message="the reference clock"))
            continue
        shared = tuple(
            SharedEvent(r.ref, r.source_line, r.shown_start, reference[r.ref].source_line,
                        reference[r.ref].shown_start,
                        int((r.shown_start - reference[r.ref].shown_start).total_seconds()))
            for r in case.records if r.source_file == source.file and r.ref in reference)
        offsets.append(_from_shared(source.file, shared))
    return offsets


def _from_shared(source, shared):
    if not shared:
        return Offset(source, "no shared events", None, None,
                      message="no event was also seen by the reference clock, "
                              "so its times are unknown")
    differences = [s.difference for s in shared]
    smallest, largest = min(differences), max(differences)
    if largest - smallest > MAX_SPREAD:
        return Offset(source, "disagreeing", None, None, shared,
                      f"shared events disagree by {largest - smallest} seconds (more than "
                      f"{MAX_SPREAD}), so no single offset fits and its times are unknown")
    status, message = "estimated", f"from {len(shared)} shared events"
    if len(shared) == 1:
        status = "unchecked"
        message = "from one shared event, with nothing to check it against"
    return Offset(source, status, smallest - DIFFERENCE_ERROR,
                  largest + DIFFERENCE_ERROR, shared, message)


def to_events(case, offsets, mode="ranges"):
    """Apply the offsets. A time that cannot be corrected stays unknown.

    "point" (one offset, the median difference, no ranges) and "raw" (no
    correction) are baselines for the evaluation only. "point" always commits to
    an offset when there is any shared event, even if the shared events disagree.
    """
    by_source = {o.source: o for o in offsets}
    margin = timedelta(seconds=READING_ERROR)
    events = []
    for r in case.records:
        offset = by_source[r.source_file]
        start, end = r.shown_start, r.shown_end
        if offset.status != "stated" and start is not None and mode != "raw":
            if mode == "point" and (offset.shared or offset.status == "reference"):
                differences = [s.difference for s in offset.shared] or [0]
                shift = timedelta(seconds=median(differences))
                start, end = start - shift, end - shift
            elif offset.low is None:
                start = end = None
            else:
                # true time = shown time minus offset, widened by the reading error
                start -= timedelta(seconds=offset.high) + margin
                end -= timedelta(seconds=offset.low) - margin
        events.append(Event(r.source_file, r.source_line, r.module, r.description,
                            r.subject, r.location, start, end, r.time_kind))
    return events
