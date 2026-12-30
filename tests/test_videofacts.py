"""Facts about a video, on videos made up here. No clip of anything real is used."""

import struct

import numpy
import pytest

from caselens import container, video, videofacts
from caselens.videowriter import avi_bytes
from ownclip import UNEVEN, mov_bytes

EVEN = [n * 40 for n in range(12)]


def fact(facts, name):
    return dict(facts["container"]["facts"])[name]


def short(facts, heading):
    return next(result for name, result, _, _ in videofacts.words(facts) if name == heading)


def test_a_clean_video_has_nothing_to_list():
    facts = videofacts.examine(mov_bytes(EVEN))
    assert facts["decoded"] == facts["container"]["frames"] == 12 and facts["container"]["complete"]
    assert facts["repeats"] == facts["again"] == facts["breaks"] == []
    assert fact(facts, "Picture size") == "16 x 8" and fact(facts, "Tracks") == "video (0.473 s)"
    assert fact(facts, "Made, as the file says") == "not stated (zero)"
    assert short(facts, "Repeated frames") == "None found"


def test_a_planted_repeat_is_found_at_its_frames():
    shades = [0, 1, 2, 3, 3, 3, 4, 5, 6, 7, 8, 9]
    assert videofacts.examine(mov_bytes(EVEN, shades=shades))["repeats"] == [[3, 5]]


def test_a_sequence_that_is_there_twice_is_found_but_a_still_picture_is_not_one():
    shades = [0, 1, 2, 3, 4, 1, 2, 3, 9, 9, 9, 9]
    facts = videofacts.examine(mov_bytes(EVEN, shades=shades))
    assert facts["again"] == [[5, 7, 1]] and facts["repeats"] == [[8, 11]]
    assert videofacts.seen_before(["a", "a", "a", "b", "a", "a", "a"]) == []


def test_missing_frames_and_a_time_jump_are_found_from_the_stored_times():
    times = [0, 40, 80, 120, 240, 280, 320, 2320, 2360, 2400]
    found = videofacts.examine(mov_bytes(times))["breaks"]
    assert [(b["after"], b["kind"], b["missing"]) for b in found] == [(3, "gap", 2), (6, "jump", 49)]


def test_a_time_that_goes_back_is_listed():
    assert videofacts.breaks([0, .04, .08, .02, .06])[0]["kind"] == "goes back"
    assert videofacts.breaks([]) == videofacts.breaks([0]) == []


def test_an_uneven_rate_like_a_phones_is_shown_with_its_note():
    facts = videofacts.examine(mov_bytes(UNEVEN))
    assert [b["after"] for b in facts["breaks"]] == [6]  # the 90 ms gap
    assert "can be normal" in str(videofacts.words(facts))


def test_an_avi_has_no_frame_times_so_that_check_is_not_made():
    frames = [bytes([n]) * (16 * 8 * 3) for n in range(5)]
    facts = videofacts.examine(avi_bytes(frames, 16, 8, 25))
    assert facts["breaks"] is None and facts["times"] is None and facts["decoded"] == 5
    assert short(facts, "Missing frames and time jumps") == "Cannot be checked"
    assert fact(facts, "Video codec") == "uncompressed"
    assert fact(facts, "Frames per second, as the file says") == "25"


def test_empty_entries_of_an_avi_are_counted():
    data = avi_bytes([bytes(16 * 8 * 3)] * 2, 16, 8, 25)
    at = data.index(b"00db")
    data = data[:at] + b"00db" + bytes(4) + data[at:]
    grown = data[:4] + struct.pack("<I", len(data) - 8) + data[8:]
    movie = grown.index(b"movi") - 4
    grown = grown[:movie] + struct.pack("<I", struct.unpack_from("<I", grown, movie)[0] + 8) + grown[
        movie + 4:]
    assert container.read_container(grown)["empty"] == 1


def test_a_count_that_differs_from_the_frames_is_said():
    facts = videofacts.examine(mov_bytes(EVEN))
    facts["container"]["frames"] = 20
    assert short(facts, "Frame count") == "The two counts differ"


@pytest.mark.parametrize("cut", (9, 40, 200, 700, -30, -200))
def test_a_cut_or_broken_file_ends_the_reading_and_never_crashes(cut):
    for data in (mov_bytes(EVEN), avi_bytes([bytes(16 * 8 * 3)] * 3, 16, 8, 25)):
        if container.container_of(data[:cut]):
            assert isinstance(container.read_container(data[:cut])["facts"], list)
        bad = bytearray(data)
        for n in range(20, len(bad), 97):
            bad[n] = 255
        container.read_container(bytes(bad))


def test_something_else_is_refused_and_a_location_is_never_reported():
    with pytest.raises(ValueError, match="not an MP4"):
        container.read_container(b"plain text, not a video")
    place = b"+12.9716+077.5946/"
    atom = struct.pack(">I", len(place) + 12) + b"\xa9xyz" + bytes(4) + place
    udta = struct.pack(">I", len(atom) + 8) + b"udta" + atom
    data = mov_bytes(EVEN) + struct.pack(">I", len(udta) + 8) + b"moov" + udta
    assert "12.97" not in str(videofacts.examine(data))


def test_one_frame_is_taken_out_exactly_and_a_wrong_number_is_refused():
    found = video.read_some(mov_bytes(EVEN), [7, 2])
    assert sorted(found) == [2, 7] and numpy.all(found[7] == 7) and numpy.all(found[2] == 2)
    with pytest.raises(ValueError, match="no frame"):
        video.read_some(mov_bytes(EVEN), [12])


def test_a_video_that_is_too_large_to_scan_is_refused(monkeypatch):
    monkeypatch.setattr(video, "SCAN_LIMITS", (4096, 2304, 5, 10**9))
    with pytest.raises(ValueError, match="too large for the file checks"):
        videofacts.examine(mov_bytes(EVEN))
