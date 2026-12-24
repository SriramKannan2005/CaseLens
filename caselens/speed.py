"""Average speed between two marks seen by a fixed camera, as a range.

Each mark may be one frame out, so the frame count may be two out either way.
The verdict compares the whole speed range with the claimed range. Nothing is
added to the claim: no tolerance is applied that is not written in it.

SUPPORTED     the whole speed range is inside the claim
CONTRADICTED  the speed range and the claim do not overlap
UNDETERMINED  anything else, including 2 frames or fewer
"""

from dataclasses import dataclass

MARK_ERROR_FRAMES = 1
KMH_PER_MS = 3.6


@dataclass(frozen=True)
class SpeedResult:
    verdict: str
    low: float | None  # km/h
    high: float | None
    frames: int
    reason: str


def check_speed(start_frame, end_frame, fps, distance_m, distance_error_m,
                claim_low_kmh, claim_high_kmh, mark_error_frames=MARK_ERROR_FRAMES):
    """mark_error_frames is changed only by the evaluation's sensitivity run."""
    frame_error = 2 * mark_error_frames  # two marks
    if fps <= 0:
        raise ValueError("frames per second must be more than 0")
    if not 0 <= distance_error_m < distance_m:
        raise ValueError("distance must be positive and larger than its error")
    if not 0 <= claim_low_kmh <= claim_high_kmh:
        raise ValueError("the claimed speed range is not valid")

    frames = end_frame - start_frame
    if frames <= frame_error:
        return SpeedResult("UNDETERMINED", None, None, frames,
                           f"{frames} frames between the marks is too few: more than"
                           f" {frame_error} are needed to give a speed range.")

    low = (distance_m - distance_error_m) / ((frames + frame_error) / fps) * KMH_PER_MS
    high = (distance_m + distance_error_m) / ((frames - frame_error) / fps) * KMH_PER_MS
    claim = f"the claimed {claim_low_kmh:.1f} to {claim_high_kmh:.1f} km/h"
    if claim_low_kmh <= low and high <= claim_high_kmh:
        verdict, rule = "SUPPORTED", f"the whole range is inside {claim}"
    elif high < claim_low_kmh or low > claim_high_kmh:
        verdict, rule = "CONTRADICTED", f"the range does not overlap {claim}"
    else:
        verdict, rule = "UNDETERMINED", f"the range only partly overlaps {claim}"
    return SpeedResult(verdict, low, high, frames,
                       f"The average speed between the two marks was {low:.1f} to"
                       f" {high:.1f} km/h; {rule}.")


def action_text(start_frame, end_frame, result):
    """The result as a custody log action (the column holds 64 characters).

    The claim and distance are not repeated: they are in case.json, which the
    same log already records by hash.
    """
    text = f"SPEED {result.verdict} f{start_frame}-{end_frame}"
    if result.low is not None:
        text += f" {result.low:.5g}-{result.high:.5g}kmh"
    return text
