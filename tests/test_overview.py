"""The overview at the top of a case. Failed checks withhold every number."""

import uuid
from types import SimpleNamespace

import pytest

from caselens import cases, scene
from caselens.contradictions import GAP, HARD, SOFT
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.review import Review
from test_home import home, press  # noqa: F401  (home is a fixture)

COUNTS = ["Events", "Sources", "HARD", "SOFT", "GAP", "Unmarked scene items"]
CHECKS = "Custody and file checks"


def review(**changes):
    values = dict(events=[SimpleNamespace(source_file=f) for f in ("a.csv", "a.csv", "b.csv")],
                  findings=[SimpleNamespace(label=label) for label in (HARD, GAP, GAP, "NONE")],
                  data_label=SIMULATED, imported=True)
    return Review("test", **{**values, **changes})


def values(made):
    return {f.label: f.value for f in cases.overview(made)}


def scene_with(*statuses):
    rows = [scene.Row({"id": str(n)}, "") for n in range(len(statuses))]
    for row, status in zip(rows, statuses):
        if status:
            row.marks.append(scene.Mark(1, status, "", "", "a", None))
    return scene.State(rows=rows)


def test_it_counts_what_the_review_holds():
    found = values(review(scene=scene_with(None, "collected", None)))
    assert found == {"Events": "3", "Sources": "2", "HARD": "1", "SOFT": "0", "GAP": "2",
                     "Unmarked scene items": "2 of 3", CHECKS: "Passed"}


def test_a_failed_check_withholds_every_number():
    found = values(review(problems=["a.csv changed"], scene=scene_with(None)))
    assert found.pop(CHECKS) == "FAILED"
    assert list(found) == COUNTS and set(found.values()) == {"Withheld"}


@pytest.mark.parametrize("record, value", [(None, "No scene"), (scene_with(), "No items")])
def test_nothing_to_mark_is_never_shown_as_nothing_left(record, value):
    fact = next(f for f in cases.overview(review(scene=record)) if "Unmarked" in f.label)
    assert fact.value == value and "0" not in fact.value
    if record:
        assert "does not mean that there is nothing to do" in fact.note


def test_before_an_import_the_counts_are_not_zero():
    found = values(review(events=[], findings=[], imported=False, scene=scene_with(None)))
    assert {found[k] for k in COUNTS[:5]} == {"Not yet"} and found[CHECKS] == "Passed"


def test_an_own_experiment_has_no_events_or_pairs_and_is_never_called_simulated():
    facts = cases.overview(review(events=[], findings=[], data_label=OWN_EXPERIMENT))
    assert {f.value for f in facts[:6]} == {"None"}
    assert "simulated" not in " ".join(f.label + f.value + f.note for f in facts).lower()


def metrics(screen):
    return {m.label: m.value for m in screen.metric}


def test_the_screen_shows_it_and_withholds_it_when_a_file_changes(home):  # noqa: F811
    press(home, "load_demo")
    found = metrics(home)
    assert found["Events"] == "34" and found[CHECKS] == "Passed" and int(found["HARD"]) > 0
    folder = home.session_state["case"][1]
    with open(f"{folder}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    found = metrics(home)
    assert found.pop(CHECKS) == "FAILED" and set(found.values()) == {"Withheld"}


def test_a_new_empty_case_shows_no_overview(home):  # noqa: F811
    home.text_input(key="new_id").set_value(f"test-{uuid.uuid4().hex}")
    assert not metrics(press(home, "new_scene"))
