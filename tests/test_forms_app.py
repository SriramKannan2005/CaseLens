"""The DNA form on the Lab screen, run without a browser, against the test database."""

from datetime import date, datetime

from caselens import forms, lab
from test_exhibits_app import add as add_on_screen
from test_exhibits_app import home, new_case, press, shown  # noqa: F401
from test_home import drawn
from test_lab_app import part


def start(home):  # noqa: F811
    add_on_screen(new_case(home))
    home.text_input(key="lab_by").set_value("Asha")


def fill(home, text="Example conclusion"):  # noqa: F811
    part(home.selectbox, "lab_result", "exhibit").set_value("EX-1")
    part(home.selectbox, "lab_result", "decider").set_value("Officer A")
    part(home.datetime_input, "lab_result", "at").set_value(datetime(2026, 12, 8, 11, 0))
    part(home.text_area, "lab_result", "_text").set_value(text)
    part(home.checkbox, "lab_result", "simulated").check()
    part(home.selectbox, "lab_result", "_form").set_value("DNA").run()


def test_the_dna_form_is_filled_in_flagged_and_explained(home):  # noqa: F811
    start(home)
    assert "Fingerprint, Digital" in shown(home) and forms.NOT_SUPPORTED in shown(home)
    fill(home)
    part(home.text_input, "lab_result", "_f_kit").set_value("Example <b>kit</b>")
    part(home.date_input, "lab_result", "_f_calibration_due").set_value(date(2026, 12, 1))
    part(home.radio, "lab_result", "_f_blank").set_value("failed")
    part(home.radio, "lab_result", "_f_negative").set_value("not applicable").run()
    press(home, "lab_result_save")
    assert "Fill in: Negative control, reason" in shown(home)
    part(home.text_input, "lab_result", "_f_negative_reason").set_value("Made-up reason")
    press(home, "lab_result_save")
    text = shown(home)
    for words in ("Result recorded", "Extraction blank (reagent blank): failed. Needs explanation",
                  "2026-12-01, which is before the examination", "Reason: Made-up reason",
                  "Positive control: not recorded"):
        assert words in text, words
    assert "<b>kit" not in drawn(home)

    part(home.selectbox, "lab_explain", "_flag").select_index(0)
    part(home.text_input, "lab_explain", "_text").set_value("Made-up cause")
    part(home.selectbox, "lab_explain", "decider").set_value("Officer A")
    part(home.datetime_input, "lab_explain", "at").set_value(datetime(2026, 12, 8, 12, 0))
    part(home.checkbox, "lab_explain", "simulated").check()
    press(home, "lab_explain_save")
    assert "failed. Explanation recorded" in shown(home) and "Made-up cause" in shown(home)


def test_a_correction_starts_from_the_form_as_it_was(home):  # noqa: F811
    start(home)
    fill(home)
    part(home.text_input, "lab_result", "_f_kit").set_value("Kit one")
    part(home.date_input, "lab_result", "_f_calibrated").set_value(date(2026, 1, 2))
    part(home.radio, "lab_result", "_f_blank").set_value("failed")
    press(home, "lab_result_save")
    part(home.selectbox, "lab_which", "").select_index(0).run()
    assert part(home.selectbox, "lab_fix", "_form").options == ["DNA"]
    assert part(home.text_input, "lab_fix", "_f_kit").value == "Kit one"
    assert part(home.date_input, "lab_fix", "_f_calibrated").value == date(2026, 1, 2)
    part(home.radio, "lab_fix", "_f_blank").set_value("passed")
    part(home.text_input, "lab_fix", "why").set_value("Run again")
    part(home.checkbox, "lab_fix", "simulated").check()
    press(home, next(b.key for b in home.button if b.key and b.key.startswith("lab_fix")))
    text = shown(home)
    assert "Correction recorded" in text and "was replaced and never released" in text
    assert lab.NOT_VERIFIED in text
