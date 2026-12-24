"""Clock offsets as ranges, worked out from events two sources both saw."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from caselens.clock import estimate_offsets, to_events
from caselens.generate import generate_case
from caselens.parse import Case, Record, Source, parse_case

START = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


def at(seconds):
    return START + timedelta(seconds=seconds)


def record(file, line, seconds, ref=""):
    when = None if seconds is None else at(seconds)
    return Record(file, line, "m", "d", "P1", "Library", when, when, ref, "within")


def case_with(*differences, extra=()):
    """A reference clock and a camera that is off by each given difference."""
    records = list(extra)
    for i, difference in enumerate(differences):
        records.append(record("ref.csv", i + 2, i * 600, f"S{i}"))
        records.append(record("cam.csv", i + 2, i * 600 + difference, f"S{i}"))
    sources = [Source("ref.csv", "csv", "UTC", "access"), Source("cam.csv", "csv", "UTC", "cctv"),
               Source("said.txt", "text", "UTC", "statement")]
    return Case("test", "ref.csv", sources, records, {}, [])


def offset_of(case, name="cam.csv"):
    return next(o for o in estimate_offsets(case) if o.source == name)


def event(case, file, line):
    events = to_events(case, estimate_offsets(case))
    found = next(e for e in events if (e.source_file, e.source_line) == (file, line))
    return found.start_time, found.end_time


def test_range_is_smallest_difference_minus_10_to_largest_plus_10():
    offset = offset_of(case_with(-300, -294, -297))
    assert (offset.status, offset.low, offset.high) == ("estimated", -310, -284)
    assert [(s.ref, s.source_line, s.reference_line, s.difference) for s in offset.shared] == [
        ("S0", 2, 2, -300), ("S1", 3, 3, -294), ("S2", 4, 4, -297)]


def test_a_corrected_reading_gets_another_5_seconds_each_way():
    case = case_with(-300, -294, extra=[record("cam.csv", 90, 1000)])
    # offset -310..-284; true = shown - offset, then 5 seconds either side
    assert event(case, "cam.csv", 90) == (at(1000 + 284 - 5), at(1000 + 310 + 5))


def test_reference_readings_get_5_seconds_each_way():
    assert event(case_with(0), "ref.csv", 2) == (at(-5), at(5))


def test_a_spread_of_exactly_20_seconds_still_fits():
    offset = offset_of(case_with(100, 120))
    assert (offset.status, offset.low, offset.high) == ("estimated", 90, 130)


def test_a_spread_over_20_seconds_gives_unknown_times_not_a_wider_range():
    case = case_with(100, 121)
    offset = offset_of(case)
    assert (offset.status, offset.low, offset.high) == ("disagreeing", None, None)
    assert "21" in offset.message and len(offset.shared) == 2
    assert event(case, "cam.csv", 2) == (None, None)
    assert event(case, "ref.csv", 2) != (None, None)


def test_a_source_with_no_shared_events_gets_unknown_times():
    case = case_with(extra=[record("cam.csv", 2, 50)])
    assert offset_of(case).status == "no shared events"
    assert event(case, "cam.csv", 2) == (None, None)


def test_statements_keep_their_stated_range():
    said = Record("said.txt", 1, "statement", "d", "P1", "Library", at(0), at(300))
    unknown = Record("said.txt", 2, "statement", "d", "P1", "Library", None, None)
    case = case_with(100, extra=[said, unknown])
    assert offset_of(case, "said.txt").status == "stated"
    assert event(case, "said.txt", 1) == (at(0), at(300))
    assert event(case, "said.txt", 2) == (None, None)


@pytest.mark.parametrize("seed", range(40))
def test_the_planted_clock_offset_is_always_inside_the_estimated_range(tmp_path, seed):
    generate_case(tmp_path / "c", seed=seed)
    case = parse_case(lambda name: (tmp_path / "c" / name).read_bytes())
    key = json.loads((tmp_path / "c" / "answer_key.json").read_text(encoding="utf-8"))
    for name in ("cctv_log.csv", "phone_log.csv"):
        offset = offset_of(case, name)
        assert offset.status == "estimated"
        assert offset.low <= key["clock_offsets_seconds"][name] <= offset.high


def test_an_offset_from_a_single_shared_event_is_unchecked():
    case = case_with(100, extra=[record("cam.csv", 90, 1000)])
    offset = offset_of(case)
    assert (offset.status, offset.low, offset.high) == ("unchecked", 90, 110)
    assert "nothing to check it against" in offset.message
    assert event(case, "cam.csv", 90) == (at(1000 - 110 - 5), at(1000 - 90 + 5))


def test_without_ranges_the_middle_offset_is_applied_with_no_margin():
    case = case_with(100, 110, extra=[record("cam.csv", 90, 1000)])
    events = to_events(case, estimate_offsets(case), mode="point")
    found = next(e for e in events if e.source_line == 90)
    assert found.start_time == found.end_time == at(1000 - 105)


def test_raw_mode_leaves_clock_readings_as_shown():
    case = case_with(100, 200, extra=[record("cam.csv", 90, 1000)])
    events = to_events(case, estimate_offsets(case), mode="raw")
    found = next(e for e in events if e.source_line == 90)
    assert found.start_time == found.end_time == at(1000)


def test_the_single_offset_baseline_commits_even_when_shared_events_disagree():
    case = case_with(100, 101, 200, extra=[record("cam.csv", 90, 1000)])
    assert offset_of(case).status == "disagreeing"
    assert event(case, "cam.csv", 90) == (None, None)  # the method abstains
    events = to_events(case, estimate_offsets(case), mode="point")
    found = next(e for e in events if e.source_line == 90)
    assert found.start_time == found.end_time == at(1000 - 101)  # the median


def test_the_single_offset_baseline_has_nothing_to_use_without_shared_events():
    case = case_with(extra=[record("cam.csv", 90, 1000)])
    events = to_events(case, estimate_offsets(case), mode="point")
    found = next(e for e in events if e.source_line == 90)
    assert found.start_time is None and found.end_time is None
