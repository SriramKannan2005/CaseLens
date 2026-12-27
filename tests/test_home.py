"""The home screen: demo case, open case and new scene, against the test database."""

import dataclasses
import uuid
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import answers, cases, config, importer, knowledge, ollama, scene
from caselens.custody import CustodyLog

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def home(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "load_settings", lambda path=None: dataclasses.replace(
        settings, database=settings.test_database))
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    monkeypatch.setattr(cases, "DEMOS", tmp_path / "demo")
    monkeypatch.setattr(knowledge, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    return AppTest.from_file(APP, default_timeout=60).run()


def shown(screen):
    return "\n".join([t.value.to_csv(index=False) for t in screen.dataframe] + [
        e.value for kind in (screen.text, screen.warning, screen.error, screen.info,
                             screen.success, screen.caption, screen.subheader,
                             screen.markdown)
        for e in kind])


def press(screen, key):
    screen.button(key=key).click().run()
    assert not screen.exception
    return screen


def new_case(screen, case_id):
    screen.text_input(key="new_id").set_value(case_id)
    return press(screen, "new_scene")


def test_home_offers_three_ways_in_and_shows_no_results(home):
    assert not home.exception and not home.error
    assert {"load_demo", "open_case", "new_scene"} <= {b.key for b in home.button}
    assert home.warning[0].value.startswith("NO CASE OPEN")
    assert not home.tabs and "HARD" not in shown(home)


def test_the_demo_is_really_generated_and_imported_under_a_new_id_each_time(
        home, tmp_path, monkeypatch):
    calls = []
    real = importer.import_case
    monkeypatch.setattr(importer, "import_case",
                        lambda conn, log, *a: calls.append(log.case_id) or real(conn, log, *a))
    press(home, "load_demo")
    assert not home.error and home.warning[0].value.startswith("SIMULATED DATA")
    assert "IMPORT_COMPLETE" in shown(home) and "HARD  subject P1" in shown(home)
    assert calls[0] in shown(home) and "Imported" in shown(home)
    press(home, "close_case")
    press(home, "load_demo")
    assert len(set(calls)) == 2
    assert sorted(p.name for p in (tmp_path / "demo").iterdir()) == sorted(calls)


def test_the_demo_works_with_ollama_switched_off(home, monkeypatch):
    def off(*args, **kwargs):
        raise AssertionError("the demo asked for the model")

    monkeypatch.setattr(ollama, "Ollama", off)
    press(home, "load_demo")
    press(home, "check_speed")
    press(home, "build_report")
    assert not home.error and len(home.get("download_button")) == 1


def test_a_demo_that_cannot_be_made_says_so_and_opens_nothing(home, monkeypatch):
    def full(*args, **kwargs):
        raise OSError("the disk is full")

    monkeypatch.setattr(cases, "generate_case", full)
    press(home, "load_demo")
    assert "Nothing was imported" in shown(home) and "the disk is full" in shown(home)
    assert home.warning[0].value.startswith("NO CASE OPEN") and not home.tabs


def test_a_case_is_opened_again_from_the_list(home):
    press(home, "load_demo")
    case_id = home.session_state["case"][0]
    press(home, "close_case")
    assert home.warning[0].value.startswith("NO CASE OPEN") and "HARD" not in shown(home)
    home.selectbox(key="open_id").set_value(case_id).run()
    press(home, "open_case")  # the folder of a demo case is filled in
    assert not home.error and "HARD  subject P1" in shown(home)


def test_the_wrong_folder_withholds_findings_and_says_what_to_do(home, tmp_path):
    press(home, "load_demo")
    case_id = home.session_state["case"][0]
    press(home, "close_case")
    home.selectbox(key="open_id").set_value(case_id).run()
    home.text_input(key=f"open_dir_{case_id}").set_value(str(tmp_path))
    press(home, "open_case")
    assert "Checks failed" in shown(home) and "HARD  subject" not in shown(home)
    assert "wrong folder" in shown(home)


def test_a_new_scene_opens_an_empty_case_that_says_what_to_do_next(home):
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert not home.error and "No evidence imported" in shown(home)
    assert home.warning[0].value.startswith("NO EVIDENCE IMPORTED")  # the case is open
    keys = {b.key for b in home.button}
    assert {"scene_start", "import"} <= keys


@pytest.mark.parametrize("case_id", ["", "not allowed!", "knowledge-base"])
def test_a_new_scene_refuses_an_id_that_cannot_be_used(home, case_id):
    new_case(home, case_id)
    assert home.error and home.warning[0].value.startswith("NO CASE OPEN")


def test_a_new_scene_refuses_an_id_already_in_use(home):
    press(home, "load_demo")
    case_id = home.session_state["case"][0]
    press(home, "close_case")
    new_case(home, case_id)
    assert "already in use" in shown(home)
    assert home.warning[0].value.startswith("NO CASE OPEN")


def test_the_list_holds_cases_only_newest_first(app_db, tmp_path):
    ids = [f"test-{uuid.uuid4().hex}" for _ in range(2)]
    for case_id in (*ids, "knowledge-base"):
        if case_id != "knowledge-base":
            CustodyLog(app_db, case_id, tmp_path).append("a", "NOTE")
    found = [c for c, _ in cases.known_cases(app_db)]
    assert "knowledge-base" not in found
    assert found.index(ids[1]) < found.index(ids[0])


def test_an_unreachable_database_says_what_to_do(home, monkeypatch):
    def down(path=None):
        raise OSError("connection refused")

    monkeypatch.setattr(config, "load_settings", down)
    home.run()
    assert "Cannot connect to the database" in shown(home) and "MySQL" in shown(home)
