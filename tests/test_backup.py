"""Backing up data/exhibits and data/scenes, and checking a backup."""

import dataclasses
import json
import os
import shutil

import pytest

from caselens import backup, exhibits, lab, scene
from caselens.checklist import CASE_TYPES, DEVICE_TYPES
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.exhibits import Exhibits
from caselens.lab import QUESTION, Lab
from caselens.review import load_review

ROOT = backup.ROOT


@pytest.fixture
def anchors(tmp_path, monkeypatch):
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "data" / "exhibits")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "data" / "scenes")
    return tmp_path / "anchors"


@pytest.fixture
def log(settings, case_id, anchors):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, anchors)
    conn.close()


@pytest.fixture
def filled(app_db, log, tmp_path):
    """A case with one scene entry and two exhibit entries."""
    scene.Scene(log).start(load_review(app_db, log, tmp_path), CASE_TYPES[0],
                           {DEVICE_TYPES[0]: 1}, "Asha", True, [])
    book = Exhibits(log)
    for name in ("Officer A", "Officer B"):
        book.register(load_review(app_db, log, tmp_path), name, "person", "Asha", True)
    return log


@pytest.fixture
def made(filled, tmp_path):
    return backup.make(tmp_path / "elsewhere")


def files(folder):
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.name != backup.MANIFEST)


def found(folder, log=None, anchors=None):
    result = backup.check(folder, log and log.conn, anchors, log and [log.case_id])
    return " | ".join(result.problems)


def test_a_backup_holds_the_exact_bytes_of_both_folders(made, filled):
    kept = {p.relative_to(made.folder).as_posix(): p.read_bytes() for p in files(made.folder)}
    source = exhibits.EXHIBITS.parent
    assert kept == {p.relative_to(source).as_posix(): p.read_bytes() for p in files(source)}
    assert len(kept) == made.files == 3
    assert {name.split("/")[0] for name in kept} == {"exhibits", "scenes"}


def test_a_good_backup_passes_with_and_without_the_custody_log(made, filled, anchors):
    assert found(made.folder) == ""
    result = backup.check(made.folder, filled.conn, anchors, [filled.case_id])
    assert result.problems == [] and result.compared == 3 and result.files == 3


def test_making_a_backup_changes_and_deletes_nothing(filled, tmp_path):
    source = exhibits.EXHIBITS.parent
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files(source)}
    entries = filled.entries()
    first, second = (backup.make(tmp_path / "elsewhere") for _ in range(2))
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files(source)} == before
    assert filled.entries() == entries
    assert first.folder != second.folder and first.folder.is_dir()


def test_a_changed_missing_or_extra_file_is_found(made):
    first, second, _ = files(made.folder)
    data = first.read_bytes()
    first.write_bytes(data[:-1] + b"x")
    assert "has changed" in found(made.folder) and first.name in found(made.folder)
    first.write_bytes(data)
    second.rename(second.with_name("other.json"))
    problems = found(made.folder)
    assert "is missing" in problems and "is not in the list" in problems


@pytest.mark.parametrize("change", [
    lambda m: "not json", lambda m: "[]", lambda m: json.dumps({**m, "files": {}}),
    lambda m: json.dumps({**m, "files": {"../../outside.txt": "a" * 64}}),
    lambda m: json.dumps({**m, "files": {"C:/outside.txt": "a" * 64}}),
])
def test_a_changed_list_is_found(made, change):
    path = made.folder / backup.MANIFEST
    path.write_text(change(json.loads(path.read_text(encoding="utf-8"))), encoding="utf-8")
    assert found(made.folder)


def test_a_backup_of_a_file_that_was_already_changed_is_found_by_the_custody_log(
        filled, anchors, tmp_path):
    """The copy matches its own list, so only the log can tell."""
    path = files(exhibits.EXHIBITS)[0]
    path.write_bytes(path.read_bytes() + b" ")
    made = backup.make(tmp_path / "elsewhere")
    assert found(made.folder) == ""
    assert "differs from custody log entry" in found(made.folder, filled, anchors)


