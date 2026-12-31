"""Vehicle records: what is refused, the gaps that stay gaps, the map, the speed check and the report."""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from caselens import backup, caseview, exhibits, report, scene, vehicles, vehicleview
from caselens.clock import Event
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.generate import generate_case
from caselens.importer import import_case
from caselens.parse import CaseError, parse_case
from caselens.review import load_review
from test_home import home, press  # noqa: F401  (home is a fixture)
from test_report import Page

NOON = datetime(2027, 1, 4, 12, tzinfo=timezone.utc)
FAR = {frozenset(("A", "B")): 10_000}


def event(place, start, end=None, line=1, kind="within", code="VEHICLE-1"):
    at = None if start is None else NOON + timedelta(minutes=start)
    until = at if end is None else NOON + timedelta(minutes=end)
    return Event("gps.csv", line, "gps_log", "GPS log entry", code, place, at, until, kind)


def numbered(*events):
    return vehicles.records_of(events, "VEHICLE-1")


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", 1, vehicles=True)
    return tmp_path / "case"


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def imported(app_db, log, folder):
    import_case(app_db, log, folder, "analyst")
    return lambda: load_review(app_db, log, folder)


def book(log):
    return vehicles.VehicleBook(log, vehicles.VEHICLES / log.case_id)


def problems(folder):
    with pytest.raises(CaseError) as caught:
        parse_case(lambda name: (folder / name).read_bytes())
    return str(caught.value)


def change(folder, name, old, new):
    path = folder / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# What the case files may hold

def test_the_vehicle_files_are_read_and_hashed_with_the_case(imported, log):
    review = imported()
    assert not review.problems and review.case.vehicles.codes == ("VEHICLE-1", "VEHICLE-2")
    assert {"vehicle_map.csv", "road_distances.csv", "vehicle_gps.csv"} <= {f[0] for f in review.files}
    assert {"gps_log", "toll_log", "camera_log", "statement"} <= {
        e.module for e in review.events if e.subject.startswith("VEHICLE")}


def test_a_case_without_vehicles_is_unchanged(tmp_path):
    generate_case(tmp_path / "plain", 1)
    generate_case(tmp_path / "with", 1, vehicles=True)
    plain = parse_case(lambda name: (tmp_path / "plain" / name).read_bytes())
    assert plain.vehicles is None
    for name in ("cctv_log.csv", "phone_log.csv", "camera.avi"):
        assert (tmp_path / "plain" / name).read_bytes() == (tmp_path / "with" / name).read_bytes()


@pytest.mark.parametrize("place", ["12.9716, 80.2214", "12.9716 N 80.2214 E", "12° 58' N"])
def test_coordinates_are_refused_as_a_place_and_on_the_map(folder, place):
    change(folder, "vehicle_map.csv", "Quarry Fuel Station", f'"{place}"')
    assert "not coordinates" in problems(folder)


def test_coordinates_are_refused_in_the_description(folder):
    change(folder, "vehicle_gps.csv", "GPS log entry", '"at 12.9716, 80.2214"')
    assert "never coordinates" in problems(folder)


@pytest.mark.parametrize("code", ["TN 09 AB 1234", "VEHICLE-1234", "vehicle-1", ""])
def test_a_vehicle_has_a_made_up_code_and_never_a_plate(folder, code):
    change(folder, "case.json", '"VEHICLE-1"', json.dumps(code))
    assert "never a number plate" in problems(folder)


def test_a_place_off_the_map_and_an_undeclared_vehicle_are_refused(folder):
    change(folder, "toll_log.csv", "North Toll Plaza", "Somewhere Else")
    change(folder, "road_cameras.csv", "VEHICLE-2", "Vehicle-7")
    found = problems(folder)
    assert "Somewhere Else is not on the map" in found
    assert "Vehicle-7 is not one of the vehicle codes" in found


@pytest.mark.parametrize("old, new, reason", [
    ("Quarry Fuel Station,55", "Quarry Fuel Station,nan", "numbers from 0 to 100"),
    ("Quarry Fuel Station,55", "Quarry Fuel Station,101", "numbers from 0 to 100"),
    ("Quarry Fuel Station", "Harbour Junction", "listed twice"),
    ("Quarry Fuel Station", "unknown", "made-up name")])
