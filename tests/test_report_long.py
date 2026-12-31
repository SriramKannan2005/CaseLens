"""Very long typed values in the printed PDF: nothing is lost, and nothing runs off a page."""

import io
import re

import pypdf
import pytest

from caselens import lab, report
from caselens.checklist import MAX_NAME, MAX_TEXT
from caselens.lab import NOTE, QUESTION
from test_exhibits import add, book, folders, log, only, record, register, retire  # noqa: F401
from test_forms import dna, typed  # noqa: F401
from test_lab_results import EXAMINER, desk, path, timed  # noqa: F401

MARKS = re.compile(r"[A-Z]{2}\d{3}Q")


def marked(letters, length, gap=""):
    """A value of exactly this length made of numbered marks, so that a missing piece shows."""
    return gap.join(f"{letters}{n:03}Q" for n in range(length // 6 + 1))[:length].rstrip()


def printed(data):
    """(text without spaces, the marks that start outside their page)."""
    text, outside = "", []
    for page in pypdf.PdfReader(io.BytesIO(data)).pages:
        width, height = float(page.mediabox.width), float(page.mediabox.height)

        def seen(words, cm, tm, _font, _size):
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            if words.strip() and not (0 <= x <= width and 0 <= y <= height):
                outside.append((words[:20], round(x), round(y)))

        words = "".join(page.extract_text(visitor_text=seen).split())
        # Without the head and foot of the page, which can stand in the middle of a value.
        text += re.sub(r"Page\d+of\d+", "", words).split("standardscompliance.", 1)[-1]
    return text, outside


@pytest.fixture
def long_case(typed, path, book, desk, app_db, log, tmp_path):  # noqa: F811
    want = {}

    def value(letters, length, gap=""):
        want[letters] = marked(letters, length, gap)
        return want[letters]

    record(book, "seal checked", seal=value("SE", MAX_NAME), reason=value("RE", MAX_TEXT))
    record(book, "opened", reason=value("RW", MAX_TEXT, " "))
    desk(QUESTION, {"text": value("QU", MAX_TEXT), "exhibits": [path.exhibit]})
    path.accept(reason=value("DE", MAX_TEXT))
    desk(NOTE, timed(EXAMINER, 10, exhibit=path.exhibit, text=value("NO", lab.MAX_RESULT)))
    typed(dna(observations=value("OB", 1900), kit=value("KI", MAX_NAME), sample=value("SA", 60)),
          value("TX", lab.MAX_RESULT, "\n"))
    path.review(reason=value("RV", MAX_TEXT))
    path.release()
    return report.build_report(app_db, log, tmp_path, "Asha").data, want


def test_long_values_are_whole_and_on_the_page(long_case):
    data, want = long_case
    text, outside = printed(data)
    lost = {k: [m for m in MARKS.findall(v) if m not in text][:3] for k, v in want.items()}
    assert not {k: m for k, m in lost.items() if m}
    assert not outside


def test_a_result_with_a_form_starts_where_there_is_room(typed, path, app_db, log, tmp_path):  # noqa: F811
    """It is taller than what is left of most pages, so it runs on instead of leaving a page half empty."""
    path.accept()
    typed(dna())
    path.review()
    path.release()
    data = report.build_report(app_db, log, tmp_path, "Asha").data
    pages = [p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages]
    at = next(i for i, p in enumerate(pages) if "in the lab" in p)
    assert "Result 1" in pages[at] and "Sample tested" in pages[at]
