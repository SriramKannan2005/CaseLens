"""The File checks screen, driven through the page. Generated videos only."""

import uuid
from datetime import datetime, timezone

from caselens import filechecks, filesview, forensix, importer, videofacts, videoscores
from caselens.custody import CustodyLog
from caselens.exhibits import Exhibits
from ownclip import mov_bytes
from test_caseview import new_case
from test_exhibits import add as add_exhibit
from test_exhibits import REGISTERED, register
from test_exhibits_app import home, press, shown, widget  # noqa: F401
from test_documentchecks import PDF
from test_imagechecks import FOUND, PNG

CLIP = mov_bytes([0, 40, 80, 120, 1400, 1440])


def drawn(screen):
    return shown(screen)


def add(screen, origin, name="clip.mov", data=CLIP):
    widget(screen.file_uploader, "file_").set_value((name, data, "video/quicktime")).run()
    if screen.radio and any("origin" in (r.key or "") for r in screen.radio):
        widget(screen.radio, "file_").set_value(origin).run()
    next(c for c in screen.checkbox if "confirmed" in (c.key or "")).check()
    return press(screen, "file_add")


def assert_no_scores(screen):
    text = drawn(screen) + " ".join(e.label for e in screen.expander)
    assert not any(w in text for w in ("Frame scores", videoscores.LABEL, "Strict setting", "0.71"))
    assert "forensix_run" not in {b.key for b in screen.button}


def test_a_video_is_added_read_bookmarked_and_a_frame_taken_out(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "run", lambda task, files: [FOUND] * len(files))
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert "No files added yet" in drawn(home)
    assert not any("confirmed" in (c.key or "") for c in home.checkbox)  # the kind is asked first
    add(home, "SIMULATED DATA")
    assert "Fill in: Your name" in drawn(home) and home.session_state["form_error"]
    home.text_input(key="file_by").set_value("Asha").run()
    press(home, "file_add")
    assert "File added. Saved as custody log entry 2" in drawn(home)
    assert home.warning[0].value.startswith("SIMULATED DATA") and "clip.mov" in drawn(home)
    assert "frame_show" not in {b.key for b in home.button}
    press(home, "video_facts")
    text = drawn(home)
    assert "time jump of 1.28 s" in text and "Frames that could be decoded: 6" in text
    assert "do not say that anything was changed" in text and filesview.LIMITS in text
    next(n for n in home.number_input if (n.key or "").startswith("frame_")).set_value(4).run()
    press(home, "frame_show")
    press(home, "frame_mark")
    assert "Fill in: Note" in drawn(home)
    next(t for t in home.text_input if (t.key or "").startswith("mark_")).set_value("<b>here</b>")
    press(home, "frame_mark")
    assert "Frame 4, 1.400 s" in drawn(home)
    assert not any("<b>here" in h.proto.body for h in home.get("html"))
    press(home, "frame_extract")
    assert "Extracted frames" in drawn(home) and not home.error
    assert_no_scores(home)
    assert "File checks :small[1 file]" in {b.label for b in home.button}


def test_frame_scores_recorded_earlier_are_not_shown_until_switched_on(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "run", lambda task, files: [FOUND] * len(files))
    monkeypatch.setattr(filechecks, "FRAME_SCORES_ON", True)
    new_case(home, f"test-{uuid.uuid4().hex}")
    home.text_input(key="file_by").set_value("Asha").run()
    add(home, "SIMULATED DATA")
    press(home, "video_facts")
    press(home, "forensix_run")
    text = drawn(home)
    assert "Frame scores recorded" in text and "Strict setting" in text and videoscores.MEANING in text
    monkeypatch.setattr(filechecks, "FRAME_SCORES_ON", False)
    home.run()
    assert "Frames that could be decoded: 6" in drawn(home) and not home.error
    assert_no_scores(home)


def test_an_own_clip_changes_the_label_and_offers_no_simulated_choice(home):  # noqa: F811
    new_case(home, f"test-{uuid.uuid4().hex}")
    home.text_input(key="file_by").set_value("Asha").run()
    add(home, "OWN EXPERIMENT DATA")
    assert home.warning[0].value.startswith("OWN EXPERIMENT DATA")
    assert "SIMULATED" not in drawn(home)
    assert not any("origin" in (r.key or "") for r in home.radio)
    assert any(c.label.startswith(filechecks.CLIP_RULE) for c in home.checkbox)


def test_texts_from_a_file_cannot_add_html():
    facts = videofacts.examine(CLIP)
    facts["container"]["facts"].append(["Writing software", "<script>x</script>"])
    entry = filechecks.Entry(1, filechecks.CHECK, {"result": facts}, "<i>A", datetime.now(timezone.utc))
    assert "<script" not in filesview.facts_html(entry) and "<i>" not in filesview.facts_html(entry)



def with_exhibit(screen, app_db, tmp_path):
    """A new case with one exhibit, seen on the File checks step."""
    case_id = f"test-{uuid.uuid4().hex}"
    new_case(screen, case_id)
    log = CustodyLog(app_db, case_id, importer.ANCHOR_DIR)
    register(Exhibits(log), app_db, log, tmp_path)
    add_exhibit(Exhibits(log), app_db, log, tmp_path)
    screen.text_input(key="file_by").set_value("Asha").run()


def test_an_image_is_scored_with_both_settings_and_never_judged(home, app_db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "run", lambda task, files: [FOUND])
    with_exhibit(home, app_db, tmp_path)
    add(home, "SIMULATED DATA", "a.png", PNG)
    assert "must belong to an exhibit" in drawn(home)
    box = next(s for s in home.selectbox if s.label == "It belongs to exhibit")
    box.set_value(REGISTERED + 1).run()
    press(home, "file_add")
    assert "File added" in drawn(home) and "video_facts" not in {b.key for b in home.button}
    press(home, "forensix_run")
    text = drawn(home)
    assert "Scores recorded" in text and "2 of 400" in text and "326 of 400" in text and not home.error
    assert "passed" not in text.lower().split("score of the image model")[1]


def test_without_forensix_the_step_says_so_and_offers_no_check(home, app_db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "FOLDER", tmp_path / "none")
    with_exhibit(home, app_db, tmp_path)
    box = next(s for s in home.selectbox if s.label == "It belongs to exhibit")
    box.set_value(REGISTERED + 1).run()
    add(home, "SIMULATED DATA", "a.png", PNG)
    assert "ForensiX is not set up" in drawn(home) and "forensix_run" not in {b.key for b in home.button}


def test_a_document_shows_indicators_only(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "run", lambda task, files: [
        {"format": "pdf", "indicators": {"page_tree_audit": ["PAGE_COUNT_MISMATCH"]}, "modules": {}}])
    new_case(home, f"test-{uuid.uuid4().hex}")
    home.text_input(key="file_by").set_value("Asha").run()
    add(home, "SIMULATED DATA", "a.pdf", PDF)
    press(home, "forensix_run")
    text = drawn(home)
    assert "Indicators recorded" in text and "The number of pages the PDF states" in text
    assert "does not show that anyone changed" in text and not home.error
