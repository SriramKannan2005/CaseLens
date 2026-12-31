"""The case page: what each step says, where "Next step" leads, and what is withheld."""

import re
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from streamlit.testing.v1.element_tree import Tab

from caselens import caseview, exhibitview, scene
from caselens import review as reviews
from caselens.caseview import (ADDED, ATTENTION, CONFLICTS, CUSTODY, DONE, EVIDENCE, EXHIBITS, LAB,
                               NOT_STARTED, REPORT, SCENE, SPEED, STEPS, TIMELINE, UNUSED,
                               WAITING, WITHHELD, next_step, steps)
from caselens.clock import Event
from caselens.contradictions import GAP, HARD, Finding
from caselens.custody import CustodyLog
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.review import Review
from caselens.suggest import HEADING, Suggestion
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
    assert {s for n, s in found.items() if n not in (SCENE, EXHIBITS, EVIDENCE, LAB, ADDED)} == {WAITING}
    assert found[LAB] == found[ADDED] == UNUSED  # many cases have no lab work, so it is not open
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
    assert {n for n, s in found.items() if s == UNUSED} == {SCENE, EXHIBITS, LAB, ADDED, TIMELINE,
                                                                CONFLICTS}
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
    assert "Files and log passed, 9 flags need explanation" in drawn(home)
    assert labels(home)["close_case"] == "Back to home"
    found = labels(home)
    assert [found[f"go_{n}"].split(" :small")[0] for n in range(len(STEPS))] == list(STEPS)
    assert "9 flags to explain" in found[f"go_{STEPS.index(EXHIBITS)}"] and "12 files match" in found[f"go_{STEPS.index(EVIDENCE)}"]


def test_next_step_opens_the_step_it_names(home):  # noqa: F811
    press(home, "load_demo")
    assert "Scene" in labels(home)["next_step"]
    press(home, "next_step")
    assert home.session_state["step"] == SCENE and EXHIBITS in labels(home)["next_step"]
    press(home, f"go_{STEPS.index(CUSTODY)}")
    assert home.session_state["step"] == CUSTODY
    press(home, "close_case")
    assert home.warning[0].value.startswith("NO CASE OPEN")


