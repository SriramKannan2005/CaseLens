"""The scene record: every entry in the case's custody log, nothing marked by default."""

import dataclasses
import hashlib
import json
from datetime import datetime, timezone

import pytest

from caselens import importer, report, scene
from caselens.checklist import Item
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.evidence import register_file
from caselens.generate import generate_case
from caselens.review import format_review, load_review
from caselens.scene import (COLLECTED, NOT_APPLICABLE, NOT_FOUND, NOT_MARKED, Scene, outdated,
                            select)
from ownclip import write_own_case

JPEG = b"\xff\xd8\xff\xe1 GPS 12.9716N made-up location"
PNG = b"\x89PNG\r\n\x1a\n rest"


def item(number, text, case_type="any", device_type="any", **changes):
    return Item(**{**dict(
        id=f"{number:016x}", text=text, case_type=case_type, device_type=device_type,
        document="guide", title="Scene guide", version="1", page=number,
        quote=f"Quote number {number} is made of more than eight words.", added_by="Asha",
        added_at=datetime(2026, 12, 1, tzinfo=timezone.utc), verified=True, why="",
        confirmed_by="Ravi", confirmed_at=datetime(2026, 12, 2, tzinfo=timezone.utc)), **changes})


SCENE_PHOTOS = item(1, "Photograph the scene")
PHONE = item(2, "Isolate the phone", device_type="mobile phone")
THEFT = item(3, "Look for tool marks", case_type="theft or burglary")
ROAD = item(4, "Measure the skid marks", case_type="road incident")
UNVERIFIED = item(5, "Not checked yet", verified=False)
ITEMS = [SCENE_PHOTOS, PHONE, THEFT, ROAD, UNVERIFIED]
TWO_PHONES = {"mobile phone": 2}


