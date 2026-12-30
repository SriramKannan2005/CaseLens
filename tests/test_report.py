"""What the report says: complete when the checks pass, no findings when one fails.

The browser step is left out here, so these tests read the page that would be printed.
test_printing.py makes real PDFs.
"""

import dataclasses
import hashlib
import json
import re
import subprocess
from html.parser import HTMLParser

import pytest

from caselens import report, version
from caselens.contradictions import GAP, HARD, SOFT
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.evidence import read_evidence
from caselens.generate import generate_case
from caselens.importer import import_case
from caselens.review import load_review
from caselens.speed import action_text, check_speed, check_timed_speed
from ownclip import UNEVEN, write_own_case

SECTIONS = ["Summary", "Findings", "Speed results", "Timeline", "Exhibits", "Scene record",
            "Clock offsets", "Files", "Custody log", "Limits"]


class Page(HTMLParser):
    """Collects headings, text and tags, and checks that tags are closed in order."""

    def __init__(self, data):
        super().__init__()
        self.tags, self.attributes, self.headings, self.cells = [], [], [], []
        self.open, self.words = [], []
        self.feed(data.decode("utf-8"))
        assert not self.open
        self.text = "\n".join(self.words)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes += attrs
        if tag not in ("meta", "col"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        if self.open and self.open[-1] == "h2":
            self.headings.append(data)
        if self.open and self.open[-1] != "style" and data.strip():
            self.words.append(data.strip())


@pytest.fixture(autouse=True)
def unprinted(monkeypatch):
    monkeypatch.setattr(report, "make_pdf", lambda html, words: html)


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def imported(app_db, log, folder):
    import_case(app_db, log, folder, "analyst")
    return folder


def record_speed(log, folder, start, end, action=None):
    check = json.loads((folder / "case.json").read_text(encoding="utf-8"))["speed_check"]
    result = check_speed(start, end, 25, check["distance_m"], check["distance_error_m"],
                         check["claim_kmh_low"], check["claim_kmh_high"])
    digest = hashlib.sha256((folder / check["video"]).read_bytes()).hexdigest()
    log.append("analyst", action or action_text(start, end, result), check["video"], digest)


def build(app_db, log, folder):
    made = report.build_report(app_db, log, folder, "analyst")
    return made, Page(made.data)


# A report when every check passes

def test_a_passed_report_has_every_section_and_every_finding(app_db, log, imported):
    made, page = build(app_db, log, imported)
    review = load_review(app_db, log, imported)
    assert made.passed and made.recorded
    assert page.headings == SECTIONS
    assert "SIMULATED DATA" in page.text and "FILES AND CUSTODY LOG PASSED" in page.text
    assert "NOT VERIFIED" not in page.text and "CHECKS FAILED" not in page.text
    for label in (HARD, SOFT, GAP):
        wanted = sum(f.label == label for f in review.findings)
        assert wanted and page.words.count(label) == wanted
    for f in review.findings:
        if f.label != "NONE":
            assert f"{f.a.source_file} line {f.a.source_line}: " in page.text
            assert f.rule in page.text
    for event in review.events:
        assert f"{event.source_file} line {event.source_line}" in page.text
    for _, digest, _ in review.files:
        assert digest in page.text
    assert "Could help settle this. It may not, and it could point either way." in page.text
    assert "no legal or standards compliance" in page.text


def test_every_speed_attempt_is_listed_with_suggestions_when_undetermined(
        app_db, log, imported):
    truth = json.loads((imported / "answer_key.json").read_text(encoding="utf-8"))["speed"]
    record_speed(log, imported, 0, 0)
    record_speed(log, imported, truth["start_frame"], truth["end_frame"])
    made, page = build(app_db, log, imported)
    assert made.passed
    assert "2 recorded results" in page.text
    assert "SPEED UNDETERMINED f0-0" in page.text
    assert f"SPEED {truth['expected']} f{truth['start_frame']}-" in page.text
    assert "Check the two picked frames." in page.text


def test_an_own_experiment_report_is_labelled_so(app_db, log, tmp_path):
    folder = write_own_case(tmp_path / "own")
    import_case(app_db, log, folder, "analyst")
    result = check_timed_speed(2, 12, [t / 1000 for t in UNEVEN], 2.0, 0.05, 10, 60)
    digest = hashlib.sha256((folder / "clip.mov").read_bytes()).hexdigest()
    log.append("analyst", action_text(2, 12, result, own=True), "clip.mov", digest)
    made, page = build(app_db, log, folder)
    assert made.passed and "OWN EXPERIMENT DATA" in page.text
    assert "SIMULATED" not in page.text.replace("Simulated", "")
    assert "OWN SPEED SUPPORTED f2-12" in page.text and "+/- 2 frames" in page.text


# Custody

def test_the_hash_is_in_file_hash_and_the_action_is_plain(app_db, log, imported):
    before = log.entries()[-1]
    made, page = build(app_db, log, imported)
    entry = log.entries()[-1]
    assert (entry.action, entry.file_path) == ("REPORT", None)
    assert entry.file_hash == made.sha256 == hashlib.sha256(made.data).hexdigest()
    assert entry.previous_entry_hash == before.entry_hash
    assert before.entry_hash in page.text and entry.entry_hash not in page.text


def test_the_report_explains_what_the_hashes_cover(app_db, log, imported):
    _, page = build(app_db, log, imported)
    assert "covers this PDF file exactly as downloaded" in page.text
    assert "from before the REPORT entry" in page.text


def test_a_second_report_can_be_built_and_shows_the_first(app_db, log, imported):
    first, _ = build(app_db, log, imported)
    second, page = build(app_db, log, imported)
    assert second.passed and first.sha256 in page.text


def test_no_report_is_given_when_it_cannot_be_recorded(app_db, log, imported, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(log, "append", refuse)
    with pytest.raises(OSError):
        report.build_report(app_db, log, imported, "analyst")


def test_no_report_is_given_when_the_log_grew_while_it_was_built(
        app_db, log, imported, monkeypatch):
    real = report.render

    def slow(*args, **kwargs):
        log.append("someone", "OTHER")
        return real(*args, **kwargs)

    monkeypatch.setattr(report, "render", slow)
    with pytest.raises(ValueError, match="build the report again"):
        report.build_report(app_db, log, imported, "analyst")


def test_a_case_that_was_never_imported_has_no_report(app_db, log, folder):
    with pytest.raises(ValueError, match="nothing has been imported"):
        report.build_report(app_db, log, folder, "analyst")


# Failed checks

def failed(made, page):
    assert not made.passed and "CHECKS FAILED" in page.text
    assert "FILES AND CUSTODY LOG PASSED" not in page.text
    assert page.headings == ["Summary", "Files", "Custody log", "Limits"]
    for hidden in (HARD, SOFT, GAP, "Could help settle", "km/h", "Library"):
        assert hidden not in page.text
    rows = [w for w in page.words if w == "NOT VERIFIED"]
    assert len(rows) >= 8  # one for each custody entry


def test_a_changed_file_withholds_everything_that_rests_on_it(app_db, log, imported):
    path = imported / "travel_times.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    made, page = build(app_db, log, imported)
    failed(made, page)
    assert made.recorded and "travel_times.csv has changed" in page.text
    assert log.entries()[-1].file_hash == made.sha256


def test_every_printed_page_of_a_failed_report_says_so(app_db, log, imported):
    """The first table head is what browsers repeat on each page."""
    def page_head():
        return build(app_db, log, imported)[0].data.decode("utf-8").split("</thead>")[0]

    assert "CHECKS FAILED" not in page_head()
    (imported / "travel_times.csv").write_bytes(b"x")
    assert "CHECKS FAILED" in page_head()


def test_no_table_can_be_wider_than_the_page(app_db, log, imported):
    """Fixed widths that add up to the page, with long words wrapped inside their cell."""
    made, page = build(app_db, log, imported)
    text = made.data.decode("utf-8")
    assert "table-layout: fixed" in text and "overflow-wrap: anywhere" in text
    groups = re.findall(r"<colgroup>(.*?)</colgroup>", text)
    assert len(groups) == page.tags.count("table") - 1  # all but the page frame
    for group in groups:
        assert sum(map(int, re.findall(r'width="(\d+)%"', group))) == 100


def test_every_table_of_a_scene_has_widths_for_its_columns():
    for widths in (report.LISTS, report.ITEMS, report.MARKS, report.PHOTOS):
        assert sum(widths) == 100
    with pytest.raises(ValueError):  # a column was added without a width
        report._table(("a", "b"), [], (100,))


def test_the_summary_comes_first_and_counts_what_follows(app_db, log, imported):
    record_speed(log, imported, 0, 0)
    made, page = build(app_db, log, imported)
    review = load_review(app_db, log, imported)
    top = made.data.decode("utf-8").split("<h2>Findings</h2>")[0]
    assert "FILES AND CUSTODY LOG PASSED" in top and "Withheld" not in top
    assert f"<td>Events</td><td>{len(review.events)}</td>" in top
    for label in (HARD, SOFT, GAP):
        count = sum(f.label == label for f in review.findings)
        assert f"<td>{label} pairs</td><td>{count}</td>" in top
    assert "1 recorded" in top and "UNDETERMINED" in top and "No scene" in top


def test_a_damaged_log_gives_a_report_marked_not_recorded(
        app_db, log, imported, tamper_db, case_id):
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET actor = 'x' WHERE `sequence` = 1"
                       " AND case_id = %s", (case_id,))
    count = len(log.inspect()[0])
    made, page = build(app_db, log, imported)
    failed(made, page)
    assert not made.recorded and "NOT RECORDED" in page.text
    assert "DATA TYPE NOT VERIFIED" in page.text and len(log.inspect()[0]) == count


@pytest.mark.parametrize("action", [
    "SPEED SUPPORTED f0-0", "SPEED UNDETERMINED f0-99999", "SPEED something else"])
def test_a_speed_result_that_differs_is_a_failed_check_but_not_called_tampering(
        app_db, log, imported, action):
    record_speed(log, imported, 0, 0, action)
    made, page = build(app_db, log, imported)
    failed(made, page)
    assert "The file, the log or the software version may differ" in page.text
    assert "tampering" not in page.text.lower()


def test_a_speed_result_for_another_file_hash_is_a_failed_check(app_db, log, imported):
    log.append("analyst", "SPEED UNDETERMINED f0-0", "camera.avi", "0" * 64)
    made, page = build(app_db, log, imported)
    failed(made, page)


# Safety and appearance

def test_case_text_is_escaped_and_hidden_characters_are_shown(app_db, log, folder):
    path = folder / "statements.txt"
    with path.open("a", encoding="utf-8") as f:
        f.write("2027-01-04 11:00 - 11:05 | within | P77 | <script>x</script> |"
                " <img src=http://bad.example/a> & \"quoted\"\n")
    import_case(app_db, log, folder, "analyst")
    log.append("ana" + chr(0x202E) + "<b>lyst", "NOTE")
    _, page = build(app_db, log, folder)
    assert "<script>x</script>" in page.text and "<img src=http://bad.example/a>" in page.text
    assert "script" not in page.tags and "img" not in page.tags and "b" not in page.tags
    assert "ana\\u202e<b>lyst" in page.text and chr(0x202E) not in page.text


def test_the_page_loads_nothing_runs_nothing_and_has_no_colour(app_db, log, imported):
    made, page = build(app_db, log, imported)
    names = {name for name, _ in page.attributes}
    assert not names & {"src", "href", "srcset", "action", "data", "background", "style"}
    assert not any(name.startswith("on") for name in names)
    assert not set(page.tags) & {"script", "link", "iframe", "object", "embed", "form", "base"}
    policy = next(v for n, v in page.attributes if n == "content" and "default-src" in v)
    assert "default-src 'none'" in policy
    css = re.search(rb"<style>(.*?)</style>", made.data, re.S)[1].decode()
    assert "url(" not in css and "@import" not in css
    assert set(re.findall(r"#[0-9a-fA-F]{3,8}\b", css)) <= {"#000", "#fff"}
    assert not re.search(r"rgb|hsl|\b(red|green|blue|yellow|orange|gray|grey)\b", css)


@pytest.mark.parametrize("damage", [False, True])
def test_every_time_names_its_zone(app_db, log, imported, damage):
    if damage:
        (imported / "travel_times.csv").write_bytes(b"x")
    _, page = build(app_db, log, imported)
    timed = [w for w in page.words if re.search(r"\d\d:\d\d:\d\d", w)]
    assert timed and all("UTC" in w or "Asia/Kolkata" in w for w in timed)


def test_it_never_speaks_of_guilt(app_db, log, imported):
    _, page = build(app_db, log, imported)
    for word in ("guilt", "innocen", "liar", "will settle", "tamper-proof."):
        assert word not in page.text.replace("not tamper-proof.", "").lower()


# The software version

def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t",
                    *args], check=True, capture_output=True)


