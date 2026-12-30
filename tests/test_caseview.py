"""The case page: what each step says, where "Next step" leads, and what is withheld."""

import re
import uuid
from types import SimpleNamespace

from caselens import caseview, exhibitview
from caselens.caseview import (ATTENTION, CONFLICTS, CUSTODY, DONE, EVIDENCE, EXHIBITS, EXPLAIN,
                               NOT_STARTED, REPORT, SCENE, SPEED, STEPS, TIMELINE, UNUSED,
                               WAITING, WITHHELD, next_step, steps)
from caselens.contradictions import GAP, HARD
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.review import Review
from test_home import drawn, home, new_case, press  # noqa: F401  (home is a fixture)
from test_overview import scene_with


def entry(action):
    return SimpleNamespace(action=action)


def review(**changes):
    values = dict(events=[1, 2], files=[1, 2, 3], findings=[], data_label=SIMULATED, imported=True,
                  custody=[entry("INGEST")], case=SimpleNamespace(speed_check=object()))
    return Review("test", **{**values, **changes})


def states(made):
    return {s.name: s.state for s in steps(made)}


def words(made, name):
    return next(s.words for s in steps(made) if s.name == name)


def test_a_new_case_has_nothing_started_and_nothing_done():
    made = review(events=[], files=[], imported=False, custody=[], case=None)
    found = states(made)
    assert {n for n, s in found.items() if s == NOT_STARTED} == {SCENE, EXHIBITS, EVIDENCE}
    assert {s for n, s in found.items() if n not in (SCENE, EXHIBITS, EVIDENCE)} == {WAITING}
    # A step that waits for another one is never the next step.
    assert next_step(steps(made), EVIDENCE).name == SCENE


def test_clicks_reach_the_header_through_streamlits_own_toolbar():
    assert '[data-testid="stToolbar"] { pointer-events: none; }' in caseview.STYLE


def test_imported_evidence_is_done_and_conflicts_ask_to_be_looked_at():
    made = review(findings=[SimpleNamespace(label=x) for x in (HARD, GAP, "NONE")])
    found = states(made)
    assert found[EVIDENCE] == found[TIMELINE] == found[CUSTODY] == DONE
    assert found[CONFLICTS] == ATTENTION and words(made, CONFLICTS) == "2 to look at"
    assert found[SCENE] == found[EXHIBITS] == found[SPEED] == found[REPORT] == NOT_STARTED
    assert states(review())[CONFLICTS] == DONE


def test_a_scene_is_done_only_when_every_item_is_marked():
    assert states(review(scene=scene_with("collected", None)))[SCENE] == ATTENTION
    assert words(review(scene=scene_with("collected", None)), SCENE) == "1 of 2 not marked"
    assert states(review(scene=scene_with("collected")))[SCENE] == DONE
    assert states(review(scene=scene_with()))[SCENE] == ATTENTION  # an empty list is not "done"


def test_a_report_is_done_only_while_nothing_was_recorded_after_it():
    assert states(review(custody=[entry("INGEST"), entry("REPORT")]))[REPORT] == DONE
    later = review(custody=[entry("REPORT"), entry("SPEED SUPPORTED f1-9 1.0-2.0kmh")])
    assert states(later)[REPORT] == ATTENTION and states(later)[SPEED] == DONE


def test_an_own_experiment_uses_only_some_steps():
    made = review(data_label=OWN_EXPERIMENT, events=[], findings=[])
    found = states(made)
    assert {n for n, s in found.items() if s == UNUSED} == {SCENE, EXHIBITS, TIMELINE, CONFLICTS}
    assert next_step(steps(made), "Overview").name == SPEED


def test_a_failed_check_withholds_every_step():
    made = steps(review(problems=["changed"], findings=[SimpleNamespace(label=HARD)],
                        scene=scene_with(None)))
    assert {s.state for s in made if s.name != CUSTODY} == {WITHHELD}
    assert not re.search(r"\d", " ".join(s.words for s in made))
    assert caseview.status(review(problems=["x"]), made) == ("failed", "Checks failed")


