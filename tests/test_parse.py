"""Reading a case folder and converting local times to UTC. No database needed."""

import json
from datetime import datetime, timezone

import pytest

from caselens.generate import generate_case
from caselens.parse import CaseError, Problem, parse_case


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


def parse(folder):
    return parse_case(lambda name: (folder / name).read_bytes())


def problems(folder):
    with pytest.raises(CaseError) as error:
        parse(folder)
    return [(p.file, p.line, p.message) for p in error.value.problems]


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def replace_line(folder, name, number, text):
    lines = (folder / name).read_text(encoding="utf-8").splitlines()
    lines[number - 1] = text
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def edit_case_json(folder, change):
    path = folder / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    change(case)
    path.write_text(json.dumps(case), encoding="utf-8")


def record(case, name, line):
    return next(r for r in case.records if (r.source_file, r.source_line) == (name, line))


def test_local_times_become_utc_and_keep_their_file_and_line(folder):
    replace_line(folder, "gate_access.csv", 2, "2027-01-04 09:00:05,P9,Library,Badge read,")
    replace_line(folder, "phone_log.csv", 2, "2027-01-04 03:30:05,P9,Library,Fix,")
    case = parse(folder)
    gate, phone = record(case, "gate_access.csv", 2), record(case, "phone_log.csv", 2)
    assert gate.shown_start == gate.shown_end == utc(2027, 1, 4, 3, 30, 5)  # IST
    assert phone.shown_start == utc(2027, 1, 4, 3, 30, 5)  # already UTC
    assert (gate.module, gate.subject, gate.location) == ("access_log", "P9", "Library")


def test_statements_keep_their_range_and_unknown_stays_unknown(folder):
    replace_line(folder, "statements.txt", 3,
                 "2027-01-04 11:00 - 11:05 | throughout | P3 | Canteen | tea | and a snack")
    case = parse(folder)
    stated = record(case, "statements.txt", 3)
    assert (stated.shown_start, stated.shown_end) == (utc(2027, 1, 4, 5, 30), utc(2027, 1, 4, 5, 35))
    assert stated.description == "tea | and a snack"
    unknown = record(case, "statements.txt", 4)
    assert (unknown.shown_start, unknown.shown_end) == (None, None)


def test_travel_times_are_read(folder):
    case = parse(folder)
    assert case.travel[frozenset(("Main Gate", "Library"))] == 420


@pytest.mark.parametrize("line", [
    "2027-01-04 11:00 - 11:05 | P3 | Canteen | tea",  # the old form
    "2027-01-04 11:00 - 11:05 | probably | P3 | Canteen | tea",
    "2027-01-04 11:00 - 11:05 |  | P3 | Canteen | tea | more",
])
def test_a_statement_must_say_throughout_or_within(folder, line):
    replace_line(folder, "statements.txt", 3, line)
    assert [(f, n) for f, n, m in problems(folder) if "throughout" in m or "parts" in m] == [
        ("statements.txt", 3)]


def test_clock_readings_are_within_and_statements_say_which(folder):
    replace_line(folder, "statements.txt", 3,
                 "2027-01-04 11:00 - 11:05 | throughout | P3 | Canteen | tea")
    case = parse(folder)
    assert record(case, "gate_access.csv", 2).time_kind == "within"
    assert record(case, "statements.txt", 3).time_kind == "throughout"


def test_a_place_written_as_unknown_is_stored_empty(folder):
    replace_line(folder, "gate_access.csv", 2, "2027-01-04 09:00:05,P9,Unknown,Badge read,")
    replace_line(folder, "statements.txt", 3,
                 "2027-01-04 11:00 - 11:05 | within | P3 | unknown | somewhere")
    case = parse(folder)
    assert record(case, "gate_access.csv", 2).location is None
    assert record(case, "statements.txt", 3).location is None


