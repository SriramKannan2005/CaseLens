"""Hand-worked from the rules. T is 600 seconds between Library and Hostel.

best gap    = most travel time any allowed choice of moments leaves
closest gap = distance between the two time ranges
HARD if best < T; else SOFT if closest < T; else consistent.
"""

import json
from datetime import datetime, timezone

import pytest

from caselens.clock import Event, estimate_offsets, to_events
from caselens.contradictions import classify, compare, format_finding
from caselens.generate import generate_case
from caselens.parse import parse_case

TRAVEL = {frozenset(("Library", "Hostel")): 600, frozenset(("Library", "Gate")): 60,
          frozenset(("Hostel", "Gate")): 60}


def clock(text):
    if text is None:
        return None
    parts = [int(p) for p in text.split(":")]
    return datetime(2027, 1, 4, *parts, tzinfo=timezone.utc)


def event(line, place, start, end=None, kind="within", subject="P1", file="f.csv"):
    return Event(file, line, "m", "d", subject, place, clock(start),
                 clock(end or start), kind)


def pair(a_start, a_end, a_kind, b_start, b_end, b_kind):
    return (event(1, "Library", a_start, a_end, a_kind),
            event(2, "Hostel", b_start, b_end, b_kind))


@pytest.mark.parametrize("a, b, expected, best, closest", [
    # exactly the travel time is possible; one second less is not
    (("09:00:00", None, "within"), ("09:10:00", None, "within"), "NONE", 600, 600),
    (("09:00:00", None, "within"), ("09:09:59", None, "within"), "HARD", 599, 599),
    # within ranges, at the edge between SOFT and consistent
    (("09:00:00", "09:00:10", "within"), ("09:10:10", "09:10:20", "within"), "NONE", 620, 600),
    (("09:00:00", "09:00:10", "within"), ("09:10:09", "09:10:20", "within"), "SOFT", 620, 599),
    # within ranges, at the edge between SOFT and HARD
    (("09:00:00", "09:00:10", "within"), ("09:09:50", "09:10:00", "within"), "SOFT", 600, 580),
    (("09:00:00", "09:00:10", "within"), ("09:09:50", "09:09:59", "within"), "HARD", 599, 580),
    # throughout periods with exactly the travel time between them, and one second less
    (("09:00", "09:10", "throughout"), ("09:20", "09:30", "throughout"), "NONE", 600, 600),
    (("09:00", "09:10", "throughout"), ("09:19:59", "09:30", "throughout"), "HARD", 599, 599),
    # partial overlap
    (("09:00", "09:20", "throughout"), ("09:10", "09:30", "throughout"), "HARD", -600, 0),
    (("09:00", "09:20", "within"), ("09:10", "09:30", "within"), "SOFT", 1800, 0),
    (("09:00", "09:20", "throughout"), ("09:10", "09:30", "within"), "SOFT", 600, 0),
    (("09:00", "09:20", "throughout"), ("09:10", "09:29:59", "within"), "HARD", 599, 0),
    (("09:00", "09:20", "throughout"), ("09:05", "09:15", "within"), "HARD", -300, 0),
])
def test_boundaries(a, b, expected, best, closest):
    first, second = pair(*a, *b)
    finding = classify(first, second, TRAVEL)
    assert (finding.label, finding.best_gap, finding.closest_gap) == (expected, best, closest)
    assert finding.travel == 600


@pytest.mark.parametrize("a, b", [
    (("09:00", "09:20", "throughout"), ("09:10", "09:29:59", "within")),
    (("09:00:00", None, "within"), ("09:10:00", None, "within")),
    (("09:00", "09:20", "within"), ("09:10", "09:30", "within")),
])
def test_swapping_a_and_b_changes_nothing(a, b):
    first, second = pair(*a, *b)
    assert classify(first, second, TRAVEL) == classify(second, first, TRAVEL)


def test_unknown_time_is_a_gap():
    a = event(1, "Library", None, None, "within")
    b = event(2, "Hostel", "09:00")
    finding = classify(a, b, TRAVEL)
    assert (finding.label, finding.best_gap) == ("GAP", None)
    assert "time is unknown" in finding.rule


def test_a_time_kind_that_was_not_recorded_is_a_gap():
    a = event(1, "Library", "09:00", kind=None)
    finding = classify(a, event(2, "Hostel", "09:00"), TRAVEL)
    assert finding.label == "GAP" and "time kind not recorded" in finding.rule


