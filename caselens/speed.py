"""Average speed between two marks seen by a fixed camera, as a range.

Simulated video: each mark may be one frame out, so the frame count may be two
out either way, at the video's steady frame rate (check_speed).
Own experiment clips: each mark may be two frames out, so the frame count may be
four out, and time comes from each frame's own time (check_timed_speed).
The verdict compares the whole speed range with the claimed range. Nothing is
added to the claim: no tolerance is applied that is not written in it.

SUPPORTED     the whole speed range is inside the claim
CONTRADICTED  the speed range and the claim do not overlap
UNDETERMINED  anything else, including too few frames: 2 or fewer for
              simulated video, 4 or fewer for own experiment clips
"""

from dataclasses import dataclass

MARK_ERROR_FRAMES = 1  # simulated video
OWN_MARK_ERROR_FRAMES = 2  # own experiment clips
KMH_PER_MS = 3.6

# Why a result is UNDETERMINED.
NOT_LATER = "the second frame is not after the first"
FEW_FRAMES = "too few frames"
NO_SPARE_FRAMES = "no spare frames at an end of the clip"
PARTIAL = "partial overlap"


@dataclass(frozen=True)
class SpeedResult:
    verdict: str
    low: float | None  # km/h
    high: float | None
    frames: int
    reason: str
    cause: str | None = None  # one of the four above, only when UNDETERMINED
    shortest: float | None = None  # seconds between the marks
    longest: float | None = None


def check_speed(start_frame, end_frame, fps, distance_m, distance_error_m,
                claim_low_kmh, claim_high_kmh, mark_error_frames=MARK_ERROR_FRAMES):
    """mark_error_frames is changed only by the evaluation's sensitivity run."""
    if fps <= 0:
        raise ValueError("frames per second must be more than 0")
    frames, frame_error = end_frame - start_frame, 2 * mark_error_frames  # two marks
    return _judge(frames, frame_error,
                  lambda: ((frames - frame_error) / fps, (frames + frame_error) / fps),
                  distance_m, distance_error_m, claim_low_kmh, claim_high_kmh)


def check_timed_speed(start_frame, end_frame, times, distance_m, distance_error_m,
                      claim_low_kmh, claim_high_kmh):
    """times: when each frame was taken, in seconds. No frame rate is assumed."""
    error = OWN_MARK_ERROR_FRAMES

    def seconds():
        if start_frame < error or end_frame + error >= len(times):
            return None
        return (times[end_frame - error] - times[start_frame + error],
                times[end_frame + error] - times[start_frame - error])

    return _judge(end_frame - start_frame, 2 * error, seconds,
                  distance_m, distance_error_m, claim_low_kmh, claim_high_kmh)


def _judge(frames, frame_error, seconds, distance_m, distance_error_m,
           claim_low_kmh, claim_high_kmh):
    """seconds() gives the shortest and longest time between the marks, or None."""
    if not 0 <= distance_error_m < distance_m:
        raise ValueError("distance must be positive and larger than its error")
    if not 0 <= claim_low_kmh <= claim_high_kmh:
        raise ValueError("the claimed speed range is not valid")

    if frames <= frame_error:
        return SpeedResult("UNDETERMINED", None, None, frames,
                           f"{frames} frames between the marks is too few: more than"
                           f" {frame_error} are needed to give a speed range.",
                           NOT_LATER if frames <= 0 else FEW_FRAMES)

    limits = seconds()
    if limits is None:
        margin = frame_error // 2
        return SpeedResult("UNDETERMINED", None, None, frames,
                           f"The clip needs at least {margin} frames before the first mark"
                           f" and {margin} after the second to give a speed range.",
                           NO_SPARE_FRAMES)
    shortest, longest = limits
    low = (distance_m - distance_error_m) / longest * KMH_PER_MS
    high = (distance_m + distance_error_m) / shortest * KMH_PER_MS
    claim = f"the claimed {claim_low_kmh:.1f} to {claim_high_kmh:.1f} km/h"
    cause = None
    if claim_low_kmh <= low and high <= claim_high_kmh:
        verdict, rule = "SUPPORTED", f"the whole range is inside {claim}"
    elif high < claim_low_kmh or low > claim_high_kmh:
        verdict, rule = "CONTRADICTED", f"the range does not overlap {claim}"
    else:
        cause = PARTIAL
        verdict, rule = "UNDETERMINED", f"the range only partly overlaps {claim}"
    return SpeedResult(verdict, low, high, frames,
                       f"The average speed between the two marks was {low:.1f} to"
                       f" {high:.1f} km/h; {rule}.",
                       cause, shortest, longest)


def action_text(start_frame, end_frame, result, own=False):
    """The result as a custody log action (the column holds 64 characters).

    The claim and distance are not repeated: they are in case.json, which the
    same log already records by hash.
    """
    text = f"{'OWN ' if own else ''}SPEED {result.verdict} f{start_frame}-{end_frame}"
    if result.low is not None:
        text += f" {result.low:.5g}-{result.high:.5g}kmh"
    return text