@pytest.fixture(autouse=True)
def scenes(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    # These tests read the page itself; test_printing.py makes real PDFs.
    monkeypatch.setattr(report, "make_pdf", lambda html, words: html)
    return tmp_path / "scenes"


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


@pytest.fixture
def book(app_db, log, tmp_path):
    return begin(app_db, log, tmp_path / "none")


def begin(app_db, log, folder, **changes):
    made = Scene(log)
    made.start(load_review(app_db, log, folder), **{**dict(
        case_type="theft or burglary", devices=TWO_PHONES, actor="Asha", simulated=True,
        items=ITEMS), **changes})
    return made


def mark(book, wanted=SCENE_PHOTOS, device="", status=COLLECTED, **changes):
    row = book.read().row(wanted.id, device)
    book.mark(wanted.id, device, status, **{**dict(
        actor="Asha", reason="", why_corrected="", seen=row.seen if row else 0, items=ITEMS),
        **changes})


def add_photo(book, data=JPEG, wanted=None, device="", **changes):
    return book.add_photo(data, wanted and wanted.id, device,
                          **{**dict(actor="Asha", staged=True), **changes})


def shown(book):
    return [(r.item["text"], r.device, r.status) for r in book.read().rows]


# Starting

def test_only_verified_items_for_the_case_and_devices_and_nothing_is_marked(book, log):
    assert shown(book) == [
        ("Photograph the scene", "", NOT_MARKED),
        ("Isolate the phone", "mobile phone 1", NOT_MARKED),
        ("Isolate the phone", "mobile phone 2", NOT_MARKED),
        ("Look for tool marks", "", NOT_MARKED)]
    entry, = log.entries()
    assert (entry.action, entry.actor) == ("SCENE_LIST", "Asha")


@pytest.mark.parametrize("change, word", [
    ({"simulated": False}, "simulated"), ({"case_type": None}, "case type"),
    ({"case_type": "any"}, "case type"), ({"case_type": "murder"}, "case type"),
    ({"devices": {"mobile": 1}}, "device type"), ({"devices": {"computer": 0}}, "1 to 20"),
    ({"devices": {"computer": 21}}, "1 to 20"), ({"actor": " "}, "name")])
def test_a_bad_start_is_refused_and_records_nothing(app_db, log, tmp_path, change, word):
    with pytest.raises(ValueError, match=word):
        begin(app_db, log, tmp_path, **change)
    assert log.entries() == []


def test_a_scene_starts_with_no_items_and_only_once(app_db, log, tmp_path):
    book = begin(app_db, log, tmp_path, items=[UNVERIFIED], devices={})
    assert shown(book) == []
    with pytest.raises(ValueError, match="already"):
        begin(app_db, log, tmp_path)


def test_a_scene_is_refused_for_own_experiments_and_failed_checks(app_db, log, tmp_path, folder):
    own = write_own_case(tmp_path / "own")
    importer.import_case(app_db, log, own, "analyst")
    with pytest.raises(ValueError, match="simulated cases only"):
        begin(app_db, log, own)
    (own / "clip.mov").write_bytes(b"x")
    with pytest.raises(ValueError, match="checks"):
        begin(app_db, log, own)


def test_the_reserved_id_has_no_scene(app_db, log, tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "KNOWLEDGE_LOG", log.case_id)
    with pytest.raises(ValueError, match="reserved"):
        begin(app_db, log, tmp_path)


# Marking

@pytest.mark.parametrize("status, reason", [
    (COLLECTED, ""), (NOT_FOUND, "Searched the room twice"), (NOT_APPLICABLE, "It was raining")])
def test_a_mark_is_recorded_with_who_and_when(book, log, status, reason):
    mark(book, status=status, reason=reason)
    row, entry = book.read().rows[0], log.entries()[-1]
    assert (row.status, row.marks[-1].reason) == (status, reason)
    assert (entry.action, entry.actor, entry.timestamp) == (
        "SCENE_MARK", "Asha", row.marks[-1].at)
    assert [r.status for r in book.read().rows[1:]] == [NOT_MARKED] * 3


@pytest.mark.parametrize("change, word", [
    ({"status": NOT_FOUND}, "reason"), ({"status": NOT_APPLICABLE, "reason": " "}, "reason"),
    ({"status": None}, "choose"), ({"status": "done"}, "choose"),
    ({"status": NOT_MARKED}, "choose"), ({"actor": ""}, "name"),
    ({"reason": "a\u202eb"}, "reason"), ({"reason": "x" * 501}, "reason"),
    ({"wanted": ROAD}, "not on the list"), ({"device": "mobile phone 1"}, "not on the list"),
    ({"wanted": PHONE, "device": "mobile phone 3"}, "not on the list")])
def test_a_bad_mark_is_refused(book, log, change, word):
    with pytest.raises(ValueError, match=word):
        mark(book, **change)
    assert len(log.entries()) == 1


def test_a_correction_is_a_new_entry_and_the_earlier_mark_stays(book, log):
    mark(book)
    with pytest.raises(ValueError, match="why"):
        mark(book, status=NOT_FOUND, reason="Not there")
    mark(book, status=NOT_FOUND, reason="Not there", why_corrected="Wrong item picked")
    row = book.read().rows[0]
    assert [m.status for m in row.marks] == [COLLECTED, NOT_FOUND]
    assert row.marks[1].why_corrected == "Wrong item picked"
    mark(book, status=NOT_MARKED, why_corrected="Marked too early")
    assert book.read().rows[0].status == NOT_MARKED
    assert [e.action for e in log.entries()] == ["SCENE_LIST"] + ["SCENE_MARK"] * 3


def test_a_mark_made_in_another_window_is_not_overwritten(book):
    mark(book)
    with pytest.raises(ValueError, match="marked again"):
        mark(book, status=NOT_FOUND, reason="x", why_corrected="y", seen=0)


def test_nothing_is_recorded_while_the_case_is_being_changed_elsewhere(
        app_db, book, log, case_id):
    with importer.only_one_change(app_db, case_id):
        with pytest.raises(ValueError, match="being changed"):
            mark(book)
    assert len(log.entries()) == 1


# The list changing

def test_an_item_that_is_no_longer_verified_cannot_be_marked(book):
    mark(book, THEFT)
    now = [dataclasses.replace(i, verified=False) if i is THEFT else i for i in ITEMS]
    assert outdated(book.read(), now) and not outdated(book.read(), ITEMS)
    with pytest.raises(ValueError, match="no longer verified"):
        mark(book, THEFT, status=NOT_FOUND, reason="x", why_corrected="y", items=now)
    book.update("theft or burglary", TWO_PHONES, "Asha", now)
    row = book.read().row(THEFT.id, "")
    assert not row.listed and row.status == COLLECTED  # still in the record
    with pytest.raises(ValueError, match="not on the list"):
        mark(book, THEFT, items=now)


def test_a_new_version_of_an_item_makes_the_list_outdated(book):
    mark(book)
    now = [dataclasses.replace(SCENE_PHOTOS, version="2", page=9)] + ITEMS[1:]
    assert outdated(book.read(), now)
    with pytest.raises(ValueError, match="update the list"):
        mark(book, status=NOT_FOUND, reason="x", why_corrected="y", items=now)
    book.update("theft or burglary", TWO_PHONES, "Asha", now)
    row = book.read().row(SCENE_PHOTOS.id, "")
    assert (row.item["version"], row.status) == ("2", COLLECTED)


def test_devices_can_be_added_but_not_removed(book):
    book.update("theft or burglary", {"mobile phone": 3, "computer": 1}, "Asha", ITEMS)
    assert "mobile phone 3" in [r.device for r in book.read().rows]
    with pytest.raises(ValueError, match="cannot be removed"):
        book.update("theft or burglary", {"mobile phone": 3}, "Asha", ITEMS)


# Photos

@pytest.mark.parametrize("data, suffix", [(JPEG, ".jpg"), (PNG, ".png")])
def test_a_photo_is_kept_unchanged_and_its_own_hash_is_logged(book, log, scenes, data, suffix):
    add_photo(book, data, PHONE, "mobile phone 2")
    entry, photo = log.entries()[-1], book.read().photos[0]
    assert entry.action == "SCENE_PHOTO STAGED"
    assert entry.file_hash == photo.sha256 == hashlib.sha256(data).hexdigest()
    kept = scenes / log.case_id / entry.file_path
    assert kept.read_bytes() == data and kept.suffix == suffix
    assert (photo.item, photo.device) == (PHONE.id, "mobile phone 2")
    assert "GPS" not in str(entry) and "12.97" not in str(entry)


@pytest.mark.parametrize("data, change, word", [
    (JPEG, {"staged": False}, "staged"), (JPEG, {"actor": ""}, "name"),
    (b"", {}, "JPEG or PNG"), (b"\x00\x00\x00\x18ftypheic", {}, "JPEG or PNG"),
    (b"<svg xmlns='x'/>", {}, "JPEG or PNG"),
    (JPEG + bytes(20_000_000), {}, "20 MB"), (JPEG, {"wanted": ROAD}, "not on the list")])
def test_a_bad_photo_is_refused(book, log, data, change, word):
    with pytest.raises(ValueError, match=word):
        add_photo(book, data, **change)
    assert len(log.entries()) == 1


def test_a_photo_is_added_once_per_item_and_can_be_withdrawn_but_stays(book, log, scenes):
    add_photo(book)
    with pytest.raises(ValueError, match="already"):
        add_photo(book)
    add_photo(book, wanted=SCENE_PHOTOS)
    photo = book.read().photos[0]
    with pytest.raises(ValueError, match="reason"):
        book.withdraw_photo(photo.sequence, "Asha", "")
    book.withdraw_photo(photo.sequence, "Asha", "Shows a real person")
    gone = book.read().photos[0]
    assert gone.withdrawn.reason == "Shows a real person" and gone.withdrawn.actor == "Asha"
    assert (scenes / log.case_id / log.entries()[1].file_path).read_bytes() == JPEG
    with pytest.raises(ValueError, match="no such photo"):
        book.withdraw_photo(photo.sequence, "Asha", "again")
    add_photo(book)  # it can be added again


# Before, during and after an import

def test_before_an_import_the_case_has_no_evidence_but_no_failed_check(
        app_db, log, book, tmp_path):
    review = load_review(app_db, log, tmp_path / "none")
    assert review.problems == [] and not review.imported
    assert review.data_label == "SIMULATED DATA" and review.findings == []
    assert "no evidence imported" in format_review(review)
    assert "CHECKS FAILED" not in format_review(review)


def test_evidence_is_imported_after_a_scene_into_the_same_log(app_db, log, book, folder):
    mark(book)
    before = log.entries()
    result = importer.import_case(app_db, log, folder, "analyst")
    review = load_review(app_db, log, folder)
    assert result.events == 34 and review.imported and review.problems == []
    assert review.findings and review.scene.rows[0].status == COLLECTED
    assert log.entries()[:len(before)] == before
    mark(book, THEFT)  # the scene goes on after the import
    assert load_review(app_db, log, folder).problems == []


def test_a_failed_import_after_a_scene_can_be_tried_again(app_db, log, book, folder):
    good = (folder / "gate_access.csv").read_bytes()
    (folder / "gate_access.csv").write_bytes(b"wrong\n")
    with pytest.raises(importer.CaseError):
        importer.import_case(app_db, log, folder, "analyst")
    review = load_review(app_db, log, folder)
    assert review.problems == [] and not review.imported and review.scene
    (folder / "gate_access.csv").write_bytes(good)
    importer.import_case(app_db, log, folder, "analyst")
    assert load_review(app_db, log, folder).problems == []


def test_an_own_experiment_cannot_join_a_simulated_scene(app_db, log, book, tmp_path):
    with pytest.raises(ValueError, match="simulated scene"):
        importer.import_case(app_db, log, write_own_case(tmp_path / "own"), "analyst")
    review = load_review(app_db, log, tmp_path / "own")
    assert not review.imported and review.data_label == "SIMULATED DATA"


def test_a_scene_can_start_after_an_import(app_db, log, folder):
    importer.import_case(app_db, log, folder, "analyst")
    begin(app_db, log, folder)
    assert load_review(app_db, log, folder).problems == []


def test_lost_events_are_still_a_failed_check(app_db, log, book, folder, monkeypatch):
    from caselens import review
    importer.import_case(app_db, log, folder, "analyst")
    monkeypatch.setattr(review, "stored_events", lambda conn, case: [])
    assert "nothing has been imported" in load_review(app_db, log, folder).problems[0]


# Failed checks

@pytest.mark.parametrize("which", ["SCENE_LIST", "SCENE_MARK", "SCENE_PHOTO STAGED",
                                   "SCENE_PHOTO_WITHDRAW"])
@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_a_damaged_scene_file_is_a_failed_check(app_db, log, book, scenes, tmp_path, which, damage):
    mark(book)
    add_photo(book)
    book.withdraw_photo(book.read().photos[0].sequence, "Asha", "Wrong one")
    entry = next(e for e in log.entries() if e.action == which)
    path = scenes / log.case_id / entry.file_path
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b" ")
    review = load_review(app_db, log, tmp_path)
    assert f"entry {entry.sequence}" in review.problems[0]
    count = len(log.entries())
    with pytest.raises(ValueError, match="entry"):
        mark(book, THEFT, seen=0)
    assert len(log.entries()) == count
    made = report.build_report(app_db, log, tmp_path, "analyst")
    text = made.data.decode()
    assert not made.passed and "CHECKS FAILED" in text
    assert "Photograph the scene" not in text and "Scene record</h2>" not in text