@pytest.mark.parametrize("row", ["Main Gate,Library,0", "unknown,Library,60"])
def test_a_travel_time_needs_two_known_places_and_at_least_a_second(folder, row):
    replace_line(folder, "travel_times.csv", 2, row)
    assert [(f, n) for f, n, _ in problems(folder)] == [("travel_times.csv", 2)]


def test_the_answer_key_is_never_read(folder):
    read = []
    parse_case(lambda name: read.append(name) or (folder / name).read_bytes())
    assert "answer_key.json" not in read


def test_every_bad_row_in_every_file_is_listed(folder):
    replace_line(folder, "gate_access.csv", 3, "yesterday,P1,Library,Badge read,")
    replace_line(folder, "gate_access.csv", 4, "2027-01-04 09:00:00,,Library,Badge read,")
    replace_line(folder, "cctv_log.csv", 2, "2027-01-04 09:00:00,P1,Library")
    replace_line(folder, "statements.txt", 3, "2027-01-04 11:05 - 11:00 | within | P3 | Canteen | tea")
    replace_line(folder, "travel_times.csv", 2, "Main Gate,Library,-5")
    found = problems(folder)
    assert [(f, n) for f, n, _ in found] == [
        ("travel_times.csv", 2), ("gate_access.csv", 3), ("gate_access.csv", 4),
        ("cctv_log.csv", 2), ("statements.txt", 3)]


@pytest.mark.parametrize("name, line, text, word", [
    ("gate_access.csv", 1, "time,subject,location,note,ref", "columns"),
    ("statements.txt", 3, "half past ten | within | P3 | Canteen | tea", "time"),
    ("statements.txt", 3, "2027-01-04 11:00 - 11:05 | within | P3 | tea", "parts"),
    ("travel_times.csv", 3, "Main Gate,Library,420", "twice"),
    ("gate_access.csv", 2, "2027-01-04 09:00:00," + "P" * 129 + ",Library,Badge,", "long"),
])
def test_bad_content_is_reported(folder, name, line, text, word):
    replace_line(folder, name, line, text)
    assert any(f == name and word in m for f, _, m in problems(folder))


def test_the_same_ref_twice_in_one_file_is_reported(folder):
    replace_line(folder, "gate_access.csv", 2, "2027-01-04 08:00:00,V1,Main Gate,Badge,SYNC-2")
    assert any("SYNC-2" in m for _, _, m in problems(folder))


def test_a_ref_naming_a_different_event_than_the_reference_is_reported(folder):
    lines = (folder / "cctv_log.csv").read_text(encoding="utf-8").splitlines()
    number = next(i for i, text in enumerate(lines, 1) if text.endswith(",SYNC-1"))
    replace_line(folder, "cctv_log.csv", number,
                 "2027-01-04 07:58:00,SOMEONE,Main Gate,Camera sighting,SYNC-1")
    assert any(f == "cctv_log.csv" and n == number and "SYNC-1" in m
               for f, n, m in problems(folder))


def test_the_case_keeps_its_own_name(folder):
    assert parse(folder).name == "SIMULATED case (seed 1)"


def test_a_missing_file_is_reported(folder):
    (folder / "phone_log.csv").unlink()
    assert [f for f, _, _ in problems(folder)] == ["phone_log.csv"]


def test_a_file_that_is_not_utf8_is_reported(folder):
    (folder / "statements.txt").write_bytes(b"\xff\xfe\x00bad")
    assert [f for f, _, _ in problems(folder)] == ["statements.txt"]


@pytest.mark.parametrize("change, word", [
    (lambda c: c.pop("simulated"), "simulated"),
    (lambda c: c["sources"][0].update(timezone="Mars/Olympus"), "time zone"),
    (lambda c: c["sources"][0].update(kind="video"), "kind"),
    (lambda c: c.update(reference_source="statements.txt"), "reference"),
    (lambda c: c["sources"].append(dict(c["sources"][0])), "twice"),
    (lambda c: c.pop("sources"), "sources"),
])
def test_a_bad_case_file_is_reported(folder, change, word):
    edit_case_json(folder, change)
    assert any(f == "case.json" and word in m for f, _, m in problems(folder))


