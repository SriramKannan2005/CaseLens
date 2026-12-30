"""Exhibits and their custody events, kept in the case's own custody log."""

import json
from datetime import datetime, timezone

import pytest

from caselens import cases, custodychecks, exhibits, importer, scene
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
    register(made, app_db, log, tmp_path)
    add(made, app_db, log, tmp_path)
    return made


PEOPLE, PLACES = ("Officer A", "Officer B", "Driver D"), ("Lab desk",)
REGISTERED = len(PEOPLE + PLACES)  # log entries before the first exhibit


def register(book, app_db, log, folder):
    review = load_review(app_db, log, folder)
    for kind, names in ((exhibits.PERSON, PEOPLE), (exhibits.PLACE, PLACES)):
        for name in names:
            book.register(review, name, kind, "Asha", True)


def add(book, app_db, log, folder, simulated=True, **changes):
    book.add(load_review(app_db, log, folder), {**DETAILS, **changes}, "Asha", simulated)


def only(book):
    exhibit, = book.read().exhibits
    return exhibit


def record(book, kind, at="2026-12-07 11:00", giver="Officer A", receiver="", seal="S-100",
           reason="", **options):
    exhibit = book.read().exhibits[0]
    book.record(exhibit.id, dict(kind=kind, at=at, giver=giver, receiver=receiver, seal=seal,
                                 reason=reason, at_lab=options.pop("at_lab", False),
                                 carrier=options.pop("carrier", ""),
                                 permission=options.pop("permission", "")),
                "Asha", exhibit.seen, **options)


def test_adding_an_exhibit_is_also_its_collected_event(book, log):
    exhibit = only(book)
    assert (exhibit.number, exhibit.type, exhibit.packaging) == ("EX-1", "phone", "Antistatic bag")
    event, = exhibit.events
    assert (event.kind, event.giver, event.seal) == ("collected", "Officer A", "S-100")
    assert event.at == datetime(2026, 12, 7, 4, 30, tzinfo=timezone.utc)  # typed in India
    entry = log.entries()[-1]
    assert (entry.action, entry.actor, entry.sequence) == ("EXHIBIT_ADD", "Asha", event.sequence)


def test_every_kind_of_event_is_an_entry_with_all_its_fields(book, log):
    for kind in exhibits.KINDS:
        record(book, kind, receiver="Officer B" if kind in exhibits.TRANSFERS else "",
               reason="Needed for this")
    exhibit = only(book)
    assert [e.kind for e in exhibit.events] == ["collected", *exhibits.KINDS]
    assert len(log.entries()) == REGISTERED + len(exhibits.KINDS) + 1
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
        book.record(exhibit.id, dict(kind="seal checked", at=None, giver="Officer A",
                                     receiver="", seal="", reason="", at_lab=False), "Asha", exhibit.seen)


# What is refused

@pytest.mark.parametrize("changes, word", [
    ({"number": " "}, "number"), ({"type": "car"}, "type"), ({"description": ""}, "description"),
    ({"place": ""}, "where"), ({"collected_by": ""}, "collected"), ({"packaging": ""}, "packag"),
    ({"zone": "Mars"}, "zone"), ({"collected": "yesterday"}, "time"),
    ({"seal": "S\u202e1"}, "seal")])
def test_an_exhibit_with_a_bad_field_is_refused(app_db, log, tmp_path, changes, word):
    register(Exhibits(log), app_db, log, tmp_path)
    with pytest.raises(ValueError, match=word):
        add(Exhibits(log), app_db, log, tmp_path, **changes)
    assert len(log.entries()) == REGISTERED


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
    assert len(log.entries()) == REGISTERED + 1


# People and places

@pytest.mark.parametrize("changes", [
    {"giver": "Officer Z"}, {"kind": "handed over", "receiver": "Lab reception"},
    {"kind": "handed over", "receiver": "Lab desk", "carrier": "Officer Z"}])
def test_an_event_can_name_only_registered_people_and_places(book, log, changes):
    with pytest.raises(ValueError, match="registered"):
        record(book, **{"kind": "seal checked", **changes})
    assert len(log.entries()) == REGISTERED + 1


def test_an_exhibit_is_collected_by_a_registered_person(app_db, log, tmp_path):
    register(Exhibits(log), app_db, log, tmp_path)
    for name in ("Officer Z", "Lab desk"):  # not registered, and a place
        with pytest.raises(ValueError, match="registered"):
            add(Exhibits(log), app_db, log, tmp_path, collected_by=name)


