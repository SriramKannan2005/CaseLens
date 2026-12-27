"""Read the text of a PDF, page by page. This is the only use made of pypdf.

A PDF is untrusted input, so it is read in a second Python process: a crash or a
hang ends that process only. That protects against accidents. It is not a sandbox.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 100_000_000
MAX_PAGES = 2000
MAX_CHARS = 20_000_000
MAX_LABEL = 50  # a longer printed page number is ignored
MAX_OUTPUT = 250_000_000  # bytes of JSON; one character can take 12
TIMEOUT = 100  # seconds
TOO_LARGE = "this PDF is too large for the knowledge base"
UNREADABLE = "this is not a PDF that can be read (it may be damaged or need a password)"
STOPPED = "reading this PDF stopped or took too long, so it was refused"
READER = [sys.executable, "-m", "caselens.pdftext"]
ROOT = Path(__file__).resolve().parent.parent
REFUSED = 3  # the reader's exit code when it prints a reason


def read_pages(data):
    """Return one {"label", "text"} for each page, in order.

    The label is the page number printed in the PDF's own numbering. It can differ
    from the page's position, which is what CaseLens cites.
    """
    if len(data) > MAX_BYTES:
        raise ValueError(TOO_LARGE)
    with tempfile.TemporaryDirectory() as folder:
        source, output = os.path.join(folder, "in.pdf"), os.path.join(folder, "pages.json")
        Path(source).write_bytes(data)
        try:
            done = subprocess.run(READER + [source, output, str(MAX_PAGES), str(MAX_CHARS)],
                                  cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ValueError(STOPPED) from None
        if done.returncode == REFUSED:
            raise ValueError(done.stdout.strip())
        if done.returncode != 0:
            raise ValueError(STOPPED)
        if os.path.getsize(output) > MAX_OUTPUT:
            raise ValueError(TOO_LARGE)
        return json.loads(Path(output).read_text(encoding="utf-8"))


def _extract(source, max_pages, max_chars):
    """Runs in the second process."""
    from pypdf import PdfReader
    from pypdf._page_labels import index2label

    def clean(text):  # half characters cannot be stored as UTF-8
        return text.encode("utf-8", "replace").decode("utf-8")

    try:
        reader = PdfReader(source)
        if reader.is_encrypted:
            raise ValueError(UNREADABLE)
        count = len(reader.pages)
    except Exception:  # pypdf raises many kinds of error for a bad file
        raise ValueError(UNREADABLE) from None
    if count == 0:
        raise ValueError(UNREADABLE)
    if count > max_pages:
        raise ValueError(TOO_LARGE)

    def printed(number):
        """One label at a time: a file can give every page a huge one."""
        try:
            label = clean(index2label(reader, number - 1))
        except Exception:  # the numbering is optional, so a bad one is ignored
            return str(number)
        return label if len(label) <= MAX_LABEL else str(number)

    pages, size = [], 0
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = clean(page.extract_text())
        except Exception:
            raise ValueError(f"page {number} of this PDF cannot be read") from None
        size += len(text)
        if size > max_chars:
            raise ValueError(TOO_LARGE)
        pages.append({"label": printed(number), "text": text})
    return pages


if __name__ == "__main__":
    try:
        found = _extract(sys.argv[1], int(sys.argv[3]), int(sys.argv[4]))
    except ValueError as error:
        print(error)
        raise SystemExit(REFUSED)
    Path(sys.argv[2]).write_text(json.dumps(found), encoding="utf-8")
