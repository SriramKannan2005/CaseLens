"""The File checks screen, driven through the page. Generated videos only."""

import uuid
from datetime import datetime, timezone

from caselens import filechecks, filesview, videofacts
from ownclip import mov_bytes
from test_caseview import new_case
from test_exhibits_app import home, press, shown, widget  # noqa: F401

CLIP = mov_bytes([0, 40, 80, 120, 1400, 1440])


def drawn(screen):
    return shown(screen)


def add(screen, origin, name="clip.mov", data=CLIP):
    widget(screen.file_uploader, "file_").set_value((name, data, "video/quicktime")).run()
    if screen.radio and any("origin" in (r.key or "") for r in screen.radio):
        widget(screen.radio, "file_").set_value(origin).run()
    next(c for c in screen.checkbox if "confirmed" in (c.key or "")).check()
    return press(screen, "file_add")


def test_a_video_is_added_read_bookmarked_and_a_frame_taken_out(home):  # noqa: F811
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
    assert "File checks :small[1 file]" in {b.label for b in home.button}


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
