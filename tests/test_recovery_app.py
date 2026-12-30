"""What the screen and the command line do with a save that was cut off."""

import dataclasses
import uuid
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import (answers, cases, config, custody, exhibits, importer, knowledge, report,
                      review, scene)
from caselens.custody import CustodyLog
from caselens.db import connect

APP = str(Path(__file__).resolve().parent.parent / "app.py")


class Stop(BaseException):
    pass


@pytest.fixture
def on_test_db(settings, tmp_path, monkeypatch):
    chosen = dataclasses.replace(settings, database=settings.test_database)
    monkeypatch.setattr(config, "load_settings", lambda path=None: chosen)
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    monkeypatch.setattr(cases, "DEMOS", tmp_path / "demo")
    monkeypatch.setattr(knowledge, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "exhibits")
    return chosen


@pytest.fixture
def demo(app_db, settings, on_test_db):
    log_conn = connect(settings, settings.test_database)
    case_id, folder, _ = cases.load_demo(app_db, log_conn, "analyst")
    yield CustodyLog(log_conn, case_id, importer.ANCHOR_DIR), folder
    log_conn.close()


def cut_off(log, monkeypatch, place):
    def stop(*_):
        raise Stop
    with monkeypatch.context() as patch:
        patch.setattr(CustodyLog, place, stop)
        with pytest.raises(Stop):
            log.append("Asha", "NOTE two")


def shown(screen):
    return "\n".join([t.value.to_csv(index=False) for t in screen.dataframe] + [
        e.value for kind in (screen.text, screen.warning, screen.error, screen.info,
                             screen.caption) for e in kind])


def open_demo(demo):
    log, folder = demo
    screen = AppTest.from_file(APP, default_timeout=60)
    screen.session_state["case"] = (log.case_id, str(folder))
    screen.run()
    assert not screen.exception
    return screen


@pytest.mark.parametrize("place, note, says", [
    ("_save_anchor", "RECOVERED entry", "so the save was finished"),
    ("_insert", "ENTRY_NOT_SAVED planned as", "that entry is not in the log"),
])
def test_opening_a_case_settles_the_save_and_says_so(demo, monkeypatch, place, note, says):
    cut_off(demo[0], monkeypatch, place)
    text = shown(open_demo(demo))
    assert "Checks failed" not in text and note in text and says in text
    again = shown(open_demo(demo))  # it stays in view with the log
    assert says in again and again.count(note) == text.count(note)


def test_opening_a_case_does_not_settle_an_added_entry(demo, monkeypatch):
    log, _ = demo
    cut_off(log, monkeypatch, "_save_anchor")
    log.pending_path.unlink()
    text = shown(open_demo(demo))
    assert "Checks failed" in text and "after the saved latest hash" in text
    assert "RECOVERED" not in text


def test_a_case_being_saved_elsewhere_is_not_called_failed(demo, settings, monkeypatch):
    log, _ = demo
    cut_off(log, monkeypatch, "_save_anchor")
    monkeypatch.setattr(custody, "SAVE_WAIT", 0.2)
    other = connect(settings, settings.test_database)
    try:
        with custody.only_one_change(other, log.case_id):
            text = shown(open_demo(demo))
    finally:
        other.close()
    assert "being changed in another window" in text and "Checks failed" not in text


def test_the_command_lines_settle_it_too(demo, on_test_db, monkeypatch, tmp_path, capsys):
    log, folder = demo
    args = [str(folder), "--case-id", log.case_id]
    cut_off(log, monkeypatch, "_save_anchor")
    assert review.main(args, on_test_db, importer.ANCHOR_DIR) == 0
    assert "so the save was finished" in capsys.readouterr().out
    cut_off(log, monkeypatch, "_save_anchor")
    monkeypatch.setattr(report, "make_pdf", lambda page, marks: b"%PDF")
    assert report.main(args, on_test_db, importer.ANCHOR_DIR, tmp_path / "reports") == 0
    assert "so the save was finished" in capsys.readouterr().out


def test_the_knowledge_base_settles_it_too(settings, on_test_db, monkeypatch):
    conn = connect(settings, settings.test_database)
    log = CustodyLog(conn, knowledge.KNOWLEDGE_LOG, importer.ANCHOR_DIR)
    cut_off(log, monkeypatch, "_save_anchor")
    screen = AppTest.from_file(APP, default_timeout=60).run()
    screen.radio(key="view").set_value("Knowledge base").run()
    conn.close()
    assert not screen.exception
    assert "so the save was finished" in shown(screen)
    assert "failed its check" not in shown(screen)
