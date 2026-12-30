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


def test_the_demo_has_one_released_example_result(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    text = shown(home)
    for words in ("Example text for the demo, not a real result", lab.AS_TYPED, "Version 1: released",
                  "Released by Reviewer R", "Assigned to", "Role label: Examiner",
                  "Role label: Reviewer", "Custody flags do not block a release"):
        assert words in text, words
    assert "9 flags need explanation" in text


def test_from_a_result_to_a_release_and_a_correction(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    home.text_input(key="lab_by").set_value("Analyst L")

    def fill(form, by, hour, day=15):
        part(home.selectbox, form, "decider").set_value(by)
        part(home.datetime_input, form, "at").set_value(datetime(2026, 12, day, hour, 0))
        part(home.checkbox, form, "simulated").check()

    part(home.selectbox, "lab_result", "exhibit").set_value("EX-4")
    part(home.text_area, "lab_result", "text").set_value("First line\n  <b>second</b> line")
    part(home.selectbox, "lab_result", "_form").set_value("DNA").run()  # EX-4 is marked for DNA
    for control in ("blank", "positive", "negative"):
        part(home.radio, "lab_result", f"_f_{control}").set_value("passed")
    fill("lab_result", "Analyst L", 9)
    press(home, "lab_result_save")
    assert "Result recorded" in shown(home) and "<b>second" not in drawn(home)
    assert "Cannot be released yet: there is no approval of this version" in shown(home)

    # The examiner cannot review, and the reviewer has to type another name.
    part(home.selectbox, "lab_review", "result").select_index(0)
    part(home.radio, "lab_review", "choice").set_value(lab.APPROVED)
    fill("lab_review", "Analyst L", 10)
    press(home, "lab_review_save")
    assert "a second person is needed" in shown(home)
    part(home.selectbox, "lab_review", "decider").set_value("Reviewer R")
    press(home, "lab_review_save")
    assert "a second person is needed" in shown(home)
    home.text_input(key="lab_by").set_value("Reviewer R")
    press(home, "lab_review_save")
    assert "Review recorded" in shown(home) and "Ready to be released" in shown(home)

    part(home.selectbox, "lab_release", "result").select_index(0)
    fill("lab_release", "Reviewer R", 11)
    press(home, "lab_release_save")
    assert "Result released" in shown(home) and shown(home).count("Version 1: released") == 3

    # Only the result itself is offered for a correction, not its approval or release.
    which = part(home.selectbox, "lab_which", "")
    assert not any("Release " in o or "Review " in o for o in which.options)
    assert not any("\\n" in o for o in which.options)  # line breaks are not shown as codes
    which.select_index(next(i for i, o in enumerate(which.options) if "First line" in o)).run()
    assert not [c for c in home.checkbox if (c.key or "").endswith("_mistake")]
    part(home.text_area, "lab_fix", "text").set_value("Corrected text")
    part(home.text_input, "lab_fix", "why").set_value("Wrong line")
    part(home.checkbox, "lab_fix", "simulated").check()
    press(home, next(b.key for b in home.button if b.key and b.key.startswith("lab_fix")))
    text = shown(home)
    assert f"Version 1: {lab.SUPERSEDED}" in text and "Version 2: not released" in text
    assert "First line" in text and "Corrected text" in text


def test_a_release_is_withdrawn_on_the_screen(home):  # noqa: F811
    press(home, "load_exhibit_demo")
    home.text_input(key="lab_by").set_value("Reviewer R")
    part(home.selectbox, "lab_withdraw", "result").select_index(0)
    part(home.selectbox, "lab_withdraw", "decider").set_value("Reviewer R")
    part(home.datetime_input, "lab_withdraw", "at").set_value(datetime(2026, 12, 15, 9, 0))
    part(home.checkbox, "lab_withdraw", "simulated").check()
    press(home, "lab_withdraw_save")
    assert "Fill in: Reason" in shown(home)
    part(home.text_input, "lab_withdraw", "reason").set_value("Example reason")
    press(home, "lab_withdraw_save")
    text = shown(home)
    assert "Release withdrawn" in text and "Version 1: withdrawn" in text
    assert "Reason: Example reason" in text and "it needs a new review" in text
    keys = [b.key for b in home.button]
    assert "lab_review_save" in keys
    left = part(home.selectbox, "lab_withdraw", "result").options  # the other two of the demo
    assert len(left) == 2 and not any("EX-1," in o for o in left)
