"""Scores for sampled video frames: experimental, and kept out of flags, summaries and the report."""

from datetime import datetime, timezone

import pytest

from caselens import caseview, cases, filechecks, filesview, forensix, report, videoscores
from caselens.filechecks import FACTS, FRAME_SCORES
from ownclip import mov_bytes
from test_exhibits import folders, log  # noqa: F401
from test_filechecks import case  # noqa: F401
from test_imagechecks import FOUND

CLIP = mov_bytes([n * 40 for n in range(30)])


@pytest.fixture
def scored(monkeypatch):
    asked = []

    def run(task, files):
        asked.extend(files)
        return [{**FOUND, "score": 0.9137, "above_strict": True}] * len(files)
    monkeypatch.setattr(forensix, "run", run)
    return asked


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(filechecks, "FRAME_SCORES_ON", True)


def test_the_scores_are_off_and_none_can_be_recorded(case, scored):  # noqa: F811
    number = case.add(CLIP)
    result = videoscores.check(CLIP, case.facts(number).latest(FACTS).data["result"])
    assert filechecks.FRAME_SCORES_ON is False
    with pytest.raises(ValueError, match="switched off"):
        case.files.record_check(case.review(), number, FRAME_SCORES, result, "Asha")


def test_frames_are_spread_over_the_whole_video():
    assert videoscores.sample(30) == [0, 3, 5, 8, 11, 13, 16, 18, 21, 24, 26, 29]
    assert videoscores.sample(5) == [0, 1, 2, 3, 4] and videoscores.sample(1) == [0]


def test_the_scores_are_marked_experimental_with_no_summary(case, scored):  # noqa: F811
    number = case.add(CLIP)
    file = case.facts(number)
    result = videoscores.check(case.files.data(file), file.latest(FACTS).data["result"])
    assert len(scored) == 12 and all(d.startswith(b"\x89PNG") and e == ".png" for d, e in scored)
    assert set(result) == {"frames", "model_sha256", "forensix"}
    assert result["frames"][1]["seconds"] == 0.12
    entry = filechecks.Entry(9, filechecks.CHECK, {"result": result}, "Asha", datetime.now(timezone.utc))
    page = filesview.frame_scores_html(entry)
    assert "Experimental, not measured on video" in page and page.index("Experimental") < page.index("0.91")
    assert not any(w in page.lower() for w in ("average", "highest", "passed", "failed", "forged", "fake"))


def test_a_frame_that_is_not_like_a_photograph_says_so_beside_its_score(case, monkeypatch):  # noqa: F811
    grey = {**FOUND, "score": 0.99, "above_strict": True, "unlike_photograph": "it has no camera grain"}
    monkeypatch.setattr(forensix, "run", lambda task, files: [grey] + [FOUND] * (len(files) - 1))
    file = case.facts(case.add(CLIP))
    result = videoscores.check(case.files.data(file), file.latest(FACTS).data["result"])
    first, second = videoscores.rows(result)[:2]
    assert first[-1] == "no: it has no camera grain" and second[-1] == "not ruled out"


def test_a_frame_that_could_not_be_scored_is_named(case, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forensix, "run", lambda task, files: [{"error": "x"}] + [FOUND] * (len(files) - 1))
    file = case.facts(case.add(CLIP))
    result = videoscores.check(case.files.data(file), file.latest(FACTS).data["result"])
    entry = filechecks.Entry(9, filechecks.CHECK, {"result": result}, "Asha", datetime.now(timezone.utc))
    assert "no score" in filesview.frame_scores_html(entry)


def test_the_scores_change_no_flag_no_summary_and_no_report(case, scored, switched_on):  # noqa: F811
    def seen(review):
        steps = [(s.name, s.state, s.words) for s in caseview.steps(review) if s.name != caseview.CUSTODY]
        page = report.render(review, [], [], False, "test", datetime(2027, 1, 4, tzinfo=timezone.utc))
        return cases.flags_waiting(review), steps, page.split("Custody")[0]
    number = case.add(CLIP)
    file = case.facts(number)
    before = seen(case.review())
    result = videoscores.check(case.files.data(file), file.latest(FACTS).data["result"])
    case.files.record_check(case.review(), number, FRAME_SCORES, result, "Asha")
    review = case.review()
    assert review.added.file(number).latest(FRAME_SCORES) and not review.problems
    after = seen(review)
    assert after[:2] == before[:2]
    page = report.render(review, [], [], False, "test", datetime(2027, 1, 4, tzinfo=timezone.utc))
    assert "0.91" not in page and "xperimental" not in page and "score" not in page.lower()


def test_scores_need_the_facts_first(case, scored, switched_on):  # noqa: F811
    number = case.add(CLIP)
    with pytest.raises(ValueError, match="facts"):
        case.files.record_check(case.review(), number, FRAME_SCORES, {"frames": []}, "Asha")


@pytest.mark.skipif(bool(forensix.missing()), reason="ForensiX is not set up here")
def test_a_real_run_scores_every_sampled_frame(case):  # noqa: F811
    file = case.facts(case.add(CLIP))
    result = videoscores.check(case.files.data(file), file.latest(FACTS).data["result"])
    assert [f["frame"] for f in result["frames"]] == videoscores.sample(30)
    assert all(0 <= f["score"] <= 1 for f in result["frames"])