def test_an_entry_whose_file_was_already_lost_is_found_by_the_custody_log(
        filled, anchors, tmp_path):
    files(exhibits.EXHIBITS)[0].unlink()
    made = backup.make(tmp_path / "elsewhere")
    assert "has no file for custody log entry" in found(made.folder, filled, anchors)


def test_a_case_missing_from_the_backup_is_found(filled, anchors, tmp_path):
    shutil.rmtree(exhibits.EXHIBITS / filled.case_id)
    shutil.rmtree(scene.SCENES / filled.case_id)
    (exhibits.EXHIBITS / "another-case").mkdir()
    (exhibits.EXHIBITS / "another-case" / "a.json").write_bytes(b"{}")
    made = backup.make(tmp_path / "elsewhere")
    assert "has no file for custody log entry" in found(made.folder, filled, anchors)


def test_entries_made_after_the_backup_are_counted_not_called_a_fault(
        app_db, made, filled, anchors, tmp_path):
    Exhibits(filled).register(load_review(app_db, filled, tmp_path), "Officer C", "person",
                              "Asha", True)
    result = backup.check(made.folder, filled.conn, anchors, [filled.case_id])
    assert result.problems == [] and result.newer == 1


def test_a_damaged_custody_log_is_reported(made, filled, anchors):
    filled.anchor_path.unlink()
    assert "custody log" in found(made.folder, filled, anchors)


def test_a_backup_is_refused_inside_the_project_or_the_data(filled, tmp_path):
    for place in (ROOT / "backups", ROOT / "data" / "backups", exhibits.EXHIBITS / "b",
                  scene.SCENES):
        with pytest.raises(ValueError, match="outside"):
            backup.make(place)
    assert not (ROOT / "backups").exists() and not (ROOT / "data" / "backups").exists()


def test_a_backup_that_was_cut_off_does_not_look_finished(filled, tmp_path, monkeypatch):
    def stop(*_):
        raise KeyboardInterrupt
    monkeypatch.setattr(os, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        backup.make(tmp_path / "elsewhere")
    left, = (tmp_path / "elsewhere").iterdir()
    assert left.name.endswith(backup.UNFINISHED)
    assert "not a finished backup" in found(left)


def test_with_nothing_to_back_up_it_says_so(anchors, tmp_path):
    with pytest.raises(ValueError, match="nothing to back up"):
        backup.make(tmp_path / "elsewhere")


def test_the_commands(filled, anchors, settings, tmp_path, capsys):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    assert backup.main(["make", str(tmp_path / "elsewhere")]) == 0
    out = capsys.readouterr().out
    assert "3 files" in out and "does not hold the database" in out
    folder, = (tmp_path / "elsewhere").iterdir()
    assert backup.main(["check", str(folder)], on_test_db, anchors, [filled.case_id]) == 0
    assert "BACKUP CHECK PASSED" in capsys.readouterr().out
    assert backup.main(["check", str(folder), "--files-only"]) == 0
    assert "NOT COMPARED WITH THE CUSTODY LOG" in capsys.readouterr().out
    files(folder)[0].unlink()
    assert backup.main(["check", str(folder)], on_test_db, anchors, [filled.case_id]) == 1
    assert "BACKUP CHECK FAILED" in capsys.readouterr().out
    assert backup.main(["check", str(tmp_path / "nothing")], on_test_db, anchors) == 1
    assert backup.main(["make", str(ROOT / "backups")]) == 1


def test_lab_files_are_backed_up_and_compared_with_the_log(filled, app_db, anchors, tmp_path):
    Lab(filled).record(load_review(app_db, filled, tmp_path), QUESTION,
                       {"text": "Which seal was on it?", "exhibits": []}, "Asha", 0, True)
    folder = backup.make(tmp_path / "elsewhere").folder
    copy, = (folder / "lab").rglob("*.json")
    result = backup.check(folder, filled.conn, anchors, [filled.case_id])
    assert result.compared == 4 and not result.problems
    copy.unlink()
    assert "is missing" in found(folder, filled, anchors)
    shutil.rmtree(lab.LABS)
    with pytest.raises(ValueError, match="Tamper|lab file"):
        problems = load_review(app_db, filled, tmp_path).problems
        raise ValueError(problems[0])
