"""Files added for analysis: kept byte for byte, logged, and never mixed. Generated videos only."""

import hashlib
import zlib

import numpy
import pytest

from caselens import cases, filechecks, report, scene, video, videofacts
from caselens.checklist import CASE_TYPES
from caselens.evidence import read_unloaded
from caselens.exhibits import Exhibits
from caselens.filechecks import FACTS, Files
from caselens.generate import generate_case
from caselens.importer import import_case
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.review import load_review
from ownclip import mov_bytes, write_own_case
from test_exhibits import add as add_exhibit
from test_exhibits import book, folders, log, only  # noqa: F401

CLIP = mov_bytes([0, 40, 80, 120, 1400, 1440])


@pytest.fixture
def case(app_db, log, tmp_path):  # noqa: F811
    """The case as it is now, and one way to change it."""
    class Case:
        files = Files(log)

        def review(self, folder=tmp_path):
            return load_review(app_db, log, folder)

        def add(self, data=CLIP, origin=SIMULATED, confirmed=True, **more):
            return self.files.add(self.review(), data, more.pop("name", "clip.mov"), origin, confirmed,
                                  "Asha", **more)

        def facts(self, number):
            file = self.review().added.file(number)
            self.files.record_check(self.review(), number, FACTS,
                                    videofacts.examine(self.files.data(file)), "Asha")
            return self.review().added.file(number)
    return Case()


def test_an_added_video_is_kept_byte_for_byte_with_its_hash_in_the_log(case, log):  # noqa: F811
    number = case.add(note="From the example camera")
    review = case.review()
    file = review.added.file(number)
    assert not review.problems and review.data_label == SIMULATED and not review.empty
    assert case.files.data(file) == CLIP and file.sha256 == hashlib.sha256(CLIP).hexdigest()
    kept, added = log.entries()
    assert (kept.action, kept.file_hash) == ("FILE_KEPT", file.sha256) and added.action == "FILE_ADD"
    with pytest.raises(ValueError, match="already added"):
        case.add()


@pytest.mark.parametrize("changes, message", [
    ({"data": b"\xff\xd8\xff not a video"}, "cannot be added"), ({"origin": "real"}, "say whether"),
    ({"confirmed": False}, "confirm what"), ({"name": " "}, "file name"), ({"exhibit": 9}, "not in the")])
def test_a_file_that_may_not_be_added_leaves_no_entry(case, log, changes, message):  # noqa: F811
    with pytest.raises(ValueError, match=message):
        case.add(**changes)
    assert log.entries() == []


def test_a_video_that_is_too_large_is_refused(case, monkeypatch):
    monkeypatch.setitem(filechecks.KINDS, "video", filechecks.Kind(("mov",), 100, True))
    with pytest.raises(ValueError, match="may be up to"):
        case.add()


def test_an_own_clip_makes_an_own_experiment_case_that_takes_nothing_simulated(
        case, log, app_db, tmp_path):  # noqa: F811
    case.add(origin=OWN_EXPERIMENT)
    review = case.review()
    assert review.data_label == OWN_EXPERIMENT and not review.problems
    assert log.entries()[-1].action == "FILE_ADD OWN EXPERIMENT"
    with pytest.raises(ValueError, match="kept apart"):
        case.add(mov_bytes([0, 40]))
    with pytest.raises(ValueError, match="simulated"):
        add_exhibit(Exhibits(log), app_db, log, tmp_path)
    with pytest.raises(ValueError, match="simulated"):
        scene.Scene(log).start(review, CASE_TYPES[0], {}, "Asha", True, [])
    generate_case(tmp_path / "sim", seed=1)
    with pytest.raises(ValueError, match="own experiment clip"):
        import_case(app_db, log, tmp_path / "sim", "Asha")
    assert case.add(mov_bytes([0, 40]), origin=OWN_EXPERIMENT)


def test_a_simulated_case_takes_no_own_clip_and_no_own_experiment(case, book, log, app_db,  # noqa: F811
                                                                  tmp_path):
    with pytest.raises(ValueError, match="kept apart"):
        case.add(origin=OWN_EXPERIMENT)
    number = case.add(exhibit=only(book).id)
    assert case.review().added.file(number).entry.data["exhibit"] == only(book).id
    with pytest.raises(ValueError, match="only a"):
        import_case(app_db, log, write_own_case(tmp_path / "own"), "Asha")


def test_a_simulated_case_can_still_be_imported_after_a_simulated_file(case, log, app_db,  # noqa: F811
                                                                       tmp_path):
    case.add()
    generate_case(tmp_path / "sim", seed=1)
    import_case(app_db, log, tmp_path / "sim", "Asha")
    review = case.review(tmp_path / "sim")
    assert not review.problems and review.imported and len(review.added.files) == 1