@pytest.mark.parametrize("alias", [
    "./gate_access.csv", "gate_access.csv/", ".\\gate_access.csv", "GATE_ACCESS.CSV",
    "gate_access.csv.", "gate_access.csv ", "gate_access.csv::$DATA", "x/../gate_access.csv"])
def test_one_file_cannot_be_listed_again_under_another_spelling(folder, alias):
    """Its events would be counted twice."""
    edit_case_json(folder, lambda c: c["sources"].append(dict(c["sources"][0], file=alias)))
    found = problems(folder)
    assert found and all(f == "case.json" for f, _, _ in found)


@pytest.mark.parametrize("wall_time, word", [
    ("2027-03-28 01:30:00", "does not exist"),  # clocks jump forward
    ("2027-10-31 01:30:00", "twice"),           # clocks fall back
])
def test_a_local_time_that_daylight_saving_makes_unclear_is_reported(folder, wall_time, word):
    edit_case_json(folder, lambda c: c["sources"][0].update(timezone="Europe/London"))
    replace_line(folder, "gate_access.csv", 2, f"{wall_time},P1,Library,Badge,")
    assert any(n == 2 and word in m for _, n, m in problems(folder))


ESC, CSI, OVERRIDE = chr(27), chr(0x9B), chr(0x202E)


@pytest.mark.parametrize("name, line, text", [
    ("gate_access.csv", 2, f"2027-01-04 09:00:00,P1{ESC}[2K,Library,Badge,"),
    ("gate_access.csv", 2, f"2027-01-04 09:00:00,P1,Lib{CSI}rary,Badge,"),
    ("gate_access.csv", 2, '2027-01-04 09:00:00,"P1\nHARD  subject P2",Library,Badge,'),
    ("gate_access.csv", 2, f"2027-01-04 09:00:00,P1,Library,Badge,R{OVERRIDE}1"),
    ("statements.txt", 3, f"2027-01-04 11:00 - 11:05 | within | P3 | Canteen | tea{ESC}[1A"),
])
def test_control_characters_are_bad_rows(folder, name, line, text):
    replace_line(folder, name, line, text)
    found = problems(folder)
    assert any(f == name and "control" in m for f, _, m in found)
    assert all(c.isprintable() for c in str(CaseError([Problem(*found[0])])))


def test_joiners_used_in_indic_scripts_are_allowed(folder):
    name = "க்" + chr(0x200D) + "ஷ" + chr(0x200C)
    replace_line(folder, "gate_access.csv", 2, f"2027-01-04 09:00:00,{name},Library,Badge,")
    assert record(parse(folder), "gate_access.csv", 2).subject == name


def test_control_characters_in_the_case_file_are_reported(folder):
    edit_case_json(folder, lambda c: c.update(name=f"Case{ESC}[2J"))
    assert any("control" in m for _, _, m in problems(folder))


def test_control_characters_in_the_video_name_are_reported(folder):
    edit_case_json(folder, lambda c: c["speed_check"].update(video=f"cam{ESC}[2J.avi"))
    found = problems(folder)
    assert any(f == "case.json" and "control" in m for f, _, m in found)


def test_the_display_time_zone_is_utc_unless_the_case_declares_one(folder):
    edit_case_json(folder, lambda c: c.pop("timezone", None))
    assert parse(folder).display_timezone == "UTC"  # not guessed from the sources
    edit_case_json(folder, lambda c: c.update(timezone="Asia/Kolkata"))
    assert parse(folder).display_timezone == "Asia/Kolkata"


@pytest.mark.parametrize("zone", ["Mars/Olympus", "", 5, None])
def test_an_unknown_display_time_zone_is_reported(folder, zone):
    edit_case_json(folder, lambda c: c.update(timezone=zone))
    with pytest.raises(CaseError, match="time zone"):
        parse(folder)