def test_the_commit_id_says_when_the_code_has_other_changes(tmp_path):
    git(tmp_path, "init")
    (tmp_path / "a.py").write_text("1", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "x")
    clean = report.software_version(tmp_path)
    assert re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", clean)
    (tmp_path / "a.py").write_text("2", encoding="utf-8")
    assert report.software_version(tmp_path) == f"{clean} with uncommitted changes"
    (tmp_path / "copy").mkdir()  # code that is only inside another project's repository
    assert report.software_version(tmp_path / "copy") == "unknown"


def test_the_commit_id_is_unknown_without_git(tmp_path, monkeypatch):
    assert report.software_version(tmp_path) == "unknown"

    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(version.subprocess, "run", missing)
    assert report.software_version(report.ROOT) == "unknown"


def test_the_commit_id_is_in_the_header(app_db, log, imported, monkeypatch):
    monkeypatch.setattr(report, "software_version", lambda: "unknown")
    assert "Software commit: unknown" in build(app_db, log, imported)[1].text


# Command line

def test_the_command_saves_exactly_the_recorded_bytes(
        settings, app_db, log, imported, case_id, tmp_path, capsys):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    args = [str(imported), "--case-id", case_id]
    out = tmp_path / "reports"
    assert report.main(args, on_test_db, log.anchor_path.parent, out) == 0
    saved = list(out.iterdir())
    assert len(saved) == 1 and saved[0].name.startswith(f"caselens-report-{case_id}-")
    assert saved[0].suffix == ".pdf"
    assert hashlib.sha256(saved[0].read_bytes()).hexdigest() == log.entries()[-1].file_hash
    said = capsys.readouterr().out
    assert str(saved[0]) in said and "FILES AND CUSTODY LOG PASSED" in said
    (imported / "travel_times.csv").write_bytes(b"x")
    assert report.main(args, on_test_db, log.anchor_path.parent, out) == 1
    assert "CHECKS FAILED" in capsys.readouterr().out