def test_a_damaged_log_stops_the_scene(app_db, log, book, tmp_path):
    log.anchor_path.unlink()
    with pytest.raises(TamperError):
        mark(book, seen=0)
    review = load_review(app_db, log, tmp_path)
    assert review.problems and review.scene is None
    assert review.data_label == "DATA TYPE NOT VERIFIED"


# The report

def page(app_db, log, folder):
    made = report.build_report(app_db, log, folder, "analyst")
    return made, made.data.decode("utf-8")


def test_a_report_before_an_import_has_the_scene_and_says_no_evidence(
        app_db, log, book, tmp_path):
    mark(book, PHONE, "mobile phone 1", NOT_FOUND, reason="<b>Not</b> in the bag")
    mark(book)
    mark(book, status=NOT_APPLICABLE, reason="Dark", why_corrected="Wrong button")
    digest = add_photo(book, wanted=SCENE_PHOTOS)
    made, text = page(app_db, log, tmp_path)
    assert made.passed and made.recorded and not made.imported
    assert "NO EVIDENCE IMPORTED" in text and "CHECKS FAILED" not in text
    assert "NO EVIDENCE IMPORTED. FILES AND CUSTODY LOG PASSED" in text and "SIMULATED DATA" in text
    assert "<h2>Findings</h2>" not in text and "<h2>Scene record</h2>" in text
    assert "NOT MARKED: 2 of 4" in text and "does not say whether" in text
    assert text.count("<td>NOT MARKED</td>") == 2
    for part in ("&lt;b&gt;Not&lt;/b&gt; in the bag", "Wrong button", "STAGED", "Asha",
                 "theft or burglary", "mobile phone 2", hashlib.sha256(JPEG).hexdigest(),
                 "own words, not checked", "may be incomplete", "Scene guide, version 1, page 1"):
        assert part in text, part
    assert digest == hashlib.sha256(JPEG).hexdigest()
    assert "GPS" not in text and "<img" not in text
    for word in ("guilt", "innocen"):
        assert word not in text.lower()


