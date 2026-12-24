"""The screen, run without a browser, against the test database."""

import dataclasses
import json
import uuid
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import config, importer
from caselens.generate import generate_case

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


@pytest.fixture
def screen(settings, tmp_path, monkeypatch):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    monkeypatch.setattr(config, "load_settings", lambda path=None: on_test_db)
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    return AppTest.from_file(APP, default_timeout=60).run()


def open_case(screen, folder):
    screen.sidebar.text_input(key="case_dir").set_value(str(folder))
    screen.sidebar.text_input(key="case_id").set_value(f"test-{uuid.uuid4().hex}")
    screen.run()
    screen.sidebar.button(key="import").click().run()
    assert not screen.exception
    return screen


def texts(screen):
    return "\n".join(t.value for t in screen.text)


def tables(screen):
    return "\n".join(t.value.to_csv(index=False) for t in screen.dataframe)


def test_the_screen_is_labelled_simulated_before_anything_is_loaded(screen):
    assert not screen.exception
    assert "SIMULATED DATA" in screen.warning[0].value


def test_it_shows_files_timeline_conflicts_speed_and_custody(screen, folder):
    open_case(screen, folder)
    assert not screen.error
    assert [t.label for t in screen.tabs] == [
        "Files and hashes", "Timeline", "Conflicts", "Speed check", "Custody log"]
    shown = tables(screen)
    for expected in ("camera.avi", "matches", "gate_access.csv", "Lab Block",
                     "time unknown", "IMPORT_COMPLETE", "cctv_log.csv,estimated"):
        assert expected in shown, expected
    conflicts = texts(screen)
    assert "HARD  subject P1" in conflicts and "cctv_log.csv line" in conflicts
    assert "travel time:" in conflicts and "NONE  subject" not in conflicts


def test_consistent_pairs_are_shown_only_on_request(screen, folder):
    open_case(screen, folder)
    screen.checkbox(key="show_all").check().run()
    assert "NONE  subject" in texts(screen)


def test_the_speed_verdict_follows_the_frames_picked(screen, folder):
    open_case(screen, folder)
    truth = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))["speed"]
    assert "UNDETERMINED" in [s.value for s in screen.subheader]  # nothing picked yet
    screen.slider(key="start_frame").set_value(truth["start_frame"])
    screen.slider(key="end_frame").set_value(truth["end_frame"])
    screen.run()
    assert truth["expected"] in [s.value for s in screen.subheader]
    assert "average speed between the two marks" in texts(screen)


def test_a_changed_file_is_shown_and_findings_are_withheld(screen, folder):
    open_case(screen, folder)
    path = folder / "cctv_log.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    screen.run()
    assert not screen.exception
    assert any("No findings" in e.value for e in screen.error)
    assert "cctv_log.csv has changed" in texts(screen)
    assert "subject P1" not in texts(screen) and not screen.slider


def test_bad_rows_are_listed_and_nothing_is_imported(screen, folder):
    (folder / "gate_access.csv").write_bytes(b"wrong\n")
    open_case(screen, folder)
    assert "gate_access.csv line 1" in texts(screen)
    assert any("Nothing was imported" in e.value for e in screen.error)


def test_it_never_speaks_of_guilt(screen, folder):
    open_case(screen, folder)
    everything = " ".join([texts(screen), tables(screen)] + [
        e.value for kind in (screen.warning, screen.markdown, screen.subheader, screen.caption)
        for e in kind]).lower()
    for word in ("guilt", "innocen", "liar"):
        assert word not in everything, word
