"""The home screen: demo case, open case and new scene, against the test database."""

import dataclasses
import uuid
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import (answers, cases, config, custodychecks, exhibitdemo, exhibits, homeview,
                      importer, knowledge, ollama, scene)
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.review import load_review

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
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "exhibits")
    return AppTest.from_file(APP, default_timeout=60).run()


def shown(screen):
    return "\n".join([t.value.to_csv(index=False) for t in screen.dataframe] + [
        e.value for kind in (screen.text, screen.warning, screen.error, screen.info,
                             screen.success, screen.caption, screen.subheader,
                             screen.markdown)
        for e in kind] + [drawn(screen)])


def drawn(screen):
    return "\n".join(h.proto.body for h in screen.get("html") if "<style>" not in h.proto.body)


def press(screen, key):
    screen.button(key=key).click().run()
    assert not screen.exception
    return screen


def new_case(screen, case_id):
    screen.text_input(key="new_id").set_value(case_id)
    return press(screen, "new_scene")


def test_home_offers_three_ways_in_and_shows_no_results(home, app_db, case_id, tmp_path):
    CustodyLog(app_db, case_id, tmp_path / "anchors").append("tester", "NOTE")  # a case to open
    home.run()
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


def test_the_demo_holds_records_and_exhibits_from_the_same_day(app_db, settings, home):
    conn = connect(settings, settings.test_database)
    try:
        case_id, folder, _ = cases.load_demo(app_db, conn, "analyst")
        found = load_review(app_db, CustodyLog(conn, case_id, importer.ANCHOR_DIR), folder)
        alone = load_review(app_db, CustodyLog(conn, exhibitdemo.load_exhibit_demo(app_db, conn),
                                               importer.ANCHOR_DIR), "")
    finally:
        conn.close()
    assert not found.problems and found.data_label == "SIMULATED DATA"
    assert {"HARD", "SOFT", "GAP"} <= {f.label for f in found.findings}
    assert [e.number for e in found.exhibits.exhibits] == [f"EX-{n}" for n in range(1, 9)]
    kinds = [[[f.kind for f in custodychecks.check(e)] for e in r.exhibits.exhibits]
             for r in (found, alone)]
    assert kinds[0] == kinds[1] and kinds[0][0] == [] and kinds[0][2]
    records = {e.start_time.date() for e in found.events if e.start_time}
    collected = {e.events[0].at.date() for e in found.exhibits.exhibits  # the rest was made in the lab later
                 if e.place != "Example laboratory"}
    assert collected == records


def test_a_demo_cut_short_opens_what_was_imported_and_says_so(home, monkeypatch):
    def full(*args, **kwargs):
        raise OSError("the disk is full")

    monkeypatch.setattr(exhibitdemo, "add_exhibits", full)
    press(home, "load_demo")
    assert "not every exhibit was entered" in shown(home) and "the disk is full" in shown(home)
    assert "Nothing was imported" not in shown(home) and "HARD  subject P1" in shown(home)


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


@pytest.fixture
def only(app_db, monkeypatch):
    """The home screen lists only the given cases, whatever else is in the test database."""
    real = cases.known_cases

    def keep(*ids):
        monkeypatch.setattr(cases, "known_cases",
                            lambda conn: [k for k in real(conn) if k[0] in ids])
    keep()
    return keep


def test_the_home_screen_has_one_large_button_two_cards_and_three_steps(home):
    assert [b.label for b in home.button if b.proto.type == "primary"] == ["Try the demo"]
    text = drawn(home)
    for words in ("CaseLens", "Open a case", "Start a scene", "How it works", "Collect",
                  "Check custody", "Report", "Recent cases"):
        assert words in text
    assert text.count("What happens next") == 3


def test_technical_things_are_only_under_advanced(home):
    advanced = next(e for e in home.expander if e.label == "Advanced")
    inside = {w.key for kind in (advanced.button, advanced.selectbox, advanced.text_input)
              for w in kind}
    everywhere = {w.key for kind in (home.button, home.selectbox, home.text_input) for w in kind}
    technical = {k for k in everywhere if k in ("load_exhibit_demo", "open_library", "open_id",
                                                "open_case") or k.startswith("open_dir_")}
    assert technical and technical <= inside
    for word in ("folder", "database", "hash", "import", "python"):
        assert word not in drawn(home).lower()


def test_with_no_cases_it_says_what_to_do(home, only):
    home.run()
    assert "No cases yet" in drawn(home) and "Try the demo" in drawn(home)


def test_recent_cases_are_cards_with_a_status_checked_now(home, only, app_db, settings, tmp_path):
    case_id = exhibitdemo.load_exhibit_demo(app_db, app_db)
    only(case_id)
    home.run()
    assert "8 exhibits" in drawn(home) and (
        "Files and log passed, 9 flags need explanation" in drawn(home))
    assert "SIMULATED" in drawn(home)
    record = next(p for p in (tmp_path / "exhibits" / case_id).rglob("*") if p.is_file())
    record.write_bytes(record.read_bytes() + b" ")
    home.run()
    assert "Checks failed" in drawn(home)
    assert "flag" not in drawn(home) and "passed" not in drawn(home) and "4 exhibits" not in drawn(home)


def test_a_recent_case_opens_from_its_card(home, only, monkeypatch):
    monkeypatch.setattr(exhibitdemo, "add_exhibits", lambda *a, **k: None)  # so nothing is flagged
    press(home, "load_demo")
    case_id = home.session_state["case"][0]
    press(home, "close_case")
    only(case_id)
    home.run()
    assert "Files and log passed" in drawn(home)
    press(home, f"recent_{case_id}")
    assert not home.error and "HARD  subject P1" in shown(home)


def test_a_case_with_an_unknown_folder_is_not_called_failed(home, only, monkeypatch, tmp_path):
    press(home, "load_demo")
    case_id, folder = home.session_state["case"]
    press(home, "close_case")
    only(case_id)
    monkeypatch.setattr(cases, "usual_folder", lambda case_id: "")
    home.run()
    assert "Checked when you open it" in drawn(home) and "Checks failed" not in drawn(home)
    press(home, f"recent_{case_id}")  # it asks, instead of opening a case that must fail
    assert "case" not in home.session_state and "Advanced" in home.info[0].value
    assert home.selectbox(key="open_id").value == case_id
    home.text_input(key=f"open_dir_{case_id}").set_value(folder)
    press(home, "open_case")
    assert "HARD  subject P1" in shown(home)


def test_every_case_can_be_found_without_a_dropdown(home, only, app_db, tmp_path):
    ids = [f"test-{uuid.uuid4().hex}" for _ in range(homeview.RECENT + 2)]
    for case_id in ids:
        CustodyLog(app_db, case_id, importer.ANCHOR_DIR).append("a", "NOTE")
    only(*ids)
    home.run()
    keys = {b.key for b in home.button}
    assert sum(f"recent_{i}" in keys for i in ids) == homeview.RECENT
    press(home, "see_cases")
    assert {f"listed_{i}" for i in ids} <= {b.key for b in home.button}
    home.text_input(key="find_case").set_value(ids[0][5:].upper()).run()
    assert [b.key for b in home.button if b.key.startswith("listed_")] == [f"listed_{ids[0]}"]
    home.text_input(key="find_case").set_value("no such case").run()
    assert "No case has that in its name" in shown(home)


def test_a_new_scene_opens_on_the_scene_step(home):
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert home.session_state["step"] == "Scene"
