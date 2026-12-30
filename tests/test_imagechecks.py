"""Image scores: both settings with their measured limits, and never a verdict or a location."""

import json
from datetime import datetime, timezone

import numpy
import pytest

from caselens import cases, filechecks, filesview, forensix, imagechecks, report
from caselens.filechecks import SCORES, Files
from caselens.review import load_review
from test_exhibits import book, folders, log, only  # noqa: F401

PNG = filechecks.png(numpy.zeros((70, 90, 3), "uint8"))
FOUND = {"score": 0.71, "confidence": 0.8, "above_strict": False, "above_loose": True,
         "frequency": 0.3, "grain": 0.4, "unlike_photograph": "",
         "metadata": {"file_format": "PNG", "image_width": 90, "image_height": 70, "has_exif": True,
                      "camera_make": "<b>Made-up</b>", "camera_model": None, "software_tag": None,
                      "date_time_original": None, "date_time_digitized": None, "metadata_error": None}}


@pytest.fixture
def scored(monkeypatch):
    def scored(**changes):
        monkeypatch.setattr(forensix, "run", lambda task, files: [{**FOUND, **changes}] * len(files))
        return imagechecks.check(PNG, ".png")
    return scored


def entry(result):
    return filechecks.Entry(7, filechecks.CHECK, {"result": result}, "Asha", datetime.now(timezone.utc))


def test_both_settings_are_shown_with_their_measured_limits(scored):
    html = filesview.image_html(entry(scored()))
    for words in ("0.71", "Strict", "Loose", "2 of 400", "43 of 400", "63 of 400", "326 of 400",
                  "above this setting", "not above this setting", imagechecks.MEANING):
        assert words in html
    assert "<b>Made-up" not in html
    low = html.lower()
    assert not any(w in low for w in ("passed", "failed", "forged", "fake", "genuine", "gps", "latitude"))


def test_an_image_unlike_a_photograph_says_that_the_limits_do_not_apply(scored):
    assert "do not apply" in filesview.image_html(entry(scored(unlike_photograph="it has no camera grain")))
    assert "do not apply" not in filesview.image_html(entry(scored()))


def test_the_record_names_the_model_and_the_source(scored):
    found = scored()
    assert (found["model_sha256"], found["forensix"]) == (forensix.MODEL_SHA256, forensix.SOURCE)
    assert not any("gps" in k.lower() or "location" in k.lower() for k in found["metadata"])


def test_an_image_that_could_not_be_checked_gives_no_result(monkeypatch):
    monkeypatch.setattr(forensix, "run", lambda task, files: [{"error": "it could not be read"}])
    with pytest.raises(ValueError, match="could not be read"):
        imagechecks.check(PNG, ".png")


def test_an_image_needs_an_exhibit_and_its_scores_are_no_flag_and_not_in_the_report(
        app_db, log, book, tmp_path, scored):  # noqa: F811
    files = Files(log)

    def review():
        return load_review(app_db, log, tmp_path)

    with pytest.raises(ValueError, match="exhibit"):
        files.add(review(), PNG, "a.png", "SIMULATED DATA", True, "Asha")
    exhibit = only(book).id
    with pytest.raises(ValueError, match="simulated"):
        files.add(review(), PNG, "a.png", "OWN EXPERIMENT DATA", True, "Asha", exhibit)
    number = files.add(review(), PNG, "a.png", "SIMULATED DATA", True, "Asha", exhibit)
    waiting = cases.flags_waiting(review())
    files.record_check(review(), number, SCORES, scored(), "Asha")
    now = review()
    assert not now.problems and now.added.file(number).latest(SCORES).data["result"]["score"] == 0.71
    assert cases.flags_waiting(now) == waiting
    page = report.render(now, [], [], False, "test", now.custody[-1].timestamp)
    assert "not in this report" in page and "0.71" not in page and "trict setting" not in page


@pytest.mark.parametrize("data, kind", [(PNG, "image"), (b"\xff\xd8\xff\xe0abc", "image"), (b"GIF89a", None)])
def test_an_image_is_known_by_its_bytes(data, kind):
    assert filechecks.kind_of(data)[0] == kind


@pytest.mark.skipif(bool(forensix.missing()), reason="ForensiX is not set up here")
def test_a_real_run_gives_a_result_that_can_be_recorded():
    found = imagechecks.check(PNG, ".png")
    assert 0 <= found["score"] <= 1 and found["unlike_photograph"] and json.dumps(found)
