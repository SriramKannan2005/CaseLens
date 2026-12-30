"""The scene tab, run without a browser, against the test database."""

import dataclasses
import hashlib
import uuid
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import answers, config, importer, knowledge, scene
from caselens.checklist import Checklist
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.generate import generate_case
from caselens.knowledge import KnowledgeBase
from ownclip import write_own_case
from pdfmaker import pdf_bytes

APP = str(Path(__file__).resolve().parent.parent / "app.py")
QUOTE = "Photograph the scene before anything is moved or touched by anyone."
JPEG = b"\xff\xd8\xff\xe1 GPS made-up"


@pytest.fixture
def book(settings, tmp_path, monkeypatch):
    """A knowledge base with one approved made-up guide."""
    monkeypatch.setattr(config, "load_settings", lambda path=None: dataclasses.replace(
        settings, database=settings.test_database))
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    monkeypatch.setattr(knowledge, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    (tmp_path / "sources").mkdir()
    conn = connect(settings, settings.test_database)
    base = KnowledgeBase(CustodyLog(conn, knowledge.KNOWLEDGE_LOG, tmp_path / "anchors"),
                         tmp_path / "sources")
    approve(base, "1")
    yield Checklist(base, tmp_path / "kb")
    conn.close()


def approve(base, version):
    data = pdf_bytes([QUOTE, f"version {version}"])
    (base.folder / "guide.pdf").write_bytes(data)
    base.approve("guide.pdf", hashlib.sha256(data).hexdigest(), "owner", document="guide",
                 title="Scene guide", source="Made up", version=version, date="2026",
                 licence="Test")


def add_item(book, text, device_type="any", confirmed=True):
    made = book.add(text=text, document="guide", page=1, quote=QUOTE, case_type="any",
                    device_type=device_type, actor="Asha")
    if confirmed:
        book.confirm(made, 1, QUOTE, book.base.documents()[-1].sha256, "Ravi")


def open_case(case_dir="none", imported=False):
    screen = AppTest.from_file(APP, default_timeout=60).run()
    screen.text_input(key="new_id").set_value(f"test-{uuid.uuid4().hex}")
    screen.button(key="new_scene").click().run()
    screen.text_input(key="case_dir").set_value(str(case_dir)).run()
    if imported:
        screen.button(key="import").click().run()
    assert not screen.exception
    return screen


def start(screen):
    assert screen.selectbox(key="scene_case_type").value is None
    assert not screen.checkbox(key="scene_simulated").value
    screen.text_input(key="scene_by").set_value("Asha")
    screen.selectbox(key="scene_case_type").set_value("theft or burglary")
    screen.multiselect(key="scene_devices").set_value(["mobile phone"]).run()
    screen.number_input(key="scene_count_mobile phone").set_value(2)
    screen.checkbox(key="scene_simulated").check()
    screen.button(key="scene_start").click().run()
    assert not screen.exception


def shown(screen):
    return "\n".join([t.value for t in screen.text] + [
        t.value.to_csv(index=False) for t in screen.dataframe] + [
        e.value for kind in (screen.warning, screen.error, screen.info, screen.caption,
                             screen.subheader) for e in kind] + [
        h.proto.body for h in screen.get("html") if "<style>" not in h.proto.body])


def widget(kind, start_of_key):
    return next(w for w in kind if w.key.startswith(start_of_key))


def test_a_scene_starts_with_a_new_id_then_is_marked_and_corrected(book):
    add_item(book, "Take pictures first")
    add_item(book, "Isolate the phone", "mobile phone")
    add_item(book, "Never confirmed", confirmed=False)
    screen = open_case()
    assert "No evidence imported" in shown(screen)
    start(screen)
    text = shown(screen)
    assert screen.warning[0].value.startswith("SIMULATED DATA")
    assert "No evidence imported" in text and "Checks failed" not in text
    assert "mobile phone 2" in text and "Never confirmed" not in text
    assert "NOT MARKED: 3 of 3" in text and "may be incomplete" in text
    assert screen.selectbox(key="scene_row").value is None  # nothing is picked or marked
    screen.selectbox(key="scene_row").select_index(1).run()
    status = widget(screen.radio, "scene_status")
    assert status.value is None and QUOTE in shown(screen)
    status.set_value("not found")
    screen.button(key="scene_mark").click().run()
    assert "reason" in shown(screen) and "NOT MARKED: 3 of 3" in shown(screen)
    widget(screen.text_input, "scene_reason").set_value("Not in the bag")
    screen.button(key="scene_mark").click().run()
    assert not screen.exception and not screen.error
    assert "NOT MARKED: 2 of 3" in shown(screen) and "Not in the bag" in shown(screen)
    status = widget(screen.radio, "scene_status")
    assert status.value is None  # a correction starts empty too
    status.set_value("collected")
    widget(screen.text_input, "scene_why").set_value("Found it later")
    screen.button(key="scene_mark").click().run()
    assert "Found it later" in shown(screen) and "Not in the bag" in shown(screen)
    assert shown(screen).count("SCENE_MARK") == 2


def test_a_staged_photo_is_added_with_a_warning_about_its_metadata(book):
    screen = open_case()
    start(screen)
    assert "no verified checklist items" in shown(screen)
    assert "location" in shown(screen) and "never reads" in shown(screen)
    widget(screen.file_uploader, "scene_photo").set_value(("IMG_1.jpg", JPEG, "image/jpeg"))
    screen.run()
    assert hashlib.sha256(JPEG).hexdigest() in shown(screen)
    screen.button(key="scene_add_photo").click().run()
    assert "staged" in shown(screen) and "SCENE_PHOTO" not in shown(screen)
    widget(screen.checkbox, "scene_staged").check()
    screen.button(key="scene_add_photo").click().run()
    assert not screen.exception and not screen.error
    assert "SCENE_PHOTO STAGED" in shown(screen) and "IMG_1" not in shown(screen)


def test_evidence_is_imported_after_the_scene(book, tmp_path):
    generate_case(tmp_path / "case", seed=1)
    screen = open_case(tmp_path / "case")
    start(screen)
    screen.button(key="import").click().run()
    assert not screen.exception and not screen.error
    assert "No evidence imported" not in shown(screen)
    assert "HARD  subject P1" in shown(screen) and "SCENE_LIST" in shown(screen)


def test_a_new_document_version_hides_its_items_until_the_list_is_updated(book):
    add_item(book, "Take pictures first")
    screen = open_case()
    start(screen)
    approve(book.base, "2")
    screen.run()
    assert "checklist has changed" in shown(screen)
    assert screen.selectbox(key="scene_row").options == []
    assert "No item on this list can be marked now" in shown(screen)
    screen.button(key="scene_update").click().run()
    assert not screen.exception and "checklist has changed" not in shown(screen)
    assert "no longer on the list" in shown(screen)


def test_a_damaged_scene_file_withholds_the_scene(book, tmp_path):
    add_item(book, "Take pictures first")
    screen = open_case()
    start(screen)
    kept, = (tmp_path / "scenes").rglob("*.json")
    kept.write_bytes(b"{}")
    screen.run()
    assert not screen.exception and "Checks failed" in shown(screen)
    assert "Take pictures first" not in shown(screen)
    assert "scene_mark" not in [b.key for b in screen.button]


def test_own_experiments_have_no_scene(book, tmp_path):
    screen = open_case(write_own_case(tmp_path / "own"), imported=True)
    assert "scene_start" not in [b.key for b in screen.button]
