"""The videos section of the report: facts, bookmarks and frames, and nothing from ForensiX."""

import re
from datetime import datetime, timezone
from html import unescape

import pytest

from caselens import cases, documentchecks, filechecks, report, video, videofacts
from caselens.filechecks import FACTS, FRAME_SCORES, INDICATORS, SCORES
from caselens.pdftext import read_pages
from caselens.parse import OWN_EXPERIMENT
from ownclip import mov_bytes
from test_documentchecks import PDF
from test_exhibits import book, folders, log, only  # noqa: F401
from test_filechecks import CLIP, case  # noqa: F401
from test_imagechecks import FOUND, PNG

WHEN = datetime(2027, 1, 4, tzinfo=timezone.utc)


def page_of(review):
    return report.render(review, [], review.problems, False, "test", WHEN)


def section(review):
    """The videos section as plain words, and nothing else of the page."""
    page = page_of(review)
    assert page.count("<h2>Videos</h2>") == 1
    inner = page.split("<h2>Videos</h2>")[1].split("<h2>")[0]
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", inner)).split())


def test_the_facts_are_in_the_report_and_are_no_flag(case, book):  # noqa: F811
    waiting = cases.flags_waiting(case.review())
    file = case.facts(case.add(mov_bytes([0, 40, 80, 80 + 1280, 1400]), note="From the example camera"))
    review = case.review()
    assert cases.flags_waiting(review) == waiting
    text = section(review)
    for said in ("clip.mov", "SIMULATED DATA", "From the example camera", file.sha256, "File brand",
                 "Frames that could be decoded: 5", "time jump of 1.28 s", "Repeated frames:",
                 videofacts.REPEATS, videofacts.TIMES, videofacts.MEANING, "by Asha"):
        assert said in text, said
    assert f"Entry {file.latest(FACTS).sequence}" in text


def test_repeated_frames_are_listed(case):  # noqa: F811
    facts = {**videofacts.examine(CLIP), "repeats": [[1, 3]], "again": [[4, 5, 0]]}
    number = case.add()
    case.files.record_check(case.review(), number, FACTS, facts, "Asha")
    assert "Frames 1 to 3 are the same picture" in section(case.review())
    assert "Frames 4 to 5 are the same as the 2 from frame 0" in section(case.review())


def test_a_format_without_frame_times_says_cannot_be_checked(case):  # noqa: F811
    facts = {**videofacts.examine(CLIP), "breaks": None, "times": None}
    number = case.add()
    case.files.record_check(case.review(), number, FACTS, facts, "Asha")
    assert "Missing frames and time jumps: Cannot be checked" in section(case.review())


def test_bookmarks_and_extracted_frames_are_listed_and_a_taken_back_one_says_so(case):  # noqa: F811
    number = case.add()
    file = case.facts(number)
    assert "No bookmarks" in section(case.review()) and "No frames were extracted" in section(case.review())
    case.files.bookmark(case.review(), number, 2, "A lamp goes on", "Ravi")
    gone = case.files.bookmark(case.review(), number, 3, "Wrong place", "Ravi")
    case.files.take_back(case.review(), number, gone, "Mistyped frame", "Mina")
    case.files.add_frame(case.review(), number, 4,
                         video.read_some(case.files.data(file), [4])[4], "Asha")
    text = section(case.review())
    frame, = case.review().added.file(number).frames
    assert "2 0.080 s A lamp goes on" in text and "Wrong place" in text
    assert "Taken back: Mistyped frame" in text and "by Mina" in text
    assert "4 1.400 s" in text and frame.data["sha256"] in text and "not shown here" in text


def test_a_video_whose_facts_were_not_read_says_so(case):  # noqa: F811
    case.add()
    assert "The facts of this video were not read" in section(case.review())


def test_facts_read_twice_show_the_latest_and_name_the_earlier_entry(case):  # noqa: F811
    number = case.add()
    first = case.facts(number).latest(FACTS).sequence
    second = case.facts(number).latest(FACTS).sequence
    text = section(case.review())
    assert f"Entry {second}" in text and f"read before, in entry {first}" in text
    assert text.count("Frames that could be decoded") == 1


def test_nothing_from_forensix_is_in_the_report(case, book, monkeypatch):  # noqa: F811
    monkeypatch.setattr(filechecks, "FRAME_SCORES_ON", True)
    number = case.add()
    case.facts(number)
    frames = {"frames": [{"frame": 0, "seconds": 0, "score": .9137}], "model_sha256": "m", "forensix": "f"}
    case.files.record_check(case.review(), number, FRAME_SCORES, frames, "Asha")
    image = case.add(PNG, name="a.png", exhibit=only(book).id)
    case.files.record_check(case.review(), image, SCORES, FOUND, "Asha")
    paper = case.add(PDF, name="a.pdf")
    found = {"format": "pdf", "indicators": {"page_tree_audit": ["PAGE_COUNT_MISMATCH"]}, "modules": {}}
    case.files.record_check(case.review(), paper, INDICATORS, found, "Asha")
    review = case.review()
    page = page_of(review)
    text = section(review)
    assert not review.problems and "1 image and 1 document" in text and "not in this report" in text
    for left_out in ("0.91", "0.71", "PAGE_COUNT", documentchecks.rows(found)[0][0], "xperimental",
                     "ForensiX", "trict setting"):
        assert left_out not in page, left_out
    assert "score" not in page.lower() and "indicator" not in page.lower()


def test_a_case_with_no_video_has_no_section(case, book):  # noqa: F811
    assert "<h2>Videos</h2>" not in page_of(case.review())


def test_a_failed_check_leaves_the_section_out(case):  # noqa: F811
    number = case.add()
    file = case.facts(number)
    (case.files.folder / file.path).write_bytes(b"changed")
    review = case.review()
    page = page_of(review)
    assert review.problems and "CHECKS FAILED" in page
    assert "<h2>Videos</h2>" not in page and "File brand" not in page and "clip.mov" not in page


def test_typed_text_stays_text(case):  # noqa: F811
    number = case.add(name="<b>a.mov", note="<i>note")
    case.facts(number)
    case.files.bookmark(case.review(), number, 0, "<script>x</script>", "<u>Asha")
    page = page_of(case.review())
    assert "&lt;script&gt;" in page
    assert not any(tag in page for tag in ("<b>a", "<i>note", "<script", "<u>Asha"))


def test_an_own_clip_is_labelled_and_the_real_pdf_holds_the_facts(case, app_db, log, tmp_path):  # noqa: F811
    number = case.add(origin=OWN_EXPERIMENT)
    case.facts(number)
    pages = [p["text"] for p in read_pages(report.build_report(app_db, log, tmp_path, "a").data)]
    words = " ".join(" ".join(pages).split())
    assert "OWN EXPERIMENT DATA" in words and "SIMULATED" not in words
    assert "time jump of 1.28 s" in words and all("OWN EXPERIMENT DATA" in p for p in pages)
