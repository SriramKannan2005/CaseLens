"""The Lab screen, run without a browser, against the test database."""

from datetime import datetime

from caselens import caseview, lab
from caselens.pdftext import read_pages
from test_exhibits_app import add as add_on_screen
from test_exhibits_app import home, new_case, press, shown, widget  # noqa: F401
from test_home import drawn


def part(kind, start, end):
    return next(w for w in kind if (w.key or "").startswith(start) and w.key.endswith(end))


def test_the_demo_shows_every_step_and_what_is_not_recorded(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    text = shown(home)
    for words in (lab.NOT_VERIFIED, "no question recorded", "Which files were deleted",
                  "Returned to the sender by Analyst L", "S-3007, is not the one recorded",
                  "Accepted by Analyst L", "Role label: Receiving desk"):
        assert words in text, words
    assert "9 flags need explanation" in text  # the lab record changes no flag
    assert "1 sent back" in next(b.label for b in home.button if b.label.startswith(caseview.LAB))


def test_a_draft_letter_is_shown_before_it_can_be_downloaded(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    assert not home.get("download_button")
    home.selectbox(key="letter_of").select_index(0)
    press(home, "build_letter")  # no name was given
    assert "No letter was built" in shown(home) and "letter" not in home.session_state
    home.text_input(key="lab_by").set_value("Asha")
    press(home, "build_letter")
    assert not home.error
    made = home.session_state["letter"][1]
    text = " ".join(" ".join(p["text"] for p in read_pages(made.data)).split())
    assert "Memo number: not recorded" in text and "no question recorded" in text
    assert "EX-1" in text and "EX-3" in text and "EX-2" not in text


def test_the_whole_way_from_a_question_to_a_return(home):  # noqa: F811
    add_on_screen(new_case(home))
    assert "Not used" in next(b.label for b in home.button if b.label.startswith(caseview.LAB))
    press(home, "lab_ask_save")
    assert "Fill in: Question to the lab, This is made up, Your name" in shown(home)
    home.text_input(key="lab_by").set_value("Asha")
    part(home.text_area, "lab_ask", "question").set_value("Is it <b>blood</b>?")
    part(home.checkbox, "lab_ask", "simulated").check()
    press(home, "lab_ask_save")
    assert "Question recorded" in shown(home) and "no question recorded" in shown(home)
    assert "<b>blood" not in drawn(home)

    part(home.multiselect, "lab_send", "exhibits").set_value([4])  # EX-1 is entry 4
    part(home.datetime_input, "lab_send", "at").set_value(datetime(2026, 12, 7, 12, 0))
    part(home.checkbox, "lab_send", "simulated").check()
    press(home, "lab_send_save")
    assert "Submission recorded" in shown(home) and "build_letter" in {b.key for b in home.button}

    part(home.selectbox, "lab_decide", "exhibit").set_value("EX-1")
    part(home.radio, "lab_decide", "choice").set_value(lab.SENT_BACK)
    part(home.selectbox, "lab_decide", "decider").set_value("Officer A")
    part(home.datetime_input, "lab_decide", "at").set_value(datetime(2026, 12, 7, 13, 0))
    part(home.checkbox, "lab_decide", "simulated").check()
    press(home, "lab_decide_save")
    assert "Fill in: Reason" in shown(home)
    part(home.text_input, "lab_decide", "reason").set_value("Seal torn")
    press(home, "lab_decide_save")
    assert "Decision recorded" in shown(home) and "Reason: Seal torn" in shown(home)

    # A custody event can still be recorded after the return.
    home.text_input(key="exhibit_by").set_value("Asha")
    widget(home.selectbox, "event_kind").set_value("opened").run()
    widget(home.datetime_input, "event_at").set_value(datetime(2026, 12, 7, 14, 0))
    widget(home.selectbox, "event_giver").set_value("Officer A")
    widget(home.text_input, "event_reason").set_value("Opened anyway")
    press(home, "exhibit_record")
    assert "Event recorded" in shown(home) and "Opened anyway" in shown(home)


def test_an_entry_is_corrected_on_the_screen_and_both_stay(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    home.text_input(key="lab_by").set_value("Asha")
    part(home.selectbox, "lab_which", "").select_index(0).run()
    part(home.text_area, "lab_fix", "question").set_value("A better question?")
    part(home.text_input, "lab_fix", "why").set_value("Not clear")
    part(home.checkbox, "lab_fix", "simulated").check()
    press(home, next(b.key for b in home.button if b.key and b.key.startswith("lab_fix")))
    text = shown(home)
    assert "Correction recorded" in text and "A better question?" in text
    assert "Which files were deleted" in text and "Corrected by entry" in text


def test_a_failed_check_withholds_the_lab_record(home, tmp_path):  # noqa: F811
    press(home, "load_exhibit_demo")
    next((tmp_path / "lab").rglob("*.json")).write_bytes(b"{}")
    home.run()
    assert "Checks failed" in shown(home) and "Which files were deleted" not in shown(home)
    assert "build_letter" not in {b.key for b in home.button}
