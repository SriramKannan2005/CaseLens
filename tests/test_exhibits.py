"""Exhibits and their custody events, kept in the case's own custody log."""

import json
from datetime import datetime, timezone

import pytest

from caselens import cases, exhibits, importer, scene
from caselens.checklist import CASE_TYPES
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.exhibits import Exhibits
from caselens.generate import generate_case
from caselens.review import format_review, load_review
from ownclip import write_own_case

DETAILS = dict(number="EX-1", type="phone", description="Black phone, cracked screen",
               place="Hall table", collected="2026-12-07 10:00", collected_by="Officer A",
               packaging="Antistatic bag", seal="S-100", zone="Asia/Kolkata")


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "exhibits")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    return tmp_path


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def book(app_db, log, tmp_path):
    made = Exhibits(log)
    add(made, app_db, log, tmp_path)
    return made


def add(book, app_db, log, folder, simulated=True, **changes):
    book.add(load_review(app_db, log, folder), {**DETAILS, **changes}, "Asha", simulated)


def only(book):
    exhibit, = book.read().exhibits
    return exhibit


def record(book, kind, at="2026-12-07 11:00", giver="Officer A", receiver="", seal="S-100",
           reason="", **options):
    exhibit = book.read().exhibits[0]
    book.record(exhibit.id, dict(kind=kind, at=at, giver=giver, receiver=receiver, seal=seal,
                                 reason=reason, at_lab=options.pop("at_lab", False)),
                "Asha", exhibit.seen, **options)


def test_adding_an_exhibit_is_also_its_collected_event(book, log):
    exhibit = only(book)
    assert (exhibit.number, exhibit.type, exhibit.packaging) == ("EX-1", "phone", "Antistatic bag")
    event, = exhibit.events
    assert (event.kind, event.giver, event.seal) == ("collected", "Officer A", "S-100")
    assert event.at == datetime(2026, 12, 7, 4, 30, tzinfo=timezone.utc)  # typed in India
    entry, = log.entries()
    assert (entry.action, entry.actor, entry.sequence) == ("EXHIBIT_ADD", "Asha", event.sequence)


def test_every_kind_of_event_is_an_entry_with_all_its_fields(book, log):
    for kind in exhibits.KINDS:
        record(book, kind, receiver="Officer B" if kind in exhibits.TRANSFERS else "",
               reason="Needed for this")
    exhibit = only(book)
    assert [e.kind for e in exhibit.events] == ["collected", *exhibits.KINDS]
    assert len(log.entries()) == len(exhibits.KINDS) + 1
    last = exhibit.events[-1]
    assert (last.giver, last.seal, last.reason, last.actor) == (
        "Officer A", "S-100", "Needed for this", "Asha")
    assert {"sealed", "handed over", "received", "seal checked", "opened", "resealed",
            "returned", "disposed"} == set(exhibits.KINDS)


def test_a_time_can_be_recorded_as_not_known_but_not_left_out(book):
    record(book, "seal checked", at=None)
    assert only(book).events[-1].at is None
    with pytest.raises(ValueError, match="time"):
        record(book, "seal checked", at="")


def test_a_missing_seal_number_can_be_recorded_so_that_it_can_be_flagged(book):
    record(book, "received", giver="Officer A", receiver="Lab desk", seal="")
    assert only(book).events[-1].seal == ""


# Corrections

def test_a_correction_is_a_new_entry_and_the_first_one_stays(book, log):
    record(book, "seal checked", seal="S-101")
    before = log.entries()
    wrong = only(book).events[-1]
    record(book, "seal checked", corrects=wrong.sequence, why="Misread the label")
    exhibit = only(book)
    assert [e.seal for e in exhibit.events] == ["S-100", "S-101", "S-100"]
    assert [e.seal for e in exhibit.current()] == ["S-100", "S-100"]
    new = exhibit.events[-1]
    assert (new.corrects, new.why) == (wrong.sequence, "Misread the label")
    assert exhibit.corrected_by(wrong) == new
    assert log.entries()[:-1] == before


def test_a_corrected_event_keeps_its_place_in_the_order(book):
    record(book, "sealed", at="2026-12-07 10:05")
    record(book, "seal checked", at=None)
    first = only(book).events[1]
    record(book, "sealed", at="2026-12-07 10:06", corrects=first.sequence, why="Typing slip")
    assert [e.kind for e in only(book).current()] == ["collected", "sealed", "seal checked"]


def test_the_details_and_the_collection_are_corrected_together(book):
    exhibit = only(book)
    book.correct(exhibit.id, {**DETAILS, "seal": "S-200", "place": "Kitchen"}, "Asha",
                 "Copied the wrong label", exhibit.seen)
    now = only(book)
    assert (now.place, now.current()[0].seal, len(now.events)) == ("Kitchen", "S-200", 2)
    assert now.events[0].seal == "S-100"


def test_an_event_entered_by_mistake_stops_counting_but_stays(book):
    record(book, "opened", reason="x")
    wrong = only(book).events[-1]
    record(book, exhibits.MISTAKE, at=None, corrects=wrong.sequence, why="Wrong exhibit")
    assert [e.kind for e in only(book).current()] == ["collected"]
    assert len(only(book).events) == 3


def test_a_correction_needs_a_reason_and_an_event_that_still_counts(book):
    record(book, "seal checked")
    wrong = only(book).events[-1].sequence
    with pytest.raises(ValueError, match="why"):
        record(book, "seal checked", corrects=wrong)
    record(book, "seal checked", corrects=wrong, why="Slip")
    for number in (wrong, 999, only(book).id):  # corrected already, unknown, the collection
        with pytest.raises(ValueError, match="cannot be corrected"):
            record(book, "seal checked", corrects=number, why="Slip")
    with pytest.raises(ValueError, match="correct"):
        record(book, exhibits.MISTAKE)


