"""The simulated video, and the speed check run on its frames."""

import json
import struct
import sys

import pytest

from caselens import video
from caselens.generate import generate_case
from caselens.parse import CaseError, parse_case
from caselens.speed import check_speed
from caselens.video import read_frames
from caselens.videowriter import avi_bytes


def test_written_frames_are_read_back_exactly():
    red = bytes((0, 0, 255)) * (16 * 8)  # pixels are blue, green, red
    blue = bytes((255, 0, 0)) * (16 * 8)
    fps, frames = read_frames(avi_bytes([red, blue, red], 16, 8, 25))
    assert fps == 25 and len(frames) == 3
    assert frames[0].shape == (8, 16, 3)
    assert list(frames[0][0, 0]) == [0, 0, 255] and list(frames[1][7, 15]) == [255, 0, 0]


def test_rows_are_not_flipped():
    top = bytes((255, 255, 255)) * 8 + bytes(3) * 8 * 3
    _, frames = read_frames(avi_bytes([top], 8, 4, 25))
    assert frames[0][0, 0][0] == 255 and frames[0][3, 0][0] == 0


def test_bytes_that_are_not_a_video_are_refused():
    with pytest.raises(ValueError):
        read_frames(b"not a video")


def load(folder):
    case = parse_case(lambda name: (folder / name).read_bytes())
    key = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    return case, key["speed"]


@pytest.mark.parametrize("seed", range(12))
def test_generated_video_speeds_give_the_expected_verdicts(tmp_path, seed):
    generate_case(tmp_path / "c", seed=seed)
    case, truth = load(tmp_path / "c")
    check = case.speed_check
    fps, frames = read_frames((tmp_path / "c" / check.video).read_bytes())
    assert "camera.avi" in case.files and len(frames) > truth["end_frame"]
    result = check_speed(truth["start_frame"], truth["end_frame"], fps, check.distance_m,
                         check.distance_error_m, check.claim_kmh_low, check.claim_kmh_high)
    assert result.low <= truth["true_kmh"] <= result.high
    assert result.verdict == truth["expected"]


def test_the_vehicle_reaches_each_mark_at_the_frame_in_the_key(tmp_path):
    generate_case(tmp_path / "c", seed=1)
    case, truth = load(tmp_path / "c")
    _, frames = read_frames((tmp_path / "c" / "camera.avi").read_bytes())

    def front(frame):  # rightmost vehicle pixel (yellow) in the vehicle's row
        return max(x for x, (b, g, r) in enumerate(frame[34]) if r > 200 and g > 200 and b < 50)

    for mark, key in ((20, "start_frame"), (140, "end_frame")):
        assert front(frames[truth[key]]) >= mark > front(frames[truth[key] - 1])


def test_all_three_verdicts_appear_across_seeds(tmp_path):
    seen = set()
    for seed in range(20):
        generate_case(tmp_path / str(seed), seed=seed)
        seen.add(load(tmp_path / str(seed))[1]["expected"])
    assert seen == {"SUPPORTED", "CONTRADICTED", "UNDETERMINED"}


@pytest.mark.parametrize("change, word", [
    ({"distance_m": 0}, "distance"),
    ({"distance_error_m": -1}, "distance"),
    ({"claim_kmh_low": 90, "claim_kmh_high": 10}, "claim"),
    ({"claim_kmh_low": "fast"}, "speed_check"),
    ({"video": "../x.avi"}, "plain path"),
])
def test_a_bad_speed_check_in_the_case_file_is_reported(tmp_path, change, word):
    generate_case(tmp_path / "c", seed=1)
    path = tmp_path / "c" / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    case["speed_check"].update(change)
    path.write_text(json.dumps(case), encoding="utf-8")
    with pytest.raises(CaseError, match=word):
        parse_case(lambda name: (tmp_path / "c" / name).read_bytes())


@pytest.mark.parametrize("limit, value", [
    ("MAX_WIDTH", 15), ("MAX_HEIGHT", 7), ("MAX_FRAMES", 2), ("MAX_BYTES", 16 * 8 * 3 * 2)])
def test_a_video_that_decodes_too_large_is_refused(monkeypatch, limit, value):
    data = avi_bytes([bytes(16 * 8 * 3)] * 3, 16, 8, 25)
    assert len(read_frames(data)[1]) == 3
    monkeypatch.setattr(video, limit, value)
    with pytest.raises(ValueError, match="too large"):
        read_frames(data)


def bottom_up():
    """A real uncompressed AVI stored bottom-up: the kind that crashes OpenCV 5.1."""
    data = bytearray(avi_bytes([bytes(64 * 48 * 3)] * 5, 64, 48, 25))
    height = data.index(b"strf") + 16  # tag, size, biSize, biWidth, then biHeight
    assert struct.unpack_from("<i", data, height)[0] == -48
    struct.pack_into("<i", data, height, 48)
    return bytes(data)


def test_a_bottom_up_uncompressed_video_is_refused_from_its_header():
    with pytest.raises(ValueError, match="bottom-up"):
        read_frames(bottom_up())


def test_the_same_video_cannot_crash_this_process_without_the_header_check(monkeypatch):
    monkeypatch.setattr(video, "_refuse_known_crash", lambda data: None)
    with pytest.raises(ValueError, match="OpenCV stopped while reading"):
        read_frames(bottom_up())


@pytest.mark.parametrize("code", ["import os; os._exit(139)", "import time; time.sleep(30)"])
def test_a_decoder_that_dies_or_hangs_is_reported_as_a_refused_video(monkeypatch, code):
    monkeypatch.setattr(video, "DECODER", [sys.executable, "-c", code])
    monkeypatch.setattr(video, "TIMEOUT", 3)
    with pytest.raises(ValueError, match="refused"):
        read_frames(avi_bytes([bytes(16 * 8 * 3)], 16, 8, 25))