def test_a_bad_map_is_refused(folder, old, new, reason):
    change(folder, "vehicle_map.csv", old, new)
    assert reason in problems(folder)


@pytest.mark.parametrize("new", ["0", "-5", "9000.5", "", "\u0665"])
def test_a_bad_distance_is_refused(folder, new):
    change(folder, "road_distances.csv", "9000", new)
    assert "metres must be a whole number" in problems(folder)


def test_an_own_experiment_holds_no_vehicles(folder):
    case = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    kept = {k: case[k] for k in ("name", "speed_check", "vehicles")}
    (folder / "case.json").write_text(json.dumps({**kept, "data_origin": "own experiment"}), encoding="utf-8")
    assert "holds only a speed clip" in problems(folder)


# Order and gaps

def test_every_gap_between_two_records_is_named_and_nothing_is_filled_in():
    rows = vehicles.journey(numbered(event("A", 0, 1), event("B", 30, 31, 2), event("B", None, line=3)))
    assert [r.gap for r in rows] == ["", vehicles.UNKNOWN, ""]
    assert (rows[1].start, rows[1].end) == (NOON + timedelta(minutes=1), NOON + timedelta(minutes=30))
    assert rows[1].event is None


def test_records_whose_times_overlap_have_no_known_order():
    rows = vehicles.journey(numbered(event("A", 0, 60), event("B", 10, 11, 2), event("A", 30, 31, 3)))
    assert [r.gap for r in rows if r.event is None] == [vehicles.UNORDERED] * 2


def test_the_map_has_no_line_between_places_and_escapes_names():
    made = vehicleview.map_html({"A": (0, 0), "<b>B</b>": (100, 100)}, numbered(event("A", 0)))
    # Only these: Streamlit removes an <svg>, and a line would look like a route.
    assert set(re.findall(r"<(\w+)", made)) == {"div", "i", "strong", "span"}
    assert "&lt;b&gt;B" in made and "record 1" in made and "no record" in made


# Speed

@pytest.mark.parametrize("first, second, result", [
    ((0, 0), (10, 10), vehicles.WITHIN),  # 10 km in 10 minutes is exactly 60 km/h
    ((0, 0), (9, 9), vehicles.ABOVE),
    ((0, 0), (9, 11), vehicles.DEPENDS),
    ((0, 5), (5, 30), vehicles.DEPENDS),  # the ranges touch, so there is no upper end
    ((0, 0), (0, 0), vehicles.NO_TIME)])
def test_the_speed_is_a_range_from_the_longest_and_the_shortest_time(first, second, result):
    found = vehicles.speeds(numbered(event("A", *first), event("B", *second, 2)), FAR, 60)
    assert [s.result for s in found] == [result]


def test_what_is_not_known_is_not_checked_and_never_guessed():
    records = numbered(event("A", 0), event("B", None, line=2), event(None, 5, line=3), event("C", 9, line=4))
    found = vehicles.speeds(records, FAR, 60)
    assert {s.result for s in found} == {vehicles.UNCHECKED}
    assert all(s.low is None and s.high is None for s in found)
    assert any("no road distance" in s.why for s in found)


def test_no_limit_is_set_by_the_demo_and_the_check_says_it_was_not_run(imported):
    review = imported()
    assert review.vehicles is None and vehicles.limit_of(None) is None
    section = report._vehicles(review)
    assert vehicles.NOT_RUN in section and "km/h" not in section


def test_a_limit_is_an_entry_with_a_name_and_a_reason_and_can_be_stopped(imported, log):
    book(log).set_limit(imported(), 50.0, "Example reason", "Asha")
    review = imported()
    assert vehicles.limit_of(review.vehicles).kmh == 50 and log.entries()[-1].action == vehicles.LIMIT
    book(log).set_limit(review, None, "No longer needed", "Asha")
    review = imported()
    assert vehicles.limit_of(review.vehicles) is None and len(review.vehicles.limits) == 2
    section = report._vehicles(review)
    assert vehicles.NOT_RUN in section and "50 km/h" in section and "checking stopped" in section