def test_a_report_after_an_import_has_both(app_db, log, book, folder):
    importer.import_case(app_db, log, folder, "analyst")
    made, text = page(app_db, log, folder)
    assert made.passed and made.imported and "FILES AND CUSTODY LOG PASSED" in text
    assert "<h2>Findings</h2>" in text and "NOT MARKED: 4 of 4" in text
    assert "NO EVIDENCE IMPORTED" not in text


def test_a_report_of_a_scene_without_items_does_not_read_as_nothing_to_do(
        app_db, log, tmp_path):
    begin(app_db, log, tmp_path, items=[])
    _, text = page(app_db, log, tmp_path)
    assert "no verified checklist items" in text and "nothing to do" in text


def test_the_report_command_says_that_no_evidence_was_imported(
        settings, log, book, case_id, tmp_path, capsys):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    assert report.main([str(tmp_path), "--case-id", case_id], on_test_db,
                       log.anchor_path.parent, tmp_path / "out") == 0
    assert "NO EVIDENCE IMPORTED" in capsys.readouterr().out


def test_an_unfinished_import_still_has_its_files_checked(app_db, log, book, folder):
    register_file(log, folder, "case.json", "analyst")
    assert load_review(app_db, log, folder).problems == []
    (folder / "case.json").write_bytes(b"{}")
    review = load_review(app_db, log, folder)
    assert "case.json has changed" in review.problems[0]


def test_what_was_shown_is_kept_with_the_list(book, log, scenes):
    entry, = log.entries()
    kept = json.loads((scenes / log.case_id / entry.file_path).read_bytes())
    assert kept["simulated"] is True and kept["devices"] == TWO_PHONES
    assert [i["quote"] for i in kept["items"]] == [
        i.quote for i in select(ITEMS, "theft or burglary", TWO_PHONES)]
