"""Speed clips the project owner recorded: marking, frame times, rule and labels."""

import dataclasses
import json

import pytest

from caselens import importer, review
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.parse import OWN_EXPERIMENT, SIMULATED, CaseError, parse_case
from caselens.speed import action_text, check_speed, check_timed_speed
from caselens.video import check_times, read_timed_frames
from caselens.videowriter import avi_bytes
from ownclip import UNEVEN, mov_bytes, own_settings, write_own_case


def parse(settings):
    files = {"case.json": json.dumps(settings).encode(), "clip.mov": b"video"}
    return parse_case(files.__getitem__)


# Marking

def test_an_own_experiment_case_holds_only_a_speed_clip():
    case = parse(own_settings())
    assert case.data_label == OWN_EXPERIMENT == "OWN EXPERIMENT DATA"
    assert case.records == [] and case.sources == []
    assert case.files == ["case.json", "clip.mov"]


@pytest.mark.parametrize("changes, word", [
    ({"data_origin": None}, "simulated"),
    ({"data_origin": "Own Experiment"}, "own experiment"),
    ({"data_origin": "found online"}, "own experiment"),
    ({"data_origin": True}, "own experiment"),
    ({"simulated": True}, "both"),
    ({"simulated": "yes"}, "both"),
    ({"speed_check": None}, "speed_check"),
    ({"name": None}, "name"),
    ({"sources": []}, "only a speed clip"),
    ({"reference_source": "gate.csv"}, "only a speed clip"),
    ({"travel_table": "travel.csv"}, "only a speed clip"),
])
def test_other_markings_and_contents_are_refused(changes, word):
    settings = {k: v for k, v in own_settings(**changes).items() if v is not None}
    with pytest.raises(CaseError, match=word):
        parse(settings)


# Frame times

def test_uneven_frame_times_are_read_from_the_file():
    times, frames = read_timed_frames(mov_bytes(UNEVEN))
    assert [t * 1000 for t in times] == pytest.approx(UNEVEN, abs=0.01)
    assert [int(f[0, 0, 0]) for f in frames] == list(range(len(UNEVEN)))


def test_a_format_without_dependable_frame_times_is_refused():
    with pytest.raises(ValueError, match="MP4 or MOV"):
        read_timed_frames(avi_bytes([bytes(16 * 8 * 3)] * 3, 16, 8, 25))


@pytest.mark.parametrize("times", [
    [0, 0.03, 0.03], [0, 0.05, 0.04], [0, float("nan"), 0.1], [0, float("inf")], [0, 0, 0]])
def test_times_that_do_not_increase_are_refused(times):
    with pytest.raises(ValueError, match="frame times"):
        check_times(times)


# The rule

def timed(start, end, times, claim=(0, 9000)):
    return check_timed_speed(start, end, times, 2.0, 0.05, *claim)


def test_two_frames_per_mark_are_measured_with_the_real_frame_times():
    times = [t / 1000 for t in UNEVEN]
    result = timed(2, 12, times)
    assert result.frames == 10
    assert result.low == pytest.approx(1.95 / (0.520 - 0.0) * 3.6)
    assert result.high == pytest.approx(2.05 / (0.390 - 0.140) * 3.6)


def test_with_even_times_it_is_the_plus_or_minus_four_frame_rule():
    times = [n / 25 for n in range(40)]
    result = timed(5, 30, times)
    same = check_speed(5, 30, 25, 2.0, 0.05, 0, 9000, mark_error_frames=2)
    assert (result.low, result.high) == pytest.approx((same.low, same.high))
    assert result.verdict == same.verdict


@pytest.mark.parametrize("difference, ranged", [(-3, False), (3, False), (4, False), (5, True)])
def test_a_difference_of_four_frames_or_fewer_is_undetermined(difference, ranged):
    result = timed(10, 10 + difference, [n / 25 for n in range(40)])
    assert (result.low is not None) == ranged
    assert ranged or result.verdict == "UNDETERMINED"


@pytest.mark.parametrize("start, end, ranged", [
    (1, 20, False), (2, 20, True), (5, 37, True), (5, 38, False)])
def test_marks_too_near_the_ends_of_the_clip_are_undetermined(start, end, ranged):
    result = timed(start, end, [n / 25 for n in range(40)])
    assert (result.low is not None) == ranged
    if not ranged:
        assert result.verdict == "UNDETERMINED" and "2 frames before" in result.reason


def test_the_custody_action_says_own_and_fits_the_column():
    widest = check_speed(2994, 2999, 120, 99999, 0.5, 30, 40, mark_error_frames=2)
    text = action_text(2994, 2999, dataclasses.replace(widest, verdict="UNDETERMINED"), own=True)
    assert text.startswith("OWN SPEED UNDETERMINED f2994-2999 ") and len(text) <= 64


# Import and review

@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def imported(app_db, log, tmp_path):
    folder = write_own_case(tmp_path / "own")
    result = importer.import_case(app_db, log, folder, "analyst")
    return folder, result


def test_import_and_review_label_it_own_and_never_simulated(app_db, log, imported):
    folder, result = imported
    seen = review.load_review(app_db, log, folder)
    assert seen.problems == [] and seen.data_label == OWN_EXPERIMENT
    assert [path for path, _, _ in seen.files] == ["case.json", "clip.mov"]
    for text in (importer.format_report(result), review.format_review(seen)):
        assert text.startswith(OWN_EXPERIMENT) and "SIMULATED" not in text
        assert "pairs compared" not in text and "Clock offset" not in text


def test_it_can_be_imported_only_once_although_it_has_no_events(app_db, log, imported):
    with pytest.raises(importer.AlreadyImported):
        importer.import_case(app_db, log, imported[0], "analyst")


def test_an_import_that_did_not_finish_is_not_shown_as_imported(app_db, log, tmp_path):
    from caselens.evidence import register_file
    folder = write_own_case(tmp_path / "own")
    for name in ("case.json", "clip.mov"):
        register_file(log, folder, name, "analyst")
    seen = review.load_review(app_db, log, folder)
    assert any("nothing has been imported" in p for p in seen.problems)


def test_an_event_added_to_the_database_is_a_problem(app_db, log, imported, case_id):
    with app_db.cursor() as cursor:
        cursor.execute(
            "INSERT INTO `event` (case_id, source_file, source_line, module, description,"
            " subject, location, time_kind) VALUES (%s, 'x.csv', 1, 'm', 'd', 'P1', 'A',"
            " 'within')", (case_id,))
    seen = review.load_review(app_db, log, imported[0])
    assert any("do not match" in p for p in seen.problems)


def test_a_changed_clip_keeps_the_own_label_but_a_changed_case_file_has_none(
        app_db, log, imported):
    folder = imported[0]
    (folder / "clip.mov").write_bytes(b"changed")
    seen = review.load_review(app_db, log, folder)
    assert seen.problems and seen.data_label == OWN_EXPERIMENT
    (folder / "case.json").write_text('{"simulated": true}', encoding="utf-8")
    seen = review.load_review(app_db, log, folder)
    assert seen.data_label not in (OWN_EXPERIMENT, SIMULATED)
    assert review.format_review(seen).startswith("DATA TYPE NOT VERIFIED")