def test_the_register_is_in_the_custody_log_and_a_name_is_used_once(book, app_db, log, tmp_path):
    first = log.entries()[0]
    assert (first.action, first.actor) == ("EXHIBIT_HOLDER", "Asha")
    assert [(h.name, h.kind) for h in book.read().holders][-2:] == [
        ("Driver D", "person"), ("Lab desk", "place")]
    review = load_review(app_db, log, tmp_path)
    for name, kind, simulated, word in (("lab  DESK", "place", True, "already"),
                                        ("", "place", True, "name"), ("X", "robot", True, "person"),
                                        ("X", "person", False, "made-up")):
        with pytest.raises(ValueError, match=word):
            book.register(review, name, kind, "Asha", simulated)


def test_registered_names_are_stored_as_registered(book):
    record(book, "seal checked", giver=" officer  a ")
    assert only(book).events[-1].giver == "Officer A"


def test_a_case_with_only_a_register_is_not_a_failed_check(app_db, log, tmp_path):
    register(Exhibits(log), app_db, log, tmp_path)
    review = load_review(app_db, log, tmp_path)
    assert not review.problems and cases.exhibit_fact(review).value == "No exhibits"


def test_a_handover_can_name_a_carrier_who_is_neither_end(book):
    record(book, "handed over", receiver="Lab desk", carrier="Driver D")
    assert only(book).events[-1].carrier == "Driver D"
    record(book, "seal checked", carrier="Driver D")
    assert only(book).events[-1].carrier == ""  # only a handover has one
    for carrier in ("Officer A", "Officer B"):
        with pytest.raises(ValueError, match="carrier"):
            record(book, "handed over", receiver="Officer B", carrier=carrier)
    with pytest.raises(ValueError, match="registered"):  # a place cannot carry anything
        record(book, "handed over", receiver="Officer B", carrier="Lab desk")


def test_entries_made_before_there_was_a_register_still_open(book, log):
    """Older files have typed names, no carrier, and a limit that does not say which."""
    old = dict(exhibit=only(book).id, corrects=None, why="", written_at="x")
    book._keep(exhibits.EVENT, "events", "Asha", {
        **old, "kind": "seal checked", "at": None, "giver": "Somebody typed", "receiver": "",
        "seal": "S-100", "reason": "", "at_lab": False})
    book._keep(exhibits.LIMIT, "limits", "Asha", {**old, "hours": 24, "reason": "Agreed"})
    exhibit = only(book)
    assert (exhibit.events[-1].giver, exhibit.events[-1].carrier) == ("Somebody typed", "")
    assert (exhibit.limit_hours, exhibit.transit_hours) == (24, None)


# The lab limit

def test_the_lab_limit_is_empty_until_the_user_sets_one(book, log):
    assert only(book).limit_hours is None
    book.set_limit(only(book).id, 24, "Asha", "Agreed with the lab", only(book).seen)
    assert only(book).limit_hours == 24 and log.entries()[-1].action == "EXHIBIT_LIMIT"
    book.set_limit(only(book).id, None, "Asha", "Not agreed after all", only(book).seen)
    assert only(book).limit_hours is None and len(log.entries()) == REGISTERED + 3
    for bad in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="hours"):
            book.set_limit(only(book).id, bad, "Asha", "x", only(book).seen)


def test_the_transit_limit_is_separate_and_empty_until_set(book):
    assert only(book).transit_hours is None
    book.set_limit(only(book).id, 2, "Asha", "Agreed", only(book).seen, exhibits.TRANSIT_LIMIT)
    assert (only(book).transit_hours, only(book).limit_hours) == (2, None)
    with pytest.raises(ValueError, match="limit"):
        book.set_limit(only(book).id, 2, "Asha", "x", only(book).seen, "other")


# Explanations

def flagged(book):
    """The exhibit after a seal check with another number, and its one flag."""
    record(book, "seal checked", seal="S-101")
    flag, = custodychecks.check(only(book))
    return flag


def explain(book, flag, text="The label was smudged", actor="Ravi"):
    exhibit = only(book)
    book.explain(exhibit.id, flag, text, actor, exhibit.seen)


def test_an_explanation_is_a_new_entry_with_name_and_time(book, log):
    flag, before = flagged(book), log.entries()
    explain(book, flag)
    entry = log.entries()[-1]
    assert log.entries()[:-1] == before
    assert (entry.action, entry.actor) == ("EXHIBIT_EXPLAIN", "Ravi")
    made, = only(book).explanations
    assert (made.sequence, made.text, made.actor, made.entered) == (
        entry.sequence, "The label was smudged", "Ravi", entry.timestamp)
    assert only(book).explained(flag) == [made]


