"""Turn a finished HTML report into a PDF with the Edge or Chrome on this computer.

The browser runs without a window, with an empty profile of its own, and cannot
look up any address. The page itself forbids scripts (report.POLICY). The PDF is read back before it is used: every page must show
the words that have to be on every page.
"""

import os
import subprocess
import tempfile
import time
from pathlib import Path

from caselens.pdftext import read_pages

TIMEOUT = 60  # seconds, for each browser
INSTALLED = (("Microsoft", "Edge", "Application", "msedge.exe"),
             ("Google", "Chrome", "Application", "chrome.exe"))
NO_BROWSER = ("the PDF is made with Microsoft Edge or Google Chrome, and neither was found on"
              " this computer. Install one of them, then build the report again")
FAILED = ("the browser on this computer could not make the PDF. Build the report again; if this"
          " goes on, update or repair Microsoft Edge or Google Chrome")
OPTIONS = ("--headless=new", "--no-pdf-header-footer", "--no-first-run",
           "--no-default-browser-check", "--disable-extensions", "--disable-sync",
           "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND")


def browsers():
    """The installed browsers, Edge first, from their usual folders only."""
    roots = [os.environ.get(name) for name in
             ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    places = [Path(root, *parts) for parts in INSTALLED for root in roots if root]
    return [place for place in places if place.is_file()]


def _close(browser):
    """End the browser started here, with the processes it started. No other browser."""
    if browser.poll() is None:
        subprocess.run([str(Path(os.environ["SystemRoot"], "System32", "taskkill.exe")),
                        "/PID", str(browser.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        browser.kill()
        browser.wait()


def _finished(output):
    """The PDF's bytes once all of it is written, otherwise None."""
    try:
        data = output.read_bytes()
    except OSError:  # not there yet, or still being written
        return None
    return data if data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF") else None


def _print(program, html):
    """The PDF's bytes, or None if this browser did not make one.

    Edge and Chrome sometimes stay open after printing, so the end of the PDF is
    what is waited for, not the end of the browser.
    """
    # A browser can hold its profile for a moment after it ends.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source, output = Path(folder, "report.html"), Path(folder, "report.pdf")
        source.write_bytes(html)
        try:
            browser = subprocess.Popen(
                [str(program), *OPTIONS, f"--user-data-dir={Path(folder, 'profile')}",
                 f"--print-to-pdf={output}", source.as_uri()], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return None
        try:
            limit = time.monotonic() + TIMEOUT
            while time.monotonic() < limit:
                ended = browser.poll() is not None  # asked first, so a last write is not missed
                data = _finished(output)
                if data or ended:
                    return data
                time.sleep(0.1)
            return None
        finally:
            _close(browser)


def make_pdf(html, words):
    """Return the PDF. words: what every page must show, or the PDF is refused."""
    found = browsers()
    if not found:
        raise ValueError(NO_BROWSER)
    data = next(filter(None, (_print(program, html) for program in found)), None)
    if data is None:
        raise ValueError(FAILED)
    for number, page in enumerate(read_pages(data), start=1):
        text = "".join(page["text"].split())
        for wanted in words:
            if "".join(wanted.split()) not in text:
                raise ValueError(f"page {number} of the PDF does not show '{wanted}', so the PDF"
                                 " was refused")
    return data
