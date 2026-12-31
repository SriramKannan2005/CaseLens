"""Procedure help on the Lab screen, run without a browser, against the test database."""

import uuid

import pytest

from caselens import answers, config, importer, knowledge, ollama, procedures
from caselens.custody import CustodyLog
from caselens.db import connect
from fakemodel import DIGEST, FakeModel, quoting
from pdfmaker import pdf_bytes
from test_exhibits_app import home, press, shown  # noqa: F401
from test_forms_app import fill, start
from test_home import drawn
from test_lab_app import part

BLANK = "The reagent blank is carried through every step beside the samples of its batch."
FIELD = "Extraction blank (reagent blank)"
TYPED = "Zebra-typed-conclusion"


@pytest.fixture
def kb(home, tmp_path, monkeypatch):  # noqa: F811
    """One approved made-up document, in a log and a folder of its own."""
    folder = tmp_path / "sources"
    folder.mkdir()
    (folder / "guide.pdf").write_bytes(pdf_bytes([BLANK]))
    monkeypatch.setattr(knowledge, "SOURCES", folder)
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    conn = connect(config.load_settings())
    log = CustodyLog(conn, knowledge.KNOWLEDGE_LOG, importer.ANCHOR_DIR)
    base = knowledge.KnowledgeBase(log, folder)
    base.approve("guide.pdf", base.preview("guide.pdf").sha256, "owner", document="guide", title="Example guide",
                 source="Example", version="1", date="2026", licence="Example")
    yield log
    conn.close()


def ask(home, field=FIELD):  # noqa: F811
    start(home)
    fill(home, TYPED)
    part(home.toggle, "lab_result", "_help").set_value(True).run()
    part(home.selectbox, "lab_result", "_help_field").set_value(field).run()


def test_help_shows_the_page_and_a_checked_quote_and_sends_no_case_text(home, kb, monkeypatch):  # noqa: F811
    model = FakeModel(quoting((1, BLANK), summary="Carry a blank."))
    monkeypatch.setattr(ollama, "Ollama", lambda: model)
    ask(home)
    assert procedures.ABOUT in shown(home) and BLANK in drawn(home) and "Example guide, version 1, page 1" in drawn(home)
    assert "Carry a blank." not in shown(home) + drawn(home)  # the model is asked only on request
    press(home, next(b.key for b in home.button if b.key.endswith("_help_ask")))
    page = shown(home) + drawn(home)
    assert not home.exception and "Carry a blank." in page and "not checked" in page and DIGEST in page
    entries = [e for e in kb.entries() if e.action == "KB_ANSWER"]
    kept = b"".join(p.read_bytes() for p in answers.KEPT_ANSWERS.rglob("*") if p.is_file())
    assert len(entries) == 1 and FIELD.encode() in kept
    for secret in (TYPED, "EX-1", "Officer A", home.session_state["case"][0]):
        assert secret.encode() not in kept and secret not in str(entries) + str(model.__dict__)


def test_a_field_no_document_names_is_not_found_and_ollama_off_stops_nothing(home, kb, monkeypatch):  # noqa: F811
    def gone():
        raise ollama.Unavailable("Ollama is not running")

    model = FakeModel()
    model.identify = gone
    monkeypatch.setattr(ollama, "Ollama", lambda: model)
    ask(home)
    press(home, next(b.key for b in home.button if b.key.endswith("_help_ask")))
    assert not home.exception and "Ollama is not running" in shown(home) and BLANK in drawn(home)
    part(home.selectbox, "lab_result", "_help_field").set_value("Typing test kit").run()
    assert answers.NOT_FOUND in shown(home) and BLANK not in drawn(home)
    press(home, "lab_result_save")
    assert "Result recorded" in shown(home)