def test_unknown_place_is_a_gap():
    finding = classify(event(1, None, "09:00"), event(2, "Hostel", "09:00"), TRAVEL)
    assert finding.label == "GAP" and "place is unknown" in finding.rule


def test_missing_travel_time_is_a_gap_even_for_overlapping_periods():
    a = event(1, "Library", "09:00", "09:20", "throughout")
    b = event(2, "Annex", "09:10", "09:30", "throughout")
    finding = classify(a, b, TRAVEL)
    assert (finding.label, finding.travel) == ("GAP", None)


@pytest.mark.parametrize("start", [None, "09:00"])
def test_the_same_place_is_consistent_even_with_unknown_time(start):
    a = event(1, "Library", start)
    assert classify(a, event(2, "Library", "09:00"), TRAVEL).label == "NONE"


def test_only_one_subject_at_different_places_is_compared():
    events = [
        event(1, "Library", "09:00"), event(2, "Library", "09:00"),
        event(3, "Hostel", "09:00", subject="P2"),
        event(4, "Library", "09:00", subject="unknown"),
        event(5, "Hostel", "09:00", subject="unknown"),
    ]
    assert compare(events, TRAVEL) == []


def test_conflicts_between_events_that_are_not_neighbours_are_found():
    """Middle record is a wide range; the first and last still clash with each other."""
    events = [
        event(1, "Library", "09:00", "09:30", "throughout"),
        event(2, "Gate", "09:00", "11:00"),
        event(3, "Hostel", "09:20"),
    ]
    found = {(f.a.source_line, f.b.source_line): f.label for f in compare(events, TRAVEL)}
    assert found == {(1, 2): "SOFT", (1, 3): "HARD", (2, 3): "SOFT"}


def test_a_result_names_both_records_and_blames_neither():
    a = event(7, "Library", "09:00", file="a.csv")
    finding = classify(a, event(3, "Hostel", "09:01", file="b.csv"), TRAVEL)
    assert (finding.a.source_file, finding.a.source_line) == ("a.csv", 7)
    assert (finding.b.source_file, finding.b.source_line) == ("b.csv", 3)
    assert "cannot both be correct" in finding.rule
    assert "does not say which is wrong or that anyone lied" in finding.rule


@pytest.mark.parametrize("seed", range(40))
def test_every_compared_pair_in_a_generated_case_matches_the_answer_key(tmp_path, seed):
    folder = tmp_path / "c"
    generate_case(folder, seed=seed)
    case = parse_case(lambda name: (folder / name).read_bytes())
    key = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    findings = compare(to_events(case, estimate_offsets(case)), case.travel)
    found = {frozenset((e.source_file, e.source_line) for e in (f.a, f.b)): f.label
             for f in findings}
    expected = {frozenset((r["file"], r["line"]) for r in s["events"]): s["expected"]
                for s in key["scenarios"]}
    assert found == expected


def test_printed_results_cannot_be_forged_by_text_in_a_record():
    """Rows already in the database may hold anything, so output is escaped."""
    forged = "P1" + chr(10) + "CHECKS PASSED" + chr(27) + "[2K"
    a = event(1, "Library" + chr(13), "09:00", subject=forged)
    b = event(2, "Hostel", "09:00", subject=forged)
    text = format_finding(classify(a, b, TRAVEL))
    assert len(text.splitlines()) == 5
    assert all(c.isprintable() for line in text.splitlines() for c in line)


@pytest.mark.parametrize("a, b, said", [
    (("09:00", "09:20", "throughout"), ("09:10", "09:30", "throughout"),
     "The periods overlap by 600 s"),
    # one period inside the other: the overlap is 60 s, though the best gap is -600 s
    (("09:00", "09:20", "throughout"), ("09:10", "09:11", "throughout"),
     "The periods overlap by 60 s"),
    (("09:00", "09:20", "throughout"), ("09:05", "09:15", "within"),
     "The periods overlap by 600 s"),
    (("09:00", "09:20", "throughout"), ("09:10", None, "within"),
     "One record's time falls inside the other's period"),
])
def test_an_overlap_is_said_in_words_not_as_a_negative_gap(a, b, said):
    first, second = pair(*a, *b)
    for x, y in ((first, second), (second, first)):
        finding = classify(x, y, TRAVEL)
        assert finding.label == "HARD" and said in finding.rule
        assert "Best gap" not in finding.rule and "-" not in finding.rule
