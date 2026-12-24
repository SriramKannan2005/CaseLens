"""Average speed between two marks, worked by hand.

speed low  = (distance - error) / ((frames + 2) / fps)
speed high = (distance + error) / ((frames - 2) / fps)
With 100 m, no distance error, 10 fps and 52 frames: high is exactly 72 km/h.
"""

import pytest

from caselens.speed import action_text, check_speed


def check(claim_low, claim_high, start=0, end=52, fps=10, distance=100.0, error=0.0):
    return check_speed(start, end, fps, distance, error, claim_low, claim_high)


def test_the_range_allows_one_frame_on_each_mark_and_the_distance_error():
    result = check(0, 500, start=10, end=62, error=5.0)
    assert result.frames == 52
    assert result.low == pytest.approx(95 / 5.4 * 3.6)
    assert result.high == pytest.approx(105 / 5.0 * 3.6)


@pytest.mark.parametrize("claim, verdict", [
    ((60.0, 80.0), "SUPPORTED"),      # whole speed range inside the claim
    ((66.0, 72.0), "SUPPORTED"),      # claim ends exactly at the highest speed
    ((60.0, 71.9), "UNDETERMINED"),   # a little of the range is outside
    ((70.0, 90.0), "UNDETERMINED"),   # partial overlap
    ((72.0, 90.0), "UNDETERMINED"),   # touching at one value still overlaps
    ((72.1, 90.0), "CONTRADICTED"),
    ((30.0, 60.0), "CONTRADICTED"),
    ((70.0, 70.0), "UNDETERMINED"),   # a single-value claim gets no tolerance
])
def test_verdicts(claim, verdict):
    assert check(*claim).verdict == verdict


@pytest.mark.parametrize("end", [2, 1, 0, -5])
def test_two_frames_or_fewer_is_undetermined_with_no_range(end):
    result = check(0, 1000, end=end)
    assert (result.verdict, result.low, result.high) == ("UNDETERMINED", None, None)


def test_three_frames_gives_a_range():
    assert check(0, 100000, end=3).high == pytest.approx(100 / 0.1 * 3.6)


def test_the_result_says_average_speed_and_gives_the_rule():
    result = check(60, 80)
    assert "average speed between the two marks" in result.reason
    assert "66.7" in result.reason and "72.0" in result.reason


@pytest.mark.parametrize("change", [
    {"fps": 0}, {"distance": 0}, {"error": -1}, {"error": 100.0},
])
def test_impossible_inputs_are_refused(change):
    with pytest.raises(ValueError):
        check(10, 20, **change)


def test_a_backwards_claim_is_refused():
    with pytest.raises(ValueError):
        check(20, 10)


def test_one_frame_per_mark_is_the_rule_and_two_is_only_a_sensitivity_setting():
    main = check_speed(0, 52, 10, 100.0, 0.0, 66, 73)
    wider = check_speed(0, 52, 10, 100.0, 0.0, 66, 73, mark_error_frames=2)
    assert main.high == pytest.approx(100 / 5.0 * 3.6)  # (52 - 2) / 10
    assert wider.high == pytest.approx(100 / 4.8 * 3.6)  # (52 - 4) / 10
    assert wider.low == pytest.approx(100 / 5.6 * 3.6)
    assert (main.verdict, wider.verdict) == ("SUPPORTED", "UNDETERMINED")


@pytest.mark.parametrize("frames, ranged", [(4, False), (5, True)])
def test_the_too_few_frames_limit_follows_the_setting(frames, ranged):
    result = check_speed(0, frames, 10, 100.0, 0.0, 0, 9000, mark_error_frames=2)
    assert (result.low is not None) == ranged


def test_the_custody_action_names_verdict_frames_and_range_within_the_column():
    result = check_speed(10, 62, 25, 20, 0.5, 30, 40)
    assert action_text(10, 62, result) == f"SPEED {result.verdict} f10-62 {result.low:.5g}-{result.high:.5g}kmh"
    assert action_text(10, 11, check_speed(10, 11, 25, 20, 0.5, 30, 40)) == "SPEED UNDETERMINED f10-11"
    widest = check_speed(2996, 2999, 120, 99999, 0.5, 30, 40)
    assert len(action_text(2996, 2999, widest)) <= 64