@pytest.mark.parametrize("kmh", [0, -1, float("nan"), float("inf"), True, "60"])
def test_a_limit_that_is_no_speed_is_refused(imported, log, kmh):
    with pytest.raises(ValueError, match="the limit must"):
        book(log).set_limit(imported(), kmh, "Example reason", "Asha")


def test_a_limit_set_elsewhere_meanwhile_is_noticed(imported, log):
    old = imported()
    book(log).set_limit(old, 50, "Example reason", "Asha")
    with pytest.raises(ValueError, match="changed since"):
        book(log).set_limit(old, 60, "Example reason", "Ravi")


def test_a_changed_limit_file_fails_the_check_and_withholds_the_vehicles(imported, log):
    book(log).set_limit(imported(), 50, "Example reason", "Asha")
    path = next(vehicles.VEHICLES.rglob("*.json"))
    path.write_bytes(path.read_bytes().replace(b"50", b"90"))
    review = imported()
    assert any("vehicle file" in p for p in review.problems)
    with pytest.raises(ValueError, match="checks fail"):
        book(log).set_limit(review, 60, "Example reason", "Asha")


def test_a_backup_holds_the_limits(imported, log, tmp_path, monkeypatch):
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "none1")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "none2")
    book(log).set_limit(imported(), 50, "Example reason", "Asha")
    made = backup.make(tmp_path / "elsewhere")
    kept = [p for p in made.folder.rglob("*.json") if "vehicles" in p.parts]
    assert [p.read_bytes() for p in kept] == [p.read_bytes() for p in vehicles.VEHICLES.rglob("*.json")]
    assert not backup.check(made.folder, log.conn, tmp_path / "anchors", [log.case_id]).problems


# The screen

def test_the_timeline_step_shows_the_vehicles_and_takes_a_limit(home):  # noqa: F811
    press(home, "load_demo")
    press(home, "go_5")
    shown = " ".join(h.proto.body for h in home.get("html"))
    assert "where it was is not known" in shown and "cl-map" in shown
    words = " ".join(m.value for m in home.markdown)
    assert vehicles.NOT_DRIVER in words and vehicles.NOT_RUN in words
    home.number_input(key="vehicle_limit_0").set_value(50.0)
    home.text_input(key="vehicle_limit_0_reason").input("Example reason")
    press(home, "vehicle_limit")
    assert any("Fill in: Your name" in e.value for e in home.text)
    home.text_input(key="vehicle_by").input("Asha")
    press(home, "vehicle_limit")
    assert not home.exception and any("Limit used: 50 km/h, set by Asha" in t.value for t in home.text)
    assert vehicles.NOT_RUN not in " ".join(m.value for m in home.markdown)


# Words, and the report

def test_no_word_blames_a_driver_or_calls_it_speeding(imported, log):
    book(log).set_limit(imported(), 20, "Example reason", "Asha")
    text = report._vehicles(imported())
    assert vehicles.NOT_DRIVER in text and vehicles.ABOVE in text
    assert not re.search(r"speeding|offen[cs]e|violat|illegal|guilt|culprit|drove|fled|tamper", text, re.I)
    assert caseview.action_words(vehicles.LIMIT) != vehicles.LIMIT


def test_the_report_has_the_section_with_its_gaps_and_limit(app_db, imported, log, folder, monkeypatch):
    monkeypatch.setattr(report, "make_pdf", lambda html, words: html)
    book(log).set_limit(imported(), 50, "<b>Example</b> reason", "Asha")
    page = Page(report.build_report(app_db, log, folder, "analyst").data)
    assert "Vehicle records" in page.headings
    assert "where it was is not known" in page.text and "Limit used: 50 km/h, set by Asha" in page.text
    assert "<b>Example</b> reason" in page.text  # as typed, not as markup
    assert "time not known" in page.text


def test_a_report_without_vehicles_has_no_section(app_db, log, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "make_pdf", lambda html, words: html)
    generate_case(tmp_path / "plain", 1)
    import_case(app_db, log, tmp_path / "plain", "analyst")
    assert "Vehicle records" not in Page(report.build_report(app_db, log, tmp_path / "plain", "analyst").data).headings
