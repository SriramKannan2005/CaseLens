"""Document indicators: plain words with ordinary causes, never a verdict. Made-up documents only."""

import io
import re
import zipfile
from datetime import datetime, timezone

import pytest

from caselens import documentchecks, filechecks, filesview, forensix

PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
       b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R>>endobj\n"
       b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000053 00000 n \n0000000101 00000 n \n"
       b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n146\n%%EOF\n")


def office(part="word/document.xml", **more):
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"/>')
        z.writestr(part, "<x/>")
        for name, text in more.items():
            z.writestr(name, text)
    return made.getvalue()


def old(stream):
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600) + stream.encode("utf-16-le") + bytes(100)


def html(**result):
    made = {"format": "pdf", "indicators": {}, "modules": {}, "forensix": forensix.SOURCE, **result}
    return filesview.document_html(filechecks.Entry(3, filechecks.CHECK, {"result": made}, "Asha",
                                                    datetime.now(timezone.utc)))


@pytest.mark.parametrize("data, ending", [
    (PDF, ".pdf"), (office(), ".docx"), (office("xl/workbook.xml"), ".xlsx"),
    (office("ppt/presentation.xml"), ".pptx"), (old("WordDocument"), ".doc"), (old("Workbook"), ".xls"),
    (old("PowerPoint Document"), ".ppt")])
def test_a_document_is_known_by_its_contents(data, ending):
    assert filechecks.kind_of(data) == ("document", ending)


@pytest.mark.parametrize("data", [b"PK\x03\x04broken", old("Nothing"), office("other/part.xml"), b"%PDX"])
def test_anything_else_is_refused(data):
    assert filechecks.kind_of(data) == (None, "")


def test_every_indicator_that_the_copied_code_can_raise_has_words_and_an_ordinary_cause():
    raised = set()
    for path in (forensix.FOLDER / "document_pipeline").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        raised |= set(re.findall(r'flags\.append\(\s*"([A-Z_]+)"', text))
        for table in re.findall(r"SIGNAL_STRENGTH[A-Z_]*(?:: Dict\[str, str\])? = \{(.*?)\n\}", text, re.S):
            raised |= set(re.findall(r'^\s+"([A-Z][A-Z_]{5,})":', table, re.M))
    # The picture part is switched off, and its results are dropped if it ever ran.
    raised -= {"EMBEDDED_IMAGE_TAMPERING_POSSIBLE", "EMBEDDED_IMAGE_TAMPERING_LIKELY"}
    assert len(raised) > 30
    assert raised - set(documentchecks.WORDS) == set()
    assert all(what and cause for what, cause in documentchecks.WORDS.values())


def test_no_words_judge_or_accuse():
    text = " ".join(w for pair in documentchecks.WORDS.values() for w in pair) + html(
        indicators={"m": ["PAGE_COUNT_MISMATCH"]}) + html()
    assert not re.search(r"tamper|forged|fake|fraud|suspicio|genuine|authentic|clean\b|passed|failed",
                         text, re.I)


def test_indicators_are_listed_with_their_ordinary_cause_and_an_unknown_one_is_not_hidden():
    page = html(indicators={"page_tree": ["PAGE_COUNT_MISMATCH"], "new": ["<b>NEW_ONE"]})
    what, cause = documentchecks.WORDS["PAGE_COUNT_MISMATCH"]
    assert what in page and cause in page and "&lt;b&gt;NEW_ONE" in page and documentchecks.MEANING in page


def test_no_indicator_says_nothing_about_change_and_a_part_that_did_not_run_is_named():
    page = html(modules={"fonts": "DONE", "page_tree": "FAILED", "embedded_image_analysis": "SKIPPED"})
    assert documentchecks.NONE in page and "say nothing: page tree." in page


def test_only_listed_values_are_kept_and_an_unreadable_document_gives_no_result(monkeypatch):
    monkeypatch.setattr(forensix, "run", lambda task, files: [
        {"format": "pdf", "indicators": {"a": [], "embedded_image_analysis": ["X"]}, "modules": {},
         "verdict": "x"}])
    found = documentchecks.check(PDF, ".pdf")
    assert "verdict" not in found and found["indicators"] == {"a": []}
    monkeypatch.setattr(forensix, "run", lambda task, files: [{"error": "the document could not be read"}])
    with pytest.raises(ValueError, match="could not be read"):
        documentchecks.check(PDF, ".pdf")


@pytest.mark.skipif(bool(forensix.missing()), reason="ForensiX is not set up here")
def test_a_real_run_on_a_changed_page_count_names_it():
    plain = documentchecks.check(PDF, ".pdf")
    changed = documentchecks.check(PDF.replace(b"/Count 1", b"/Count 5"), ".pdf")
    names = [n for found in (plain, changed) for flags in found["indicators"].values() for n in flags]
    assert names.count("PAGE_COUNT_MISMATCH") == 1
