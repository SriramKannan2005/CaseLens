"""The AI draft on the Lab screen, run without a browser, against the test database."""

from datetime import datetime

from caselens import lab, narrative, ollama
from fakemodel import FakeModel
from test_exhibits_app import home, press, shown  # noqa: F401
from test_forms_app import fill, start
from test_home import drawn
from test_lab_app import part

DRAFT = {"text": "The kit used was {KIT}. The method used was {METHOD}."}


def ready(home):  # noqa: F811
    start(home)
    fill(home, "Zebra-conclusion")
    part(home.text_input, "lab_result", "_f_kit").set_value("Kit <b>nine</b>")
    press(home, "lab_result_save")
    part(home.selectbox, "lab_story", "_result").select_index(0).run()


def box(home, start):  # noqa: F811
    """The field for the edited text. Its key also names the draft."""
    return next(w for w in home.text_area if w.key.startswith(start) and "_text_" in w.key)


def ask(home):  # noqa: F811
    part(home.checkbox, "lab_story", "_ask_made_up").check()
    press(home, "lab_story_ask")


def test_a_draft_is_asked_for_edited_approved_and_corrected(home, monkeypatch):  # noqa: F811
    model = FakeModel(DRAFT)
    monkeypatch.setattr(ollama, "Ollama", lambda: model)
    ready(home)
    press(home, "lab_story_ask")
    assert "confirm that this is made up" in shown(home) and not model.asked
    ask(home)
    assert not home.exception and narrative.MARK in shown(home)
    assert "Zebra" not in str(model.asked) and "nine" not in str(model.asked) and "EX-1" not in str(model.asked)
    first = box(home, "lab_story")
    assert first.value.startswith("The kit used was Kit <b>nine</b>.") and "<b>nine" not in drawn(home)
    approve = part(home.checkbox, "lab_story", "_approved")
    assert approve.value is False
    part(home.selectbox, "lab_story", "decider").set_value("Officer A")
    part(home.datetime_input, "lab_story", "at").set_value(datetime(2026, 12, 8, 12, 0))
    part(home.checkbox, "lab_story", "_simulated").check()
    save = next(b.key for b in home.button if b.key.startswith("lab_story") and b.key.endswith("_save"))
    press(home, save)
    assert "Fill in: Approval" in shown(home)
    part(home.checkbox, "lab_story", "_approved").check()
    press(home, save)
    assert "Edit it before you approve it" in drawn(home)
    box(home, "lab_story").set_value("Edited: the kit was used as recorded.")
    press(home, save)
    text = shown(home)
    assert not home.exception and "Text approved and recorded" in text and narrative.EDITED in text
    assert "How the examination was done" in text and "Edited: the kit was used as recorded." in text

    part(home.selectbox, "lab_which", "").set_value(narrated(home)).run()
    assert box(home, "lab_fix").value == "Edited: the kit was used as recorded."
    assert part(home.checkbox, "lab_fix", "_approved").value is False


def narrated(home):  # noqa: F811
    """The entry number of the narrative, from the options of the correction list."""
    options = part(home.selectbox, "lab_which", "").options
    return int(next(o for o in options if "Narrative" in o).split(":")[0].split()[-1])


def test_the_release_form_says_that_an_unapproved_draft_is_left_out(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "Ollama", lambda: FakeModel(DRAFT))
    ready(home)

    def release_form():
        """What stands in the release form, in words."""
        box = next(e for e in home.expander if e.label == "Release a result")
        return " ".join(c.value for c in [*box.caption, *box.info])
    part(home.selectbox, "lab_release", "result").select_index(0).run()
    assert "will not be included" not in release_form()
    ask(home)
    assert "will not be included" not in release_form()  # no result is chosen yet
    part(home.selectbox, "lab_release", "result").select_index(0).run()
    assert "will not be included" in release_form() and "does not stop the release" in release_form()
    assert "The kit used was" not in release_form()


def test_a_refused_draft_or_no_model_stops_nothing(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "Ollama", lambda: FakeModel({"text": "The kit {KIT} matched."}))
    ready(home)
    ask(home)
    assert "the draft was refused" in shown(home) and narrative.MARK + ". Result" not in shown(home)

    def gone():
        raise ollama.Unavailable("Ollama is not running")

    model = FakeModel()
    model.identify = gone
    monkeypatch.setattr(ollama, "Ollama", lambda: model)
    press(home, "lab_story_ask")
    assert not home.exception and "Ollama is not running" in shown(home)
    assert "Everything else works without the model" in shown(home) and lab.NO_APPROVAL in shown(home)
