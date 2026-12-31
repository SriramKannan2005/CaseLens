"""The measuring script for picture checks on video. Generated videos only, and never an accuracy from them."""

import json

import numpy
import pytest

from caselens import filechecks, measure_video as measure, video, videofacts
from caselens.videowriter import mov_bytes


@pytest.fixture
def clips(tmp_path):
    return measure.generate(tmp_path / "clips")


@pytest.fixture
def looked(monkeypatch):
    """What was looked at, in order. Decoding every copy takes minutes, and one test below does it."""
    clips = []

    def look(plan, chosen):
        for c in chosen:
            path = measure.Path(plan["folder"]) / c["name"]
            assert path.is_file()
            clips.append(c["name"])
        return {c["name"]: {what: {measure.SCORE: .1 + .01 * n + (what == measure.FAULTS[1]) * .5,
                                   measure.REPEATS: what == measure.FAULTS[2],
                                   measure.BREAKS: what == measure.FAULTS[3]}
                            for what in (measure.CONTROL, *measure.FAULTS)}
                for n, c in enumerate(chosen)}
    monkeypatch.setattr(measure, "_look", look)
    return clips


def test_a_picture_is_written_as_it_was():
    rng = numpy.random.default_rng(1)
    frames = [rng.integers(0, 256, (8, 16, 3), numpy.uint8) for _ in range(3)]  # blue, green, red
    data = mov_bytes([0, 40, 95], 16, 8, frames=[f[:, :, ::-1].tobytes() for f in frames])
    times, back = video.read_timed_frames(data)
    assert all((a == b).all() for a, b in zip(frames, back)) and times == pytest.approx([0, .04, .095])


def test_the_plan_is_made_before_any_result_and_only_once(clips, tmp_path):
    plan = measure.plan(clips, tmp_path / "out")
    assert (len(plan["set"]), len(plan["test"])) == (6, 4)
    assert not {c["sha256"] for c in plan["set"]} & {c["sha256"] for c in plan["test"]}
    assert plan["origin"] == measure.GENERATED and plan["encoder"] == measure.ENCODER
    with pytest.raises(FileExistsError):
        measure.plan(clips, tmp_path / "out")
    again = measure.plan(clips, tmp_path / "other")
    assert again["set"] == plan["set"]  # not chosen anew until it looks good


def test_it_takes_exactly_ten_different_clips(clips, tmp_path):
    first, *rest = sorted(clips.glob("*.mov"))
    data = first.read_bytes()
    first.unlink()
    with pytest.raises(ValueError, match="10 clips"):
        measure.plan(clips, tmp_path / "out")
    first.write_bytes(rest[0].read_bytes())
    with pytest.raises(ValueError, match="different"):
        measure.plan(clips, tmp_path / "out")
    first.write_bytes(data)
    measure.plan(clips, tmp_path / "out")


def test_other_videos_need_the_owners_statement(clips, tmp_path):
    (clips / measure.MADE_HERE).unlink()
    with pytest.raises(ValueError, match="own clip, filmed for this project"):
        measure.plan(clips, tmp_path / "out")
    assert measure.plan(clips, tmp_path / "out", own=True)["origin"] == measure.OWN


def test_controls_and_copies_go_through_the_same_writer_and_only_the_fault_differs(clips):
    part = measure.read_part(sorted(clips.glob("*.mov"))[0])
    other = measure.read_part(sorted(clips.glob("*.mov"))[1])
    made = measure.copies(part, other, "x")
    assert list(made) == [measure.CONTROL, *measure.FAULTS]
    facts = {name: videofacts.examine(data) for name, data in made.items()}
    assert facts[measure.CONTROL]["repeats"] == facts[measure.CONTROL]["breaks"] == []
    assert facts["repeated frames"]["repeats"] and facts["missing frames"]["breaks"]
    for name in ("patch from the same frame", "patch from another clip"):
        assert facts[name]["decoded"] == facts[measure.CONTROL]["decoded"]
        assert facts[name]["repeats"] == facts[name]["breaks"] == []
        a, b = (video.read_timed_frames(made[n])[1] for n in (measure.CONTROL, name))
        assert (a[0] == b[0]).all() and not (a[-1] == b[-1]).all()


def test_the_threshold_comes_from_the_six_and_is_written_down_before_the_test(clips, tmp_path, looked):
    out = tmp_path / "out"
    plan = measure.plan(clips, out)
    with pytest.raises(ValueError, match="thresholds first"):
        measure.test(out)
    kept = measure.thresholds(out)
    assert looked == [c["name"] for c in plan["set"]]
    assert kept["threshold"] == max(kept["controls"]) and len(kept["controls"]) == 6
    with pytest.raises(FileExistsError):
        measure.thresholds(out)
    measure.test(out)
    assert looked[6:] == [c["name"] for c in plan["test"]]
    with pytest.raises(FileExistsError):
        measure.test(out)


def test_a_plan_that_changed_is_refused(clips, tmp_path, looked):
    out = tmp_path / "out"
    plan = measure.plan(clips, out)
    measure.thresholds(out)
    plan["set"], plan["test"] = plan["set"][:4], plan["set"][4:]
    (out / "plan.json").write_text(json.dumps(plan), "utf-8")
    with pytest.raises(ValueError, match="changed since"):
        measure.test(out)
    assert len(looked) == 6


def test_a_real_look_at_two_clips_and_a_clip_that_changed_is_refused(clips, tmp_path, monkeypatch):
    monkeypatch.setattr(measure, "frame_score", lambda data, facts: .5)  # in place of ForensiX
    plan = measure.plan(clips, tmp_path / "out")
    two = plan["test"][:2]
    seen = measure._look(plan, two)
    assert list(seen) == [c["name"] for c in two]
    for v in seen.values():
        assert v[measure.CONTROL] == {measure.SCORE: .5, measure.REPEATS: False, measure.BREAKS: False}
        assert v["repeated frames"][measure.REPEATS] and v["missing frames"][measure.BREAKS]
    path = clips / two[0]["name"]
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ValueError, match="changed since"):
        measure._look(plan, two)


def test_generated_videos_give_no_accuracy(clips, tmp_path, looked):
    out = tmp_path / "out"
    measure.plan(clips, out)
    measure.thresholds(out)
    text = measure.test(out)
    assert "GENERATED VIDEOS" in text and "No accuracy is given" in text
    assert "found" not in text and "false alarm" not in text.lower() and "%" not in text
    assert "marks" not in json.loads((out / "test.json").read_text("utf-8"))


def test_own_clips_get_counts_with_their_limits(clips, tmp_path, looked):
    (clips / measure.MADE_HERE).unlink()
    out = tmp_path / "out"
    measure.plan(clips, out, own=True)
    measure.thresholds(out)
    text = measure.test(out)
    assert "OWN EXPERIMENT DATA" in text and "SIMULATED" not in text
    assert "one phone, 10 clips and faults planted by our own script" in text
    assert "false alarms" in text and "| untouched control | highest frame score | 0 of 4 |" in text
    assert "| patch from another clip | highest frame score | 4 of 4 |" in text


def test_measuring_does_not_switch_the_scores_on(clips, tmp_path, looked):
    measure.plan(clips, tmp_path / "out")
    measure.thresholds(tmp_path / "out")
    assert filechecks.FRAME_SCORES_ON is False
