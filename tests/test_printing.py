"""The PDF report: made by a real headless browser, then read back page by page."""

import hashlib
import re
import sys
import time
from pathlib import Path

import pytest

from caselens import printing, report
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.generate import generate_case
from caselens.importer import import_case
from caselens.pdftext import read_pages

LABEL = "SIMULATED DATA"


def page(body, policy=""):
    return (f"<!DOCTYPE html>{policy}<title>t</title><style>@page {{ size: A4 }}</style>"
            f"<p>{LABEL}</p>{body}").encode()


def squeezed(text):
    return re.sub(r"\s", "", text)


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def folder(app_db, log, tmp_path):
    generate_case(tmp_path / "case", seed=1)
    import_case(app_db, log, tmp_path / "case", "analyst")
    return tmp_path / "case"


def test_the_report_is_an_a4_pdf_with_the_label_and_number_on_every_page(app_db, log, folder):
    made = report.build_report(app_db, log, folder, "analyst")
    assert made.data.startswith(b"%PDF-")
    assert log.entries()[-1].file_hash == made.sha256 == hashlib.sha256(made.data).hexdigest()
    sizes = re.findall(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)", made.data)
    assert sizes and all(abs(float(w) - 595) < 2 and abs(float(h) - 842) < 2 for w, h in sizes)
    pages = [p["text"] for p in read_pages(made.data)]
    assert len(pages) > 2
    for number, text in enumerate(pages, start=1):
        assert LABEL in text and f"Page {number} of {len(pages)}" in text
    assert "Summary" in pages[0] and "FILES AND CUSTODY LOG PASSED" in pages[0]
    whole = squeezed("".join(pages))
    for entry in log.entries()[:-1]:
        assert entry.entry_hash in whole  # wrapped, but complete
    # Table heads are repeated where a table goes on to another page.
    assert sum("time range" in text for text in pages) > 1


def test_no_local_path_is_in_the_pdf(app_db, log, folder, tmp_path):
    made = report.build_report(app_db, log, folder, "analyst")
    text = "".join(p["text"] for p in read_pages(made.data))
    for trace in ("file:", "C:\\", "C:/", tmp_path.name):
        assert trace not in text
    assert b"file:" not in made.data and b"report.html" not in made.data


def test_a_failed_report_says_so_on_every_page(app_db, log, folder):
    (folder / "travel_times.csv").write_bytes(b"x")
    made = report.build_report(app_db, log, folder, "analyst")
    pages = [p["text"] for p in read_pages(made.data)]
    assert not made.passed and all("CHECKS FAILED" in text for text in pages)
    assert "HARD" not in "".join(pages)


def test_without_a_browser_there_is_no_report_and_no_entry(app_db, log, folder, monkeypatch):
    monkeypatch.setattr(printing, "browsers", lambda: [])
    before = len(log.entries())
    with pytest.raises(ValueError, match="Microsoft Edge or Google Chrome, and neither was found"):
        report.build_report(app_db, log, folder, "analyst")
    assert len(log.entries()) == before


def test_the_other_browser_is_tried_when_the_first_does_not_work(monkeypatch, tmp_path):
    real = printing.browsers()
    broken = tmp_path / "broken.exe"
    broken.write_bytes(b"not a program")
    monkeypatch.setattr(printing, "browsers", lambda: [broken, *real])
    assert printing.make_pdf(page("x"), (LABEL,)).startswith(b"%PDF-")
    monkeypatch.setattr(printing, "browsers", lambda: [broken])
    with pytest.raises(ValueError, match="could not make the PDF"):
        printing.make_pdf(page("x"), (LABEL,))


def test_a_pdf_with_a_page_without_the_label_is_refused():
    second = '<p style="break-before: page">no label here</p>'
    with pytest.raises(ValueError, match="page 2"):
        printing.make_pdf(page(second), (LABEL,))


def test_scripts_do_not_run_and_nothing_is_fetched():
    html = page("<p id=a>kept</p><script>document.getElementById('a').textContent='ran'</script>",
                report.POLICY)
    text = read_pages(printing.make_pdf(html, (LABEL,)))[0]["text"]
    assert "kept" in text and "ran" not in text
    assert any("NOTFOUND" in option for option in printing.OPTIONS)


def test_a_browser_that_does_not_close_is_closed_once_the_pdf_is_complete(
        monkeypatch, tmp_path):
    """Edge and Chrome sometimes stay open after the PDF is written."""
    alive = tmp_path / "alive"
    (tmp_path / "slow.py").write_text(
        "import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom pdfmaker import pdf_bytes\n"
        "out = next(a for a in sys.argv if a.startswith('--print-to-pdf=')).split('=', 1)[1]\n"
        f"data = pdf_bytes(['{LABEL}'])\n"
        "with open(out, 'wb') as f:\n"
        "    f.write(data[:50]); f.flush(); time.sleep(1); f.write(data[50:])\n"
        "for _ in range(300):\n"
        f"    open({str(alive)!r}, 'a').write('x'); time.sleep(.1)\n", encoding="utf-8")
    browser = tmp_path / "browser.cmd"
    browser.write_text(f'@"{sys.executable}" "{tmp_path / "slow.py"}"'
                       f' "{Path(__file__).parent}" %*\n', encoding="utf-8")
    monkeypatch.setattr(printing, "browsers", lambda: [browser])
    started = time.monotonic()
    data = printing.make_pdf(b"x", (LABEL,))
    assert time.monotonic() - started < 15 and data.rstrip().endswith(b"%%EOF")
    size = alive.stat().st_size if alive.exists() else 0
    time.sleep(1)
    assert (alive.stat().st_size if alive.exists() else 0) == size  # it was really closed