def test_an_event_is_refused_if_the_exhibit_changed_on_another_screen(book):
    exhibit = only(book)
    record(book, "seal checked")
    with pytest.raises(ValueError, match="changed since"):
        book.record(exhibit.id, dict(kind="seal checked", at=None, giver="A", receiver="",
                                     seal="", reason="", at_lab=False), "Asha", exhibit.seen)


# What is refused

@pytest.mark.parametrize("changes, word", [
    ({"number": " "}, "number"), ({"type": "car"}, "type"), ({"description": ""}, "description"),
    ({"place": ""}, "where"), ({"collected_by": ""}, "collected"), ({"packaging": ""}, "packag"),
    ({"zone": "Mars"}, "zone"), ({"collected": "yesterday"}, "time"),
    ({"seal": "S\u202e1"}, "seal")])
def test_an_exhibit_with_a_bad_field_is_refused(app_db, log, tmp_path, changes, word):
    with pytest.raises(ValueError, match=word):
        add(Exhibits(log), app_db, log, tmp_path, **changes)
    assert log.entries() == []


def test_a_number_is_used_once_and_only_simulated_exhibits_are_taken(
        book, app_db, log, tmp_path):
    with pytest.raises(ValueError, match="already"):
        add(book, app_db, log, tmp_path, number="ex-1")
    with pytest.raises(ValueError, match="simulated"):
        add(book, app_db, log, tmp_path, number="EX-2", simulated=False)


@pytest.mark.parametrize("changes, word", [
    ({"kind": "lost"}, "event"), ({"kind": "collected"}, "event"), ({"giver": ""}, "from"),
    ({"kind": "handed over"}, "to"), ({"kind": "opened"}, "reason"),
    ({"kind": "disposed"}, "reason")])
def test_an_event_with_a_bad_field_is_refused(book, log, changes, word):
    with pytest.raises(ValueError, match=word):
        record(book, **{"kind": "seal checked", **changes})
    assert len(log.entries()) == 1


# The lab limit

def test_the_lab_limit_is_empty_until_the_user_sets_one(book, log):
    assert only(book).limit_hours is None
    book.set_limit(only(book).id, 24, "Asha", "Agreed with the lab", only(book).seen)
    assert only(book).limit_hours == 24 and log.entries()[-1].action == "EXHIBIT_LIMIT"
    book.set_limit(only(book).id, None, "Asha", "Not agreed after all", only(book).seen)
    assert only(book).limit_hours is None and len(log.entries()) == 3
    for bad in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="hours"):
            book.set_limit(only(book).id, bad, "Asha", "x", only(book).seen)


# Together with the rest of a case

def test_a_case_can_hold_only_exhibits(book, app_db, log, tmp_path):
    review = load_review(app_db, log, tmp_path)
    assert not review.problems and not review.imported and not review.empty
    assert review.data_label == "SIMULATED DATA" and len(review.exhibits.exhibits) == 1
    assert "no evidence imported" in format_review(review)


def test_evidence_and_a_scene_can_join_the_same_case(book, app_db, log, tmp_path):
    scene.Scene(log).start(load_review(app_db, log, tmp_path), CASE_TYPES[0], {}, "Asha", True, [])
    generate_case(tmp_path / "case", seed=1)
    importer.import_case(app_db, log, tmp_path / "case", "analyst")
    record(book, "seal checked")
    review = load_review(app_db, log, tmp_path / "case")
    assert review.imported and review.findings and review.scene and not review.problems
    assert len(review.exhibits.exhibits[0].events) == 2


def test_own_experiments_and_exhibits_are_never_mixed(book, app_db, log, tmp_path, settings):
    with pytest.raises(ValueError, match="simulated"):
        importer.import_case(app_db, log, write_own_case(tmp_path / "own"), "analyst")
    other = CustodyLog(log.conn, log.case_id + "b", tmp_path / "anchors")
    importer.import_case(app_db, other, tmp_path / "own", "analyst")
    with pytest.raises(ValueError, match="simulated"):
        add(Exhibits(other), app_db, other, tmp_path / "own")


@pytest.mark.parametrize("damage", ["change", "delete"])
def test_a_damaged_exhibit_file_is_a_failed_check(book, app_db, log, folders, damage):
    record(book, "seal checked")
    exhibit = only(book)
    path = next((folders / "exhibits").rglob("*.json"))
    if damage == "change":
        kept = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**kept, "seal": "S-999"}), encoding="utf-8")
    else:
        path.unlink()
    review = load_review(app_db, log, folders)
    assert any("exhibit file" in p for p in review.problems)
    assert cases.overview(review)[-1].value == "FAILED"
    with pytest.raises(ValueError, match="exhibit file"):
        book.set_limit(exhibit.id, 5, "Asha", "x", exhibit.seen)


def test_a_damaged_log_refuses_new_events(book, tamper_db, case_id):
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET actor = 'x' WHERE case_id = %s", (case_id,))
    with pytest.raises(TamperError):
        record(book, "seal checked")


def test_an_exhibit_is_refused_while_the_checks_fail(book, app_db, log, tmp_path):
    scene.Scene(log).start(load_review(app_db, log, tmp_path), CASE_TYPES[0], {}, "Asha", True, [])
    next((tmp_path / "scenes").rglob("*.json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="checks fail"):
        add(book, app_db, log, tmp_path, number="EX-2")