def test_a_changed_or_missing_file_withholds_the_case(case):
    number = case.add()
    path = case.files.folder / case.review().added.file(number).path
    data = path.read_bytes()
    path.write_bytes(data[:-1] + b"x")
    review = case.review()
    assert review.problems and "added file" in review.problems[0]
    path.unlink()
    assert case.review().problems


def test_a_check_is_recorded_and_a_second_run_keeps_the_first(case):
    number = case.add()
    case.facts(number)
    file = case.facts(number)
    assert len(file.checks) == 2 and file.latest(FACTS) is file.checks[1]
    assert file.latest(FACTS).data["result"]["breaks"][0]["kind"] == "jump"
    assert file.latest(FACTS).data["sha256"] == file.sha256
    with pytest.raises(ValueError, match="not for a video"):
        case.files.record_check(case.review(), number, "something", {}, "Asha")


def test_bookmarks_hold_the_frame_time_and_are_taken_back_with_a_reason(case, log):  # noqa: F811
    number = case.add()
    with pytest.raises(ValueError, match="facts of this video first"):
        case.files.bookmark(case.review(), number, 4, "Look here", "Asha")
    case.facts(number)
    mark = case.files.bookmark(case.review(), number, 4, "Look here", "Asha")
    found, = case.review().added.file(number).standing
    assert (found.data["frame"], found.data["seconds"], found.data["note"]) == (4, 1.4, "Look here")
    for wrong in (-1, 6, "1"):
        with pytest.raises(ValueError, match="no frame"):
            case.files.bookmark(case.review(), number, wrong, "x", "Asha")
    with pytest.raises(ValueError, match="why it is taken back"):
        case.files.take_back(case.review(), number, mark, "", "Asha")
    before = log.entries()
    case.files.take_back(case.review(), number, mark, "Wrong frame", "Asha")
    file = case.review().added.file(number)
    assert file.standing == [] and len(file.bookmarks) == 1 and log.entries()[:-1] == before
    with pytest.raises(ValueError, match="already taken back"):
        case.files.take_back(case.review(), number, mark, "Again", "Asha")


def unpack(data):
    """The pixels of a PNG written by filechecks.png, as blue, green, red."""
    width, height = (int.from_bytes(data[n:n + 4], "big") for n in (16, 20))
    at = data.index(b"IDAT")
    raw = zlib.decompress(data[at + 4:at + 4 + int.from_bytes(data[at - 4:at], "big")])
    rows = numpy.frombuffer(raw, numpy.uint8).reshape(height, 1 + width * 3)
    return rows[:, 1:].reshape(height, width, 3)[:, :, ::-1]


def test_an_extracted_frame_is_exact_and_logged_with_the_video_it_came_from(case, log):  # noqa: F811
    number = case.add()
    file = case.facts(number)
    picture = video.read_some(case.files.data(file), [3])[3]
    case.files.add_frame(case.review(), number, 3, picture, "Asha")
    frame, = case.review().added.file(number).frames
    assert frame.data["video_sha256"] == file.sha256 and frame.data["seconds"] == .12
    kept = next(e for e in log.entries() if e.sequence == frame.data["kept"])
    data = read_unloaded(case.files.folder, kept.file_path)
    assert kept.file_hash == frame.data["sha256"] == hashlib.sha256(data).hexdigest()
    assert numpy.array_equal(unpack(data), picture)
    with pytest.raises(ValueError, match="already extracted"):
        case.files.add_frame(case.review(), number, 3, picture, "Asha")


def test_a_png_has_its_colours_the_right_way_round():
    picture = numpy.arange(24, dtype=numpy.uint8).reshape(2, 4, 3)
    assert numpy.array_equal(unpack(filechecks.png(picture)), picture)


def test_a_change_made_elsewhere_is_noticed(case):
    old = case.review()
    case.add()
    with pytest.raises(ValueError, match="has changed since"):
        case.files.add(old, mov_bytes([0, 40]), "b.mov", SIMULATED, True, "Asha")


def test_nothing_found_is_a_flag_or_in_the_report_which_says_so(case, book):  # noqa: F811
    waiting = cases.flags_waiting(case.review())
    number = case.add()
    case.facts(number)
    review = case.review()
    assert cases.flags_waiting(review) == waiting
    page = report.render(review, [], [], False, "test", review.custody[-1].timestamp)
    assert "Added files" in page and "not in this report" in page and "time jump" not in page
