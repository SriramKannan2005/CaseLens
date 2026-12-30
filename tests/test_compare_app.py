"""The comparison register on the Lab screen, run without a browser, against the test database."""

from datetime import datetime

from caselens import compare
from test_exhibits_app import add as add_on_screen
from test_exhibits_app import home, new_case, press, shown  # noqa: F401
from test_forms_app import part


def fill(home, form, hour=10, by="Officer A", **values):  # noqa: F811
    """Fill in one form of the register. A pick redraws the page, so the order matters."""
    form = f"lab_{form}"
    for name, value in values.items():
        name = "_" + name
        kinds = (home.selectbox, home.text_input, home.text_area)
        box = next(b for kind in kinds for b in kind if b.key and b.key.startswith(form)
                   and (b.key.endswith(name) or name.endswith("_") and name in b.key))
        box.set_value(value).run()
    if by:
        part(home.selectbox, form, "decider").set_value(by)
        part(home.datetime_input, form, "at").set_value(datetime(2026, 12, 8, hour, 0))
    part(home.checkbox, form, "simulated").check()
    press(home, f"{form}_save")


def start(home):  # noqa: F811
    add_on_screen(new_case(home))
    home.text_input(key="lab_by").set_value("Officer A")


def compared(home, first="exclusion", second="exclusion"):  # noqa: F811
    fill(home, "person", by=None, code="P-1", role="witness")
    fill(home, "reference", by=None, kind="Fingerprint", exhibit="EX-1", person="P-1", authority="Order 7")
    fill(home, "questioned", kind="Fingerprint", exhibit="EX-1", item="Mark A", text="Loop")
    assert "Order 7" not in shown(home) and compare.HIDDEN in shown(home)
    item = part(home.selectbox, "lab_shown", "questioned").options[0]
    fill(home, "shown", questioned=item, target_="Reference sample 1")
    assert "Order 7" in shown(home) and compare.PLACEHOLDER in shown(home)
    fill(home, "outcome", questioned=item, target_="Reference sample 1", place="examiner", outcome=first)
    assert compare.WAITING in shown(home) and "<strong>Exclusion" not in shown(home)
    home.text_input(key="lab_by").set_value("Driver D")
    fill(home, "outcome", by="Driver D", questioned=item, target_="Reference sample 1",
         place="second examiner", outcome=second)


def test_the_register_from_a_code_to_two_outcomes(home):  # noqa: F811
    start(home)
    compared(home, "identification")
    text = shown(home)
    assert "<strong>Identification" in text and "<strong>Exclusion" in text and compare.DIFFER in text
    part(home.selectbox, "lab_result", "exhibit").set_value("EX-1").run()
    offered = next(m for m in home.multiselect if "_covers_" in m.key)
    assert len(offered.value) == 2 and offered.value == [int(o.split()[-1]) for o in offered.options]


def test_a_refused_outcome_says_why_and_a_hidden_one_is_not_offered_for_correction(home):  # noqa: F811
    start(home)
    fill(home, "person", by=None, code="P-1", role="witness")
    fill(home, "reference", by=None, kind="Fingerprint", exhibit="EX-1", person="P-1", authority="Order 7")
    fill(home, "questioned", kind="Fingerprint", exhibit="EX-1", item="Mark A", text="Loop")
    names = part(home.selectbox, "lab_which", "").options
    assert not any("Order 7" in n for n in names)
    item = part(home.selectbox, "lab_shown", "questioned").options[0]
    fill(home, "shown", questioned=item, target_="Reference sample 1")
    fill(home, "outcome", questioned=item, target_="Reference sample 1", place="examiner",
         outcome="exclusion")
    assert not any("Outcome" in n for n in part(home.selectbox, "lab_which", "").options)
    fill(home, "outcome", questioned=item, target_="Reference sample 1", place="second examiner",
         outcome="exclusion")
    assert "must have different names" in shown(home) and compare.WAITING in shown(home)


def test_a_reference_can_be_taken_back_before_it_is_shown(home):  # noqa: F811
    start(home)
    fill(home, "person", by=None, code="P-1", role="witness")
    fill(home, "reference", by=None, kind="Fingerprint", exhibit="EX-1", person="P-1", authority="Order 7")
    picker = part(home.selectbox, "lab_which", "")
    picker.select_index(next(i for i, o in enumerate(picker.options) if "Reference" in o)).run()
    assert not [s for s in home.selectbox if s.key.startswith("lab_fix")]
    part(home.text_input, "lab_fix", "why").set_value("Wrong code")
    part(home.checkbox, "lab_fix", "simulated").check()
    press(home, next(b.key for b in home.button if b.key and b.key.startswith("lab_fix")))
    assert "Correction recorded" in shown(home) and "samples registered" not in shown(home)
