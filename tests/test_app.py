"""The screen, run without a browser, against the test database."""

import dataclasses
import json
import uuid
from pathlib import Path

import pytest
import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.errors import StreamlitAPIException
from streamlit.testing.v1 import AppTest

from caselens import answers, config, importer, knowledge, ollama, printing
from caselens.custody import CustodyLog
from caselens.generate import generate_case
from fakemodel import DIGEST, FakeModel, quoting
from ownclip import write_own_case
from pdfmaker import pdf_bytes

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
    screen.text_input(key="new_id").set_value(f"test-{uuid.uuid4().hex}")
    screen.button(key="new_scene").click().run()
    screen.text_input(key="case_dir").set_value(str(folder))
    screen.button(key="import").click().run()
    assert not screen.exception
    return screen


def texts(screen):
    return "\n".join(t.value for t in screen.text)


def drawn(screen):
    return "\n".join(h.proto.body for h in screen.get("html"))


def tables(screen):
    return "\n".join(t.value.to_csv(index=False) for t in screen.dataframe)


def test_the_data_label_is_first_and_names_the_kind_only_once_it_is_known(screen, folder):
    assert not screen.exception
    assert screen.warning[0].value.startswith("NO CASE OPEN")
    open_case(screen, folder)
    assert screen.warning[0].value.startswith("SIMULATED DATA")


def everything(screen):
    return " ".join([texts(screen), tables(screen)] + [
        e.value for kind in (screen.warning, screen.error, screen.markdown, screen.subheader,
                             screen.caption, screen.info) for e in kind])


def test_an_own_experiment_is_labelled_so_and_judged_with_two_frames_per_mark(
        screen, tmp_path):
    open_case(screen, write_own_case(tmp_path / "own"))
    assert not screen.error
    assert screen.warning[0].value.startswith("OWN EXPERIMENT DATA")
    screen.slider(key="start_frame").set_value(2)
    screen.slider(key="end_frame").set_value(12)
    screen.run()
    screen.button(key="check_speed").click().run()
    assert not screen.exception
    # 1.95 m in 0.520 s, 2.05 m in 0.250 s
    assert verdicts(screen) == ["SUPPORTED"] and "13.5 to 29.5 km/h" in texts(screen)
    assert "OWN SPEED SUPPORTED f2-12 13.5-29.52kmh" in tables(screen)
    assert "+/- 2 frames" in drawn(screen) and "27 to 90 ms" in drawn(screen)
    assert "SIMULATED" not in (everything(screen) + drawn(screen)).upper()


def test_simulated_cases_keep_one_frame_per_mark(screen, folder):
    open_case(screen, folder)
    assert "+/- 1 frame" in drawn(screen) and "OWN" not in tables(screen)


def test_unmarked_data_is_refused_and_not_labelled(screen, tmp_path):
    folder = write_own_case(tmp_path / "own", data_origin="found online")
    open_case(screen, folder)
    assert any("Nothing was imported" in e.value for e in screen.error)
    assert "SIMULATED DATA" not in everything(screen)
    assert "OWN EXPERIMENT DATA" not in everything(screen)


def test_it_shows_files_timeline_conflicts_speed_and_custody(screen, folder):
    open_case(screen, folder)
    assert not screen.error
    assert [t.label for t in screen.tabs] == [
        "Overview", "Scene", "Exhibits", "Lab", "File checks", "Evidence", "Timeline", "Conflicts",
        "Speed check", "Report", "Custody log"]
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


def verdicts(screen):
    """The results in the Speed check tab; other tabs have headings of their own."""
    speed, = (t for t in screen.tabs if t.label == "Speed check")
    return [s.value for s in speed.subheader]


def pick(screen, folder):
    truth = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))["speed"]
    screen.slider(key="start_frame").set_value(truth["start_frame"])
    screen.slider(key="end_frame").set_value(truth["end_frame"])
    screen.run()
    return truth


def speed_entries(screen):
    return tables(screen).count("SPEED ")


