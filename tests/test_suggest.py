"""What could help settle a GAP, SOFT or UNDETERMINED result, and why."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from caselens.clock import Event, Offset, estimate_offsets, to_events
from caselens.contradictions import classify, compare
from caselens.generate import generate_case
from caselens.parse import SpeedCheck, parse_case
from caselens.speed import check_speed, check_timed_speed
from caselens.suggest import CASE_NOTES, SPEED_NOTES, is_wide, suggest_pair, suggest_speed

NINE = datetime(2027, 1, 4, 9, tzinfo=timezone.utc)
TRAVEL = {frozenset(("Library", "Hostel")): 600}
OFFSETS = [Offset("gate.csv", "reference", 0, 0), Offset("cctv.csv", "estimated", -10, 10),
           Offset("one.csv", "unchecked", -10, 10), Offset("none.csv", "no shared events", None, None),
           Offset("split.csv", "disagreeing", None, None), Offset("said.txt", "stated", None, None)]


def event(file, line, place, start=0, seconds=10, kind="within"):
    first = None if start is None else NINE + timedelta(seconds=start)
    last = None if start is None else first + timedelta(seconds=seconds)
    return Event(file, line, "m", "d", "P1", place, first, last, kind)


GATE = event("gate.csv", 2, "Library")


def suggested(a, b=GATE, travel=TRAVEL):
    return suggest_pair(classify(a, b, travel), OFFSETS)


def text(suggestions):
    return "\n".join(f"{s.what} | {s.why}" for s in suggestions)


# GAP

@pytest.mark.parametrize("other, word", [
    (event("said.txt", 3, None), "names the place"),
    (event("said.txt", 3, "Hostel", None), "without suggesting a time"),
    (event("none.csv", 3, "Hostel", None), "recorded by both none.csv and the reference clock"),
    (event("split.csv", 3, "Hostel", None), "matched correctly"),
    (event("said.txt", 3, "Annex"), "Measure the shortest possible travel time"),
    (event("said.txt", 3, "Hostel", kind=None), "whole period or at one moment"),
])
def test_each_gap_reason_has_its_own_suggestion(other, word):
    found = suggested(other)
    assert len(found) == 1 and word in found[0].what and found[0].why


def test_every_missing_item_is_named_not_only_the_first():
    found = suggested(event("said.txt", 3, None, None), event("none.csv", 4, None, None))
    assert len(found) == 4
    assert "said.txt line 3" in text(found) and "none.csv line 4" in text(found)


def test_one_clock_problem_shared_by_both_records_is_said_once():
    found = suggested(event("split.csv", 3, "Hostel", None), event("split.csv", 4, "Library", None))
    assert len(found) == 1


# SOFT

@pytest.mark.parametrize("seconds, kind, wide", [
    (0, "within", False), (10, "within", False), (11, "within", True), (600, "throughout", False)])
def test_wide_means_a_within_range_longer_than_the_reading_error_leaves(seconds, kind, wide):
    assert is_wide(event("said.txt", 3, "Hostel", 0, seconds, kind)) is wide


def test_an_unknown_time_is_not_wide():
    assert not is_wide(event("said.txt", 3, "Hostel", None))


def soft(file, seconds=1200, **more):
    finding = classify(event(file, 3, "Hostel", 0, seconds, **more), GATE, TRAVEL)
    assert finding.label == "SOFT"
    return suggest_pair(finding, OFFSETS)


def test_a_wide_statement_asks_for_a_timed_record():
    found = soft("said.txt")
    assert len(found) == 2 and "timed record of the same event" in found[0].what
    assert "said.txt line 3" in found[0].what and "gate.csv" not in text(found)


def test_a_wide_device_time_asks_for_the_reference_clock():
    found = soft("cctv.csv")
    assert len(found) == 2 and "on the reference clock" in found[0].what
    assert "cannot narrow" in found[0].why


def test_an_unchecked_offset_also_asks_for_a_second_shared_event():
    found = soft("one.csv")
    assert len(found) == 3 and "second event" in found[1].what
    assert "does not narrow" in found[1].why


def test_a_single_moment_and_a_whole_period_are_never_asked_to_be_narrowed():
    moment = event("said.txt", 3, "Hostel", 300, 0)
    period = event("said.txt", 4, "Hostel", 300, 300, "throughout")
    wide = event("said.txt", 5, "Library", 0, 1200)
    for other in (moment, period):
        finding = classify(other, wide, TRAVEL)
        assert finding.label == "SOFT"
        found = text(suggest_pair(finding, OFFSETS))
        assert "line 5" in found and f"line {other.source_line}" not in found


def test_travel_time_advice_is_last_blind_and_states_no_thresholds():
    last = soft("said.txt")[-1]
    assert last.what == ("Check how the travel time was measured; if re-measuring, do it"
                         " without looking at this result.")
    assert not re.search(r"\d", last.what + last.why)
    assert "HARD" not in last.why and "consistent" not in last.why


def test_a_soft_pair_with_nothing_wide_gets_only_the_travel_time_advice():
    finding = classify(event("gate.csv", 3, "Hostel", 600), GATE, TRAVEL)
    assert finding.label == "SOFT" and len(suggest_pair(finding, OFFSETS)) == 1


def test_hard_and_consistent_pairs_get_no_suggestion():
    for start, label in ((60, "HARD"), (6000, "NONE")):
        finding = classify(event("said.txt", 3, "Hostel", start), GATE, TRAVEL)
        assert finding.label == label and suggest_pair(finding, OFFSETS) == []


# Speed

def speed(start=0, end=50, distance=20.0, error=0.1, claim=(30, 37), times=None):
    check = SpeedCheck("v", distance, error, *claim)
    if times:
        result = check_timed_speed(start, end, times, distance, error, *claim)
    else:
        result = check_speed(start, end, 25, distance, error, *claim)
    return result, suggest_speed(result, check)


@pytest.mark.parametrize("end", [0, -3])
def test_a_second_frame_that_is_not_later_asks_for_the_picks_to_be_checked(end):
    result, found = speed(end=end)
    assert result.verdict == "UNDETERMINED"
    assert len(found) == 1 and "Check the two picked frames" in found[0].what


def test_too_few_frames_asks_for_marks_whose_distance_is_measured():
    _, found = speed(end=2)
    assert len(found) == 1 and "further apart" in found[0].what
    assert "new distance must be measured" in found[0].what


def test_missing_spare_frames_asks_for_the_untrimmed_clip():
    _, found = speed(start=1, end=30, times=[n / 25 for n in range(40)])
    assert len(found) == 1 and "untrimmed" in found[0].what


def test_partial_overlap_names_the_larger_part_of_the_uncertainty():
    result, frames = speed()
    assert result.verdict == "UNDETERMINED"
    assert len(frames) == 1 and "new distance must be measured" in frames[0].what
    result, distance = speed(error=2.0, claim=(36, 60))
    assert result.verdict == "UNDETERMINED"
    assert len(distance) == 1 and "more precisely" in distance[0].what


def test_a_claim_narrower_than_the_range_cannot_be_supported_and_is_not_questioned():
    _, found = speed(claim=(36, 36))
    assert len(found) == 2
    assert "this footage cannot support the claim" in found[1].what
    assert "ask" not in text(found).lower()


def test_supported_and_contradicted_get_no_suggestion():
    for claim, verdict in (((10, 90), "SUPPORTED"), ((80, 90), "CONTRADICTED")):
        result, found = speed(claim=claim)
        assert result.verdict == verdict and found == []


# Everything

def test_the_notes_state_the_reading_error_and_the_separate_custody_log():
    assert "5 s" in " ".join(CASE_NOTES) and "cannot be narrowed" in " ".join(CASE_NOTES)
    for notes in (CASE_NOTES, SPEED_NOTES):
        assert "new case id" in " ".join(notes)
        assert "does not link to this one" in " ".join(notes)


@pytest.mark.parametrize("jitter", [5, 30])
@pytest.mark.parametrize("seed", range(20))
def test_generated_cases_get_a_suggestion_exactly_where_one_is_needed(tmp_path, seed, jitter):
    generate_case(tmp_path / "c", seed=seed, jitter=jitter)
    case = parse_case(lambda name: (tmp_path / "c" / name).read_bytes())
    offsets = estimate_offsets(case)
    for finding in compare(to_events(case, offsets), case.travel):
        found = suggest_pair(finding, offsets)
        assert bool(found) == (finding.label in ("GAP", "SOFT")), finding
        for word in ("guilt", "innocen", "liar", "lied", "will settle", "will prove"):
            assert word not in text(found).lower()
