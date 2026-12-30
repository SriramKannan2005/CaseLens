"""The DNA form on the Lab screen, run without a browser, against the test database."""

from datetime import date, datetime

from caselens import exhibits, forms, importer, lab
from caselens.custody import CustodyLog
from test_exhibits_app import add as add_on_screen
from test_exhibits_app import home, new_case, press, shown  # noqa: F401
from test_home import drawn
from test_lab_app import part


def start(home):  # noqa: F811
    add_on_screen(new_case(home))
    home.text_input(key="lab_by").set_value("Asha")


def fill(home, text="Example conclusion", form="DNA"):  # noqa: F811
    part(home.selectbox, "lab_result", "exhibit").set_value("EX-1")
    part(home.selectbox, "lab_result", "decider").set_value("Officer A")
    part(home.datetime_input, "lab_result", "at").set_value(datetime(2026, 12, 8, 11, 0))
    part(home.text_area, "lab_result", "_text").set_value(text)
    part(home.checkbox, "lab_result", "simulated").check()
    part(home.selectbox, "lab_result", "_form").set_value(form).run()


def test_the_dna_form_is_filled_in_flagged_and_explained(home):  # noqa: F811
    start(home)
    assert "Post-mortem, Toxicology, Ballistics: " in shown(home) and forms.NOT_SUPPORTED in shown(home)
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


def test_a_digital_form_with_a_mismatch_asks_the_reviewer_for_a_reason(home):  # noqa: F811
    start(home)
    fill(home, form="Digital")
    text = shown(home)
    assert forms.HASH_RULE in text and "IMEI (phones only)" in text
    part(home.text_area, "lab_result", "_f_source_hash").set_value("ab12")
    part(home.text_area, "lab_result", "_f_image_hash").set_value("cd34")
    part(home.radio, "lab_result", "_f_hashes").set_value("mismatch")
    press(home, "lab_result_save")
    assert "Source and image hash: mismatch. Needs explanation" in shown(home)

    home.text_input(key="lab_by").set_value("Ravi")
    part(home.selectbox, "lab_review", "result").select_index(0)
    part(home.selectbox, "lab_review", "decider").set_value("Driver D")
    part(home.datetime_input, "lab_review", "at").set_value(datetime(2026, 12, 8, 12, 0))
    part(home.radio, "lab_review", "choice").set_value(lab.APPROVED)
    part(home.checkbox, "lab_review", "simulated").check()
    press(home, "lab_review_save")
    assert "Fill in: Reason" in shown(home)
    part(home.text_input, "lab_review", "reason").set_value("Made-up reason")
    press(home, "lab_review_save")
    assert "Review recorded" in shown(home) and "Made-up reason" in shown(home)


def test_a_fingerprint_form_shows_the_draft_and_no_control_rule(home):  # noqa: F811
    start(home)
    fill(home, form="Fingerprint")
    assert part(home.text_input, "lab_result", "_f_surface").label.startswith(
        "Surface (based on a draft standard)")
    part(home.text_input, "lab_result", "_f_surface").set_value("Glass")
    press(home, "lab_result_save")
    assert "Result recorded" in shown(home) and "Fingerprint examination form" in shown(home)


def test_the_statement_is_offered_unticked_only_for_another_form_on_a_dna_exhibit(home, app_db):  # noqa: F811
    def boxes(start):
        return [w for w in home.checkbox if (w.key or "").startswith(start) and "_not_dna_" in w.key]

    start(home)
    fill(home, form="Fingerprint")
    assert not boxes("lab_result")  # the exhibit is not marked
    book = exhibits.Exhibits(CustodyLog(app_db, home.session_state["case"][0], importer.ANCHOR_DIR))
    held = book.read().exhibits[0]
    book.mark_dna(held.id, True, "Made up", "Asha", held.seen)
    home.run()
    fill(home)
    assert not boxes("lab_result")  # the DNA form
    fill(home, form="Fingerprint")
    assert [b.value for b in boxes("lab_result")] == [False]
    boxes("lab_result")[0].check().run()
    fill(home, form="Digital")
    assert [b.value for b in boxes("lab_result")] == [False]  # not carried to another form
    boxes("lab_result")[0].check()
    press(home, "lab_result_save")
    assert 'Statement by Officer A: "This is not a DNA result"' in shown(home)
    part(home.selectbox, "lab_review", "result").select_index(0).run()
    assert sum("This is not a DNA result" in c.value for c in home.caption) == 1

    part(home.selectbox, "lab_which", "").select_index(0).run()
    assert [b.value for b in boxes("lab_fix")] == [False]  # a correction starts without it
