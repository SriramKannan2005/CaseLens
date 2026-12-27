import csv
import json
from datetime import datetime, timedelta

import pytest

from caselens.generate import generate_boundary_case, generate_case
from caselens.parse import parse_case

ZONES = {"Asia/Kolkata": timedelta(hours=5, minutes=30), "UTC": timedelta(0)}


def load(folder):
    case = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    key = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    travel = {}
    with open(folder / case["travel_table"], newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            travel[frozenset((row["from"], row["to"]))] = int(row["min_seconds"])
    return case, key, travel


def read_record(folder, case, key, ref):
    """Return (subject, location, start, end) in UTC with the true clock offset removed."""
    source = next(s for s in case["sources"] if s["file"] == ref["file"])
    lines = (folder / ref["file"]).read_text(encoding="utf-8").splitlines()
    line = lines[ref["line"] - 1]
    zone = ZONES[source["timezone"]]
    offset = timedelta(seconds=key["clock_offsets_seconds"][ref["file"]])

    def utc(text, fmt):
        return datetime.strptime(text, fmt) - zone - offset

    if source["kind"] == "csv":
        row = dict(zip(lines[0].split(","), next(csv.reader([line]))))
        at = utc(row["time"], "%Y-%m-%d %H:%M:%S")
        return row["subject"], row["location"], at, at

    when, _, subject, location, _ = [part.strip() for part in line.split("|")]
    if when == "unknown":
        return subject, location, None, None
    start, end = when.split(" - ")
    day = start[:10]
    return (subject, location, utc(start, "%Y-%m-%d %H:%M"),
            utc(f"{day} {end}", "%Y-%m-%d %H:%M"))


def scenario(folder, name):
    case, key, travel = load(folder)
    item = next(s for s in key["scenarios"] if s["id"] == name)
    first, second = (read_record(folder, case, key, r) for r in item["events"])
    needed = travel.get(frozenset((first[1], second[1])))
    return item, first, second, needed


def corrected_gap(first, second):
    """Longest time available to travel between the two records, in seconds."""
    return (second[3] - first[2]).total_seconds()


def shortest_gap(first, second):
    return (second[2] - first[3]).total_seconds()


@pytest.fixture(params=[1, 2, 3, 42, 2027])
def folder(request, tmp_path):
    generate_case(tmp_path / "case", seed=request.param)
    return tmp_path / "case"


def snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_same_seed_gives_identical_files(tmp_path):
    generate_case(tmp_path / "a", seed=7)
    generate_case(tmp_path / "b", seed=7)
    assert snapshot(tmp_path / "a") == snapshot(tmp_path / "b")


def test_different_seed_gives_different_files(tmp_path):
    generate_case(tmp_path / "a", seed=7)
    generate_case(tmp_path / "b", seed=8)
    assert snapshot(tmp_path / "a") != snapshot(tmp_path / "b")


def test_refuses_to_write_into_a_folder_that_has_files(tmp_path):
    (tmp_path / "keep.txt").write_text("existing")
    with pytest.raises(FileExistsError):
        generate_case(tmp_path, seed=1)


def test_case_is_labelled_simulated_and_lists_existing_files(folder):
    case, key, _ = load(folder)
    assert case["simulated"] is True
    assert key["simulated"] is True
    for source in case["sources"]:
        assert (folder / source["file"]).is_file()
    assert "answer_key.json" not in [s["file"] for s in case["sources"]]


def test_both_events_of_a_scenario_are_about_its_subject_in_two_places(folder):
    _, key, _ = load(folder)
    assert [s["id"] for s in key["scenarios"]] == [
        "hard", "soft", "consistent", "raw_misleading", "gap_travel", "gap_time",
        "overlap_throughout", "overlap_within", "gap_place"]
    for item in key["scenarios"]:
        _, first, second, _ = scenario(folder, item["id"])
        assert first[0] == second[0] == item["subject"]
        assert first[1] != second[1]


def test_hard_scenario_is_impossible_even_with_full_jitter(folder):
    item, first, second, needed = scenario(folder, "hard")
    assert item["expected"] == "HARD"
    assert corrected_gap(first, second) + 10 < needed


def test_soft_scenario_sits_within_clock_uncertainty_of_the_travel_time(folder):
    item, first, second, needed = scenario(folder, "soft")
    assert item["expected"] == "SOFT"
    assert abs(corrected_gap(first, second) - needed) <= 12


def test_consistent_scenario_leaves_enough_time(folder):
    item, first, second, needed = scenario(folder, "consistent")
    assert item["expected"] == "NONE"
    assert shortest_gap(first, second) - 10 > needed


def test_raw_misleading_scenario_only_looks_impossible_before_correction(folder):
    item, first, second, needed = scenario(folder, "raw_misleading")
    _, key, _ = load(folder)
    offsets = [key["clock_offsets_seconds"][r["file"]] for r in item["events"]]
    raw_gap = corrected_gap(first, second) + offsets[1] - offsets[0]
    assert item["expected"] == "NONE"
    assert raw_gap < needed < corrected_gap(first, second) - 10


def test_gap_scenarios_lack_a_travel_time_or_an_event_time(folder):
    item, _, _, needed = scenario(folder, "gap_travel")
    assert item["expected"] == "GAP" and needed is None
    item, first, second, needed = scenario(folder, "gap_time")
    assert item["expected"] == "GAP" and needed is not None
    assert None in (first[2], second[2])


@pytest.mark.parametrize("name, kind, expected", [
    ("overlap_throughout", "throughout", "HARD"), ("overlap_within", "within", "SOFT")])
def test_overlapping_statements_name_two_places(folder, name, kind, expected):
    item, first, second, needed = scenario(folder, name)
    lines = (folder / "statements.txt").read_text(encoding="utf-8").splitlines()
    assert [lines[r["line"] - 1].split("|")[1].strip() for r in item["events"]] == [kind, kind]
    assert item["expected"] == expected and needed is not None
    assert first[2] < second[2] < first[3] < second[3]  # partial overlap
    assert (second[3] - first[2]).total_seconds() > needed  # enough if only moments


def test_unknown_place_scenario(folder):
    item, first, second, _ = scenario(folder, "gap_place")
    assert item["expected"] == "GAP" and "unknown" in (first[1], second[1])


def test_each_drifting_clock_shares_events_with_the_reference(folder):
    case, key, _ = load(folder)

    def by_ref(name):
        with open(folder / name, newline="", encoding="utf-8") as f:
            return {row["ref"]: row for row in csv.DictReader(f) if row["ref"]}

    zones = {s["file"]: ZONES[s["timezone"]] for s in case["sources"]}
    reference = by_ref(key["reference_source"])
    for name in ("cctv_log.csv", "phone_log.csv"):
        other = by_ref(name)
        shared = reference.keys() & other.keys()
        assert len(shared) >= 3
        for ref in shared:
            a, b = reference[ref], other[ref]
            assert (a["subject"], a["location"]) == (b["subject"], b["location"])
            fmt = "%Y-%m-%d %H:%M:%S"
            seen = (datetime.strptime(b["time"], fmt) - zones[name]) - (
                datetime.strptime(a["time"], fmt) - zones[key["reference_source"]])
            error = seen.total_seconds() - key["clock_offsets_seconds"][name]
            assert abs(error) <= 2 * key["jitter_seconds"]


def test_near_boundary_cases_plant_true_gaps_on_both_sides_of_the_travel_time(tmp_path):
    generate_boundary_case(tmp_path / "c", seed=1000, jitter=0)
    key = json.loads((tmp_path / "c" / "answer_key.json").read_text(encoding="utf-8"))
    offsets = key["clock_offsets_seconds"]
    case = parse_case(lambda name: (tmp_path / "c" / name).read_bytes())
    shown = {(r.source_file, r.source_line): r for r in case.records}
    assert len(key["pairs"]) == 75
    assert len({p["subject"] for p in key["pairs"]}) == 75
    assert {p["true_gap_seconds"] - p["travel_seconds"] for p in key["pairs"]} == set(
        range(-60, 61, 5))
    assert "label" not in json.dumps(key) and "expected" not in json.dumps(key)
    for p in key["pairs"]:  # with no noise, removing the true offset gives the true gap
        a, b = (shown[(e["file"], e["line"])] for e in p["events"])
        true = [r.shown_start.timestamp() - offsets[r.source_file] for r in (a, b)]
        assert true[1] - true[0] == p["true_gap_seconds"]
        assert case.travel[frozenset((a.location, b.location))] == p["travel_seconds"]
        assert a.subject == b.subject == p["subject"]