def test_an_explanation_never_clears_or_changes_a_flag(book, app_db, log, tmp_path):
    flag = flagged(book)
    events = only(book).current()
    before = cases.exhibit_fact(load_review(app_db, log, tmp_path)).value
    for n in range(3):
        explain(book, flag, f"Explanation {n}")
    assert custodychecks.check(only(book)) == [flag] and only(book).current() == events
    assert len(only(book).explained(flag)) == 3  # a second one is added, the first stays
    assert cases.exhibit_fact(load_review(app_db, log, tmp_path)).value == before == "1"


def test_an_explanation_belongs_to_one_flag_as_it_was_worded(book):
    first = flagged(book)
    explain(book, first)
    record(book, "seal checked", seal="S-102", at="2026-12-07 12:00")
    old, new = custodychecks.check(only(book))
    assert only(book).explained(old) and not only(book).explained(new)
    wrong = only(book).events[1]
    record(book, "seal checked", seal="S-103", corrects=wrong.sequence, why="Slip")
    assert not any(only(book).explained(f) for f in custodychecks.check(only(book)))
    assert len(only(book).explanations) == 1  # it stays in the history


def test_an_explanation_of_a_limit_does_not_cover_a_new_limit(book):
    def limit(hours):
        book.set_limit(only(book).id, hours, "Asha", "Agreed", only(book).seen)
        return [f for f in custodychecks.check(only(book)) if f.kind == custodychecks.LATE]

    for kind in ("handed over", "received"):
        record(book, kind, at="2026-12-09 10:00", receiver="Lab desk", at_lab=True)
    late, = limit(24)
    explain(book, late)
    assert not only(book).explained(*limit(12)) and only(book).explained(*limit(24))


def test_what_cannot_be_recorded_as_an_explanation(book, log):
    flag, count = flagged(book), len(log.entries())
    other = custodychecks.Flag(custodychecks.LATE, (1, 2), "Made up.", "Why?")
    for given, text, actor, word in ((flag, " ", "Ravi", "explanation"), (flag, "x", "", "name"),
                                     (other, "x", "Ravi", "flag")):
        with pytest.raises(ValueError, match=word):
            explain(book, given, text, actor)
    seen = only(book).seen
    record(book, "seal checked", at="2026-12-07 12:00")
    with pytest.raises(ValueError, match="changed since"):
        book.explain(only(book).id, flag, "x", "Ravi", seen)
    assert len(log.entries()) == count + 1


def test_a_changed_explanation_file_is_a_failed_check(book, app_db, log, folders):
    explain(book, flagged(book))
    path, = (folders / "exhibits").rglob("explanations/*.json")
    path.write_text(path.read_text(encoding="utf-8").replace("smudged", "clear"),
                    encoding="utf-8")
    assert any("exhibit file" in p for p in load_review(app_db, log, folders).problems)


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
        register(Exhibits(other), app_db, other, tmp_path / "own")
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


# Retiring a registered name, and replacing a mistyped one

def retire(book, name, replacement="", why="Typing slip", simulated=True):
    book.retire(name, replacement, "Asha", why, simulated)


def names(book):
    return [h.name for h in book.read().holders]


def test_a_mistyped_name_is_replaced_and_what_was_entered_stays(book, log):
    record(book, "handed over", receiver="Lab desk", carrier="Driver D")
    before = log.entries()
    retire(book, "driver d", "Driver Dee")
    assert "Driver D" not in names(book) and "Driver Dee" in names(book)
    event = only(book).events[-1]
    assert event.carrier == "Driver Dee" and event.entered_as("carrier") == "Driver D"
    assert event.entered_as("giver") == "Officer A"
    entry = log.entries()[-1]
    assert (entry.action, entry.actor) == ("EXHIBIT_RETIRE", "Asha")
    assert log.entries()[:-1] == before
    retired, = book.read().retired
    assert (retired.name, retired.replacement, retired.why, retired.actor, retired.sequence) == (
        "Driver D", "Driver Dee", "Typing slip", "Asha", entry.sequence)


def test_a_replaced_name_is_still_the_same_holder_in_the_checks(book):
    """Events before and after the replacement join up, with no new flag."""
    retire(book, "Officer A", "Officer Ay")
    record(book, "seal checked", giver="Officer Ay")
    exhibit = only(book)
    assert custodychecks.check(exhibit) == []
    assert custodychecks.holder_now(exhibit) == "Officer Ay"
    assert exhibit.details["collected_by"] == "Officer Ay"


def test_replacing_a_name_keeps_every_flag_and_its_explanation(book):
    record(book, "handed over", receiver="Lab desk")
    before, = custodychecks.check(only(book))
    book.explain(only(book).id, before, "Officer A kept it", "Asha", only(book).seen)
    retire(book, "Officer A", "Officer Ay")
    exhibit = only(book)
    after, = custodychecks.check(exhibit)
    assert (after.kind, after.events) == (before.kind, before.events)
    assert "Officer Ay" in after.text
    given, = exhibit.explained(after)
    assert given.text == "Officer A kept it"  # somebody's own words are never changed