def test_next_step_goes_on_from_here_and_round_once():
    made = steps(review(findings=[SimpleNamespace(label=HARD)]))
    assert next_step(made, "Overview").name == SCENE
    assert next_step(made, EXHIBITS).name == CONFLICTS
    assert next_step(made, CUSTODY).name == SCENE
    assert next_step([s for s in made if s.state == DONE], "Overview") is None


def test_amber_is_only_for_flags_and_there_is_no_red():
    amber = [r for r in caseview.STYLE.split("}") if any(c.lower() in r.lower()
                                                         for c in exhibitview.AMBER)]
    assert amber and all("st-key-step_explain_" in r for r in amber)
    for colour in re.findall(r"#[0-9A-Fa-f]{6}", caseview.STYLE):
        red, green, blue = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
        assert colour in exhibitview.AMBER or not (red > 150 and green < 100 and blue < 100)


def labels(screen):
    return {b.key: b.label for b in screen.button}


def test_the_case_page_names_the_case_its_data_and_its_state(home):  # noqa: F811
    press(home, "load_demo")
    case_id = home.session_state["case"][0]
    assert f"Demo {case_id[-4:]}" in drawn(home) and "SIMULATED DATA" in drawn(home)
    assert "Needs explanation" in drawn(home)
    assert labels(home)["close_case"] == "Back to home"
    found = labels(home)
    assert [found[f"go_{n}"].split(" :small")[0] for n in range(len(STEPS))] == list(STEPS)
    assert "7 flags to explain" in found["go_1"] and "7 files match" in found["go_2"]


def test_next_step_opens_the_step_it_names(home):  # noqa: F811
    press(home, "load_demo")
    assert "Scene" in labels(home)["next_step"]
    press(home, "next_step")
    assert home.session_state["step"] == SCENE and EXHIBITS in labels(home)["next_step"]
    press(home, "go_7")
    assert home.session_state["step"] == CUSTODY
    press(home, "close_case")
    assert home.warning[0].value.startswith("NO CASE OPEN")


def test_a_failed_check_shows_no_count_anywhere_on_the_page(home):  # noqa: F811
    press(home, "load_demo")
    with open(f"{home.session_state['case'][1]}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    assert "Checks failed" in drawn(home) and "Needs explanation" not in drawn(home)
    found = labels(home)
    assert all("Withheld" in found[f"go_{n}"] for n in range(len(STEPS) - 1))


def test_the_knowledge_base_leads_back_to_the_case(home):  # noqa: F811
    press(home, "load_demo")
    press(home, "to_library")
    assert home.warning[0].value.startswith("KNOWLEDGE BASE") and "to_case" in labels(home)
    press(home, "to_case")
    assert home.warning[0].value.startswith("SIMULATED DATA")
    press(home, "to_library")
    press(home, "close_case")
    assert home.warning[0].value.startswith("NO CASE OPEN")


def test_an_empty_case_says_what_to_do(home):  # noqa: F811
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert home.session_state["step"] == SCENE
    assert "This case is empty" in drawn(home) and "Start with the scene" in drawn(home)
    assert home.warning[0].value.startswith("NO EVIDENCE IMPORTED")


def test_a_changed_file_is_named_on_its_card_and_its_name_is_escaped():
    drawing = caseview.files_html([("a.csv", "0" * 64, "matches"),
                                   ("<b>x</b>.csv", "1" * 64, "<b>x</b>.csv has changed")])
    assert drawing.count("Same as when imported") == 1 and "cl-s-failed" in drawing
    assert "&lt;b&gt;x&lt;/b&gt;.csv has changed" in drawing and "<b>x" not in drawing
    assert "0" * 64 not in drawing  # hashes are under Details


def test_evidence_shows_a_card_per_file_and_an_empty_case_offers_the_import(home):  # noqa: F811
    press(home, "load_demo")
    assert drawn(home).count("Same as when imported") == 7
    assert "import" not in labels(home) and "Imported" in home.success[0].value
    press(home, "close_case")
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert "No evidence imported." in drawn(home) and "import" in labels(home)