def test_a_failed_check_shows_no_count_anywhere_on_the_page(home):  # noqa: F811
    press(home, "load_demo")
    with open(f"{home.session_state['case'][1]}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    assert "Checks failed" in drawn(home) and "explanation" not in drawn(home)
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
    assert drawn(home).count("Same as when imported") == 12
    assert "import" not in labels(home) and "Imported" in home.success[0].value
    press(home, "close_case")
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert "No evidence imported." in drawn(home) and "import" in labels(home)


def record(source="a.csv", line=2, subject="P1", start=0, end=600, kind="within"):
    at = datetime(2027, 1, 4, 3, 0, tzinfo=timezone.utc)
    return Event(source, line, "m", "seen", subject, "Gate",
                 None if start is None else at + timedelta(seconds=start),
                 None if start is None else at + timedelta(seconds=end), kind)


def test_the_chart_has_a_row_per_source_and_tells_a_moment_from_a_period():
    drawing = caseview.timeline_html([record(), record("b.txt", 3, "P2", 1200, 3600, "throughout")],
                                     "Asia/Kolkata")
    assert drawing.count('class="cl-lane"') == 2 and drawing.count("<li ") == 2
    bars = drawing[:drawing.index("<p>")]
    assert bars.count('class="cl-within"') == bars.count('class="cl-throughout"') == 1
    assert "08:30:00 to 08:40:00 Asia/Kolkata" in drawing and "09:00" in drawing


def test_the_chart_keeps_every_record_in_view_and_apart_when_times_are_close():
    drawing = caseview.timeline_html([record(line=n, start=n, end=n + 10) for n in range(6)], "UTC")
    places = re.findall(r'left:([\d.]+)%;top:([\d.]+)rem', drawing)
    assert len(places) == len(set(places)) == 6 and len({top for _, top in places}) > 1
    assert all(0 <= float(left) <= 100 for left, _ in places)


def test_a_record_without_a_time_is_listed_and_never_placed():
    unknown = record(subject="P6", start=None)
    assert "P6" not in caseview.timeline_html([record(), unknown], "UTC")
    assert "Time not known" in caseview.untimed_html([record(), unknown])
    assert "No record has a known time" in caseview.timeline_html([unknown], "UTC")


def test_a_name_on_the_chart_cannot_add_html():
    drawing = caseview.timeline_html([record(subject='"><b onclick=x>')], "UTC")
    assert "<b onclick" not in drawing and '"><b' not in drawing.replace('"><b>&', "")


def test_the_chart_is_withheld_when_a_check_fails(home):  # noqa: F811
    press(home, "load_demo")
    assert "cl-chart" in drawn(home) and "Time not known" in drawn(home)
    with open(f"{home.session_state['case'][1]}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    assert "cl-chart" not in drawn(home) and "Withheld until the checks pass" in drawn(home)


def test_a_conflict_shows_both_records_alike_with_their_rows_and_the_reason():
    a, b = record(line=6), record("<i>b.csv", 10, start=700, end=710)
    found = Finding(HARD, a, b, 600, 86, 0, "Best gap 86 s is less than the travel time 600 s.")
    drawing = caseview.conflict_html(found, [], "UTC")
    assert "a.csv line 6" in drawing and "&lt;i&gt;b.csv line 10" in drawing
    assert "Best gap 86 s" in drawing and "Cannot both be correct" in drawing
    first, second = re.findall(r'<div class="cl-record">', drawing)
    assert first == second and HEADING not in drawing
    advice = caseview.conflict_html(found, [Suggestion("Measure <b>it</b>.", "It is missing.")], "UTC")
    assert HEADING in advice and "Measure &lt;b&gt;it" in advice


def test_conflict_words_name_nobody_as_wrong():
    for words in caseview.MEANING.values():
        for bad in ("guilt", "innocen", "lie", "liar", "false", "fault", "suspicious", "tamper"):
            assert bad not in words.lower()


def test_conflicts_are_cards_and_the_exact_wording_is_under_details(home):  # noqa: F811
    press(home, "load_demo")
    assert drawn(home).count('class="cl-conflict"') == 16
    assert "HARD  subject P1" not in drawn(home)
    home.checkbox(key="show_all").check().run()
    assert drawn(home).count('class="cl-conflict"') > 16 and "Consistent" in drawn(home)


def test_speed_facts_are_escaped():
    assert "&lt;b&gt;.avi" in caseview.facts_html([("Video: <b>.avi", "25 frames/s")])


def test_the_speed_result_is_a_card_with_help_only_after_it_is_recorded(home):  # noqa: F811
    press(home, "load_demo")
    assert "Claimed speed" in drawn(home) and "There is no video" not in drawn(home)
    before = drawn(home).count(HEADING)
    press(home, "check_speed")  # both frames at 0
    assert drawn(home).count(HEADING) == before + 1
    assert "Checked" in labels(home)[f"go_{STEPS.index(SPEED)}"]  # the step bar is up to date


def test_the_speed_check_is_withheld_after_a_failed_check(home):  # noqa: F811
    press(home, "load_demo")
    with open(f"{home.session_state['case'][1]}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    assert "Claimed speed" not in drawn(home) and "check_speed" not in labels(home)


def test_the_report_step_says_what_to_do_before_there_is_one(home):  # noqa: F811
    press(home, "load_demo")
    assert "No report is open." in drawn(home) and "build_report" in labels(home)
    press(home, "close_case")
    new_case(home, f"test-{uuid.uuid4().hex}")
    assert "There is nothing to report yet." in drawn(home)
    assert "build_report" not in labels(home)


def test_custody_entries_are_in_plain_words_without_the_speed_result():
    assert caseview.action_words("INGEST") == "Evidence file recorded"
    assert caseview.action_words("SPEED CONTRADICTED f3-9 20-30kmh") == "Speed check recorded"
    assert caseview.action_words("OWN SPEED UNDETERMINED f0-0") == "Speed check recorded"
    assert caseview.action_words("SOMETHING_NEW 4") == "SOMETHING_NEW 4"


def test_every_action_the_demo_records_has_plain_words(home):  # noqa: F811
    press(home, "load_demo")
    table = next(t.value for t in home.dataframe if "entry hash" in t.value.columns)
    for action in table["action"]:
        assert caseview.action_words(action) != action, action
    assert drawn(home).count('class="cl-count"') == caseview.LATEST


def test_the_custody_log_is_marked_not_verified_after_a_failed_check(home):  # noqa: F811
    press(home, "load_demo")
    with open(f"{home.session_state['case'][1]}/cctv_log.csv", "ab") as file:
        file.write(b"\n")
    home.run()
    assert "NOT VERIFIED" in drawn(home) and "cl-count" not in drawn(home)
    assert any("entry hash" in t.value.columns for t in home.dataframe)


def test_scene_items_are_cards_where_only_collected_is_green():
    item = {"id": "a", "text": "<b>Phone</b>", "title": "Guide", "version": "1", "page": 2}
    mark = scene.Mark(5, "not found", "<i>gone</i>", "", "Asha", datetime(2027, 1, 4))
    rows = [scene.Row(item, ""), scene.Row(item, "mobile phone 1", marks=[mark]),
            scene.Row(item, "mobile phone 2", marks=[replace(mark, status="collected")])]
    page = caseview.scene_html(rows)
    assert page.count("cl-s-passed") == 1 and page.count("cl-s-later") == 1
    assert page.count("cl-s-noted") == 1 and "NOT MARKED" in page and "not found" in page
    assert "<b>" not in page and "&lt;i&gt;gone" in page
    assert "cl-s-explain" not in page and "cl-s-failed" not in page


def found_page(passage="Keep <b>it</b>.\nSecond line."):
    document = SimpleNamespace(title="<i>Guide</i>", version="1")
    return SimpleNamespace(document=document, page=2, label="2", passage=passage)


def test_an_answer_shows_checked_quotes_first_and_the_models_words_apart():
    quote = SimpleNamespace(text="<b>words</b> on the page", result=found_page())
    page = caseview.answer_html(SimpleNamespace(quotes=[quote], summary="<script>Do it"))
    assert page.index("words") < page.index("model&#x27;s summary, not checked") < page.index("Do it")
    assert "<b>" not in page and "<script>" not in page and "<i>" not in page
    nothing = caseview.answer_html(SimpleNamespace(quotes=[], summary=""))
    assert "ot found in the sources" in nothing and "cl-model" not in nothing


def test_a_found_page_keeps_its_lines_and_escapes_its_text():
    page = caseview.passage_html(found_page())
    assert "Keep &lt;b&gt;it&lt;/b&gt;.\nSecond line." in page and "page 2" in page


def test_only_a_verified_checklist_item_is_green():
    item = SimpleNamespace(text="<b>Look</b>", case_type="any", device_type="any", title="Guide",
                           version="1", page=2, verified=False, why="not confirmed yet",
                           confirmed_by=None)
    page = caseview.checklist_html([item])
    assert "Not verified" in page and "cl-s-passed" not in page and "<b>" not in page
    item.verified, item.confirmed_by = True, "Ravi"
    assert "cl-s-passed" in caseview.checklist_html([item])


def place_of_tabs(screen):
    """Where the page of the case stands. Streamlit knows a block by this place."""
    place, = (n for n, block in screen.main.children.items()
              if any(isinstance(b, Tab) for b in getattr(block, "children", {}).values()))
    return place


def test_the_page_keeps_its_place_when_a_message_above_it_comes_and_goes(home, monkeypatch):
    # If it moves, the browser builds it again, and can stay on the old step while the bar shows the new one.
    new_case(home, f"test-{uuid.uuid4().hex}")
    usual = place_of_tabs(home)
    home.session_state["notes"] = ("success", ("Imported 3 events.", "A second line"))
    home.run()
    assert "Imported 3 events." in {m.value for m in home.success}
    assert place_of_tabs(home) == usual
    home.run()
    assert not home.success and place_of_tabs(home) == usual
    monkeypatch.setattr(CustodyLog, "recover", lambda log: (_ for _ in ()).throw(OSError("busy")))
    home.run()
    assert "A save was cut off, and it could not be settled yet." in {m.value for m in home.warning}
    assert place_of_tabs(home) == usual


def test_the_page_keeps_its_place_when_a_check_fails(home, monkeypatch):
    new_case(home, f"test-{uuid.uuid4().hex}")
    usual, load = place_of_tabs(home), reviews.load_review

    def failing(*args):
        made = load(*args)
        made.problems = ["exhibits/1.json has changed"]
        return made
    monkeypatch.setattr(reviews, "load_review", failing)
    monkeypatch.setattr(Review, "empty", False)  # nothing can fail in a case that holds nothing
    home.run()
    assert "Checks failed. No findings are shown." in {m.value for m in home.error}
    assert place_of_tabs(home) == usual