def test_replacing_a_name_does_not_touch_a_longer_one(book, app_db, log, tmp_path):
    book.register(load_review(app_db, log, tmp_path), "Officer A Smith", "person", "Asha", True)
    record(book, "handed over", receiver="Officer A Smith")
    flag, = custodychecks.check(only(book))
    book.explain(only(book).id, flag, "Late form", "Asha", only(book).seen)
    retire(book, "Officer A Smith", "Officer Smith")
    flag, = custodychecks.check(only(book))
    assert "from Officer A to Officer Smith" in flag.text and only(book).explained(flag)


def test_an_unused_name_can_be_retired_without_a_new_one(book):
    retire(book, "Officer B")
    assert "Officer B" not in names(book)
    with pytest.raises(ValueError, match="registered"):
        record(book, "seal checked", giver="Officer B")


def test_a_name_in_use_needs_a_replacement(book):
    """Otherwise nobody could hand the exhibit over any more."""
    with pytest.raises(ValueError, match="entry 5"):
        retire(book, "Officer A")
    assert "Officer A" in names(book)


def test_a_name_no_longer_used_after_a_correction_can_be_retired(book):
    record(book, "seal checked", giver="Officer B")
    wrong = only(book).events[-1]
    with pytest.raises(ValueError, match="used"):
        retire(book, "Officer B")
    record(book, "seal checked", corrects=wrong.sequence, why="Wrong person picked")
    retire(book, "Officer B")
    assert only(book).events[1].giver == "Officer B"  # still in the history


@pytest.mark.parametrize("taken", ["Officer B", "officer  b", "Lab desk"])
def test_two_registered_names_are_never_merged(book, taken):
    """That would say that two holders were one, and could remove a flag."""
    with pytest.raises(ValueError, match="already registered"):
        retire(book, "Officer A", taken)


def test_a_replaced_name_cannot_be_registered_for_somebody_else(book, app_db, log, tmp_path):
    retire(book, "Officer A", "Officer Ay")
    with pytest.raises(ValueError, match="already registered"):
        book.register(load_review(app_db, log, tmp_path), "Officer A", "person", "Asha", True)
    with pytest.raises(ValueError, match="already registered"):
        retire(book, "Officer B", "Officer A")


def test_a_wrong_replacement_can_be_taken_back_or_changed_again(book):
    record(book, "seal checked")
    retire(book, "Officer A", "Officer Ay")
    retire(book, "Officer Ay", "Officer A", "The first one was right")
    assert "Officer A" in names(book)
    retire(book, "Officer A", "officer a")  # only the capitals
    event = only(book).events[-1]
    assert (event.giver, event.entered_as("giver")) == ("officer a", "Officer A")
    assert custodychecks.check(only(book)) == []


@pytest.mark.parametrize("args, match", [
    (("Nobody", "Somebody"), "registered"), (("Officer A", "Officer A"), "same"),
    (("Officer A", "Officer Ay", " "), "why"), (("Officer A", "Officer Ay", "x", False), "made-up"),
    (("Officer A", "x" * 129), "name"),
])
def test_a_retirement_that_does_not_make_sense_is_refused(book, log, args, match):
    before = len(log.entries())
    with pytest.raises(ValueError, match=match):
        retire(book, *args)
    assert len(log.entries()) == before


def test_a_retired_name_file_that_was_changed_fails_the_checks(book, app_db, log, tmp_path):
    retire(book, "Officer A", "Officer Ay")
    path = book.folder / log.entries()[-1].file_path
    path.write_bytes(path.read_bytes().replace(b"Officer Ay", b"Officer Bz"))
    assert load_review(app_db, log, tmp_path).problems
    with pytest.raises(ValueError):
        retire(book, "Officer B")


def test_a_name_typed_before_there_was_a_register_is_not_merged_either(book, log):
    exhibit = only(book)
    book._keep(exhibits.EVENT, "events", "Asha", dict(  # as older versions wrote it
        exhibit=exhibit.id, kind="seal checked", at="2026-12-07 12:00", giver="Officer Ay",
        receiver="", seal="S-100", reason="", at_lab=False, corrects=None, why=""))
    flags = custodychecks.check(only(book))
    assert flags  # nothing says how it got to Officer Ay
    with pytest.raises(ValueError, match="already used"):
        retire(book, "Officer A", "officer ay")
    assert custodychecks.check(only(book)) == flags