def test_a_speed_result_is_shown_and_recorded_only_when_asked_for(screen, folder):
    open_case(screen, folder)
    truth = pick(screen, folder)
    assert not verdicts(screen) and speed_entries(screen) == 0
    screen.button(key="check_speed").click().run()
    assert not screen.exception
    assert verdicts(screen) == [truth["expected"]]
    assert "average speed between the two marks" in texts(screen)
    assert speed_entries(screen) == 1
    assert f"SPEED {truth['expected']} f{truth['start_frame']}-{truth['end_frame']} " in tables(screen)
    screen.run()  # showing it again is not a new result
    assert verdicts(screen) == [truth["expected"]] and speed_entries(screen) == 1


def test_moving_a_frame_hides_the_recorded_result(screen, folder):
    open_case(screen, folder)
    truth = pick(screen, folder)
    screen.button(key="check_speed").click().run()
    screen.slider(key="end_frame").set_value(truth["end_frame"] + 1)
    screen.run()
    assert not verdicts(screen) and speed_entries(screen) == 1


def test_no_verdict_is_shown_when_it_cannot_be_recorded(screen, folder, monkeypatch):
    open_case(screen, folder)
    pick(screen, folder)

    def refuse(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(CustodyLog, "append", refuse)
    screen.button(key="check_speed").click().run()
    assert not screen.exception and not verdicts(screen)
    assert any("could not be recorded" in e.value for e in screen.error)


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
    everything = everything.replace(str(folder).lower(), "")  # named after this test
    for word in ("guilt", "innocen", "liar"):
        assert word not in everything, word


def test_times_are_shown_in_the_case_time_zone(screen, folder):
    open_case(screen, folder)
    assert "Asia/Kolkata (UTC+05:30)" in texts(screen)  # conflicts
    shown = tables(screen)
    assert "from (Asia/Kolkata)" in shown and "time (Asia/Kolkata)" in shown
    assert "(UTC)" not in shown


def test_times_are_shown_in_utc_when_the_case_declares_no_zone(screen, folder):
    path = folder / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    del case["timezone"]
    path.write_text(json.dumps(case), encoding="utf-8")
    open_case(screen, folder)
    assert "from (UTC)" in tables(screen) and "Kolkata" not in texts(screen)


def test_times_are_shown_in_utc_when_the_checks_fail(screen, folder):
    open_case(screen, folder)
    path = folder / "cctv_log.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    screen.run()
    assert "from (UTC)" in tables(screen) and "Kolkata" not in tables(screen)


HEADING = "Could help settle this. It may not, and it could point either way."


def test_suggestions_are_shown_under_gaps_and_soft_pairs_only(screen, folder):
    open_case(screen, folder)
    screen.checkbox(key="show_all").check().run()
    blocks = [t.value for t in screen.text if "  rule: " in t.value]
    for block in blocks:
        assert (HEADING in block) == block.startswith(("GAP", "SOFT")), block
    assert any(HEADING in b for b in blocks)
    notes = [c.value for c in screen.caption if "new case id" in c.value]
    assert len(notes) == 1 and "does not link" in notes[0] and "5 s" in notes[0]


def test_an_undetermined_speed_shows_suggestions_only_once_recorded(screen, folder):
    open_case(screen, folder)
    before = texts(screen)
    assert "Check the two picked frames" not in before
    screen.button(key="check_speed").click().run()  # both sliders at 0
    assert verdicts(screen) == ["UNDETERMINED"]
    assert "Check the two picked frames" in texts(screen)


def test_a_firm_speed_result_shows_no_suggestion(screen, tmp_path):
    open_case(screen, write_own_case(tmp_path / "own"))
    screen.slider(key="start_frame").set_value(2)
    screen.slider(key="end_frame").set_value(12)
    screen.run()
    screen.button(key="check_speed").click().run()
    assert verdicts(screen) == ["SUPPORTED"] and HEADING not in texts(screen)


@pytest.mark.parametrize("damage", ["file", "log"])
def test_no_suggestions_when_a_check_fails(screen, folder, tmp_path, damage):
    open_case(screen, folder)
    screen.button(key="check_speed").click().run()
    assert HEADING in texts(screen)
    if damage == "file":
        path = folder / "travel_times.csv"
        path.write_bytes(path.read_bytes() + b"\n")
    else:
        for anchor in (tmp_path / "anchors").iterdir():
            anchor.unlink()
    screen.run()
    assert any("No findings" in e.value for e in screen.error)
    assert HEADING not in everything(screen) and "new case id" not in everything(screen)


def downloads(screen):
    return screen.get("download_button")


@pytest.fixture
def viewed(monkeypatch):
    """The bytes given to the PDF viewer and to the download button, in the order shown."""
    seen = []
    monkeypatch.setattr(st, "pdf", lambda data, **kwargs: seen.append(("viewer", data)))
    real = DeltaGenerator.download_button

    def button(self, label, data, *args, **kwargs):
        seen.append(("download", data))
        return real(self, label, data, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", button)
    return seen


def test_a_report_is_previewed_and_the_download_is_the_same_bytes(screen, folder, viewed):
    open_case(screen, folder)
    assert not downloads(screen) and not viewed
    screen.button(key="build_report").click().run()
    assert not screen.exception and len(downloads(screen)) == 1
    made = screen.session_state["report"][1]
    assert [kind for kind, _ in viewed] == ["viewer", "download"]
    assert viewed[0][1] == viewed[1][1] == made.data and made.data.startswith(b"%PDF-")
    assert "HTML" not in downloads(screen)[0].proto.label
    assert made.passed and made.sha256 in tables(screen) and "REPORT" in tables(screen)
    assert any(made.sha256 in c.value and "exactly as downloaded" in c.value
               for c in screen.caption)
    screen.run()
    assert len(downloads(screen)) == 1


def test_there_is_no_download_when_the_preview_cannot_be_shown(screen, folder, monkeypatch):
    def broken(*args, **kwargs):
        raise StreamlitAPIException("the viewer is not installed")

    monkeypatch.setattr(st, "pdf", broken)
    open_case(screen, folder)
    screen.button(key="build_report").click().run()
    assert not screen.exception and not downloads(screen)
    assert any("cannot be shown" in e.value for e in screen.error)


def test_a_missing_browser_is_said_clearly(screen, folder, monkeypatch):
    monkeypatch.setattr(printing, "browsers", lambda: [])
    open_case(screen, folder)
    screen.button(key="build_report").click().run()
    assert not screen.exception and not downloads(screen)
    assert "Microsoft Edge or Google Chrome" in texts(screen)
    assert "REPORT" not in tables(screen)


def test_an_earlier_report_is_not_offered_after_a_check_fails(screen, folder):
    open_case(screen, folder)
    screen.button(key="build_report").click().run()
    path = folder / "travel_times.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    screen.run()
    assert not screen.exception and not downloads(screen)
    screen.button(key="build_report").click().run()
    assert len(downloads(screen)) == 1 and not screen.session_state["report"][1].passed


@pytest.fixture
def library(screen, tmp_path, monkeypatch):
    """The knowledge base view, with a log and a folder of its own."""
    folder = tmp_path / "sources"
    folder.mkdir()
    (folder / "guide.pdf").write_bytes(pdf_bytes(["Photograph the *scene* first.", ""]))
    monkeypatch.setattr(knowledge, "SOURCES", folder)
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    return screen.button(key="open_library").click().run()


def approve_guide(screen):
    for key, value in (("document", "guide"), ("title", "Scene guide"), ("source", "Made up"),
                       ("version", "1"), ("date", "2026"), ("licence", "Test only")):
        screen.text_input(key=f"kb_{key}").set_value(value)
    screen.button(key="kb_approve").click().run()


def test_a_source_is_checked_approved_and_then_searched(library):
    screen = library
    assert not screen.exception and screen.warning[0].value.startswith("KNOWLEDGE BASE")
    assert "SIMULATED" not in everything(screen)
    assert "Pages without text, which cannot be searched: 2" in texts(screen)
    approve_guide(screen)
    assert not screen.exception and not screen.error
    assert "current" in tables(screen) and "KB_APPROVE" in tables(screen)
    screen.text_input(key="kb_question").set_value("scene photographs").run()
    shown = drawn(screen)
    assert "Scene guide, version 1, page 1" in shown and "Photograph the *scene* first." in shown
    screen.text_input(key="kb_question").set_value("helicopter").run()
    assert "Not found in the sources." in texts(screen)


def test_missing_details_are_shown_and_nothing_is_approved(library):
    library.button(key="kb_approve").click().run()
    assert any("Not approved" in e.value for e in library.error)
    assert "KB_APPROVE" not in tables(library)


FIRST = "Photograph the whole scene first, before anything in it is moved."


def test_an_answer_is_recorded_and_shows_quotes_before_the_summary(
        library, tmp_path, monkeypatch):
    screen = library
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(ollama, "Ollama", lambda: FakeModel(quoting((1, FIRST), summary="Do it.")))
    (tmp_path / "sources" / "guide.pdf").write_bytes(pdf_bytes([FIRST]))
    screen.run()
    approve_guide(screen)
    screen.text_input(key="kb_question").set_value("photograph the scene").run()
    assert "Do it." not in texts(screen)  # the model is asked only on request
    screen.button(key="kb_ask").click().run()
    assert not screen.exception and "KB_ANSWER" in tables(screen)
    shown = next(t.value for t in screen.text if "Do it." in t.value)
    assert shown.index(FIRST) < shown.index("model's summary, not checked") < shown.index("Do it.")
    assert DIGEST in shown
    screen.text_input(key="kb_question").set_value("photograph").run()
    assert "Do it." not in texts(screen)  # an answer belongs to its own question


def test_a_missing_model_is_reported_and_search_still_works(library, monkeypatch):
    def gone():
        raise ollama.Unavailable("Ollama is not running")

    model = FakeModel()
    model.identify = gone
    monkeypatch.setattr(ollama, "Ollama", lambda: model)
    approve_guide(library)
    library.text_input(key="kb_question").set_value("scene").run()
    library.button(key="kb_ask").click().run()
    assert not library.exception
    assert any("No answer" in e.value for e in library.error)
    assert "Ollama is not running" in texts(library)


def fill_item(screen, case_type):
    for key, value in (("text", "Take pictures first"), ("by", "Asha")):
        screen.text_input(key=f"item_{key}").set_value(value)
    for key, value in (("case_type", case_type), ("device_type", "any")):
        assert screen.selectbox(key=f"item_{key}").value is None  # nothing is preselected
        screen.selectbox(key=f"item_{key}").set_value(value)


def test_a_checklist_item_is_added_then_confirmed_beside_its_quote(
        library, tmp_path, monkeypatch):
    screen = library
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    (tmp_path / "sources" / "guide.pdf").write_bytes(pdf_bytes([FIRST]))
    screen.run()
    assert "no verified checklist items" in texts(screen)
    assert "may be incomplete" in texts(screen)
    approve_guide(screen)
    fill_item(screen, "theft or burglary")
    screen.text_area(key="item_quote").set_value(FIRST)
    screen.button(key="item_add").click().run()
    assert not screen.exception and not screen.error
    assert "no verified checklist items" in texts(screen)  # added is not verified
    beside = [[t.value for t in column.text] for column in screen.columns]
    assert ["Take pictures first"] in beside
    assert any(FIRST in " ".join(c) and "page 1" in " ".join(c) for c in beside)
    screen.button(key="item_confirm").click().run()  # no name given
    assert any("Not confirmed" in e.value for e in screen.error)
    screen.text_input(key="confirm_by").set_value("Ravi")
    screen.button(key="item_confirm").click().run()
    assert not screen.exception
    assert "confirmed by Ravi" in texts(screen) and "KB_ITEM_CONFIRM" in tables(screen)
    assert "no verified checklist items" not in texts(screen)


def test_an_item_cannot_be_confirmed_while_its_quote_is_not_on_the_page(
        library, tmp_path, monkeypatch):
    screen = library
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    (tmp_path / "sources" / "guide.pdf").write_bytes(pdf_bytes([FIRST]))
    screen.run()
    approve_guide(screen)
    fill_item(screen, "any")
    screen.text_area(key="item_quote").set_value(FIRST)
    screen.button(key="item_add").click().run()
    edited = next(a for a in screen.text_area if a.key.startswith("confirm_quote"))
    edited.set_value(FIRST.replace("before", "after")).run()
    assert "is not on page 1" in texts(screen)
    assert "item_confirm" not in [b.key for b in screen.button]
