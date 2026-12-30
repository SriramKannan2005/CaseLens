"""Examination forms: sourced fields, the control rule, and flags that ask for an explanation."""

import json

import pytest

from caselens import exhibits, forms, lab, labview
from caselens.lab import EXPLANATION, RESULT
from caselens.review import load_review
from test_exhibits import add, book, folders, log, only  # noqa: F401
from test_lab_report import section, whole
from test_lab_results import EXAMINER, REVIEWER, TEXT, desk, path, timed  # noqa: F401
from test_report_exhibits import build, unprinted  # noqa: F401

CONTROLS = ("blank", "positive", "negative")
SAID = {"blank": "Extraction blank (reagent blank)", "positive": "Positive control",
        "negative": "Negative control"}


def outcome(what, reason=""):
    return {"outcome": what, "reason": reason}


def dna(**changes):
    return {"id": "dna", "values": {**{c: outcome("passed") for c in CONTROLS}, **changes}}


@pytest.fixture
def typed(desk, book):  # noqa: F811
    def enter(form, text=TEXT, **options):
        return desk(RESULT, timed(EXAMINER, 11, exhibit=only(book).id, text=text, form=form), **options)
    return enter


def approved(path):  # noqa: F811
    path.accept()
    return path.review()


# The data files

@pytest.mark.parametrize("discipline", forms.supported())
def test_every_field_has_a_published_source(discipline):
    form = forms.definition(discipline)
    for f in form["fields"]:
        source = form["sources"][f["source"]]
        assert source["title"] and source["url"].startswith("https://") and "page" in f["where"]


def test_dna_has_the_approved_fields_and_no_unsourced_limitations():
    names = {f["name"] for f in forms.definition("dna")["fields"]}
    assert names == {"method", "instrument", "instrument_id", "calibrated", "calibration_due",
                     "observations", "sample", "extraction", "blank", "quantity", "kit", "run",
                     "positive", "negative", "profile"}


@pytest.mark.parametrize("change", [{"source": "nobody"}, {"where": ""}, {"type": "score"},
                                    {"name": "method"}])
def test_a_form_with_a_bad_or_unsourced_field_is_not_loaded(tmp_path, monkeypatch, change):
    form = json.loads((forms.FOLDER / "dna.json").read_text("utf-8"))
    form["fields"][0].update(change)
    (tmp_path / "dna.json").write_text(json.dumps(form), "utf-8")
    (tmp_path / "common.json").write_text((forms.FOLDER / "common.json").read_text("utf-8"), "utf-8")
    monkeypatch.setattr(forms, "FOLDER", tmp_path)
    with pytest.raises(ValueError, match="form dna"):
        forms.definition("dna")


@pytest.mark.parametrize("discipline", ["toxicology", "../common", "x"])
def test_a_discipline_without_a_sourced_list_is_not_supported(typed, discipline):
    with pytest.raises(ValueError, match="not yet supported"):
        typed({"id": discipline, "values": {}})


# What is kept

def test_what_is_left_out_reads_not_recorded_and_can_still_be_recorded(typed, path):  # noqa: F811
    review = typed({"id": "dna", "values": {}})
    assert not review.problems
    said = {label: value for label, value, _ in forms.lines(path.now().data["form"])}
    assert len(said) == 15 and set(said.values()) == {"not recorded"}
    assert "Needed fields that are not recorded: 14" in labview.results_html(review)


def test_a_result_keeps_the_definition_it_was_made_with(typed, path, monkeypatch, tmp_path):  # noqa: F811
    typed(dna(kit="Example kit"))
    monkeypatch.setattr(forms, "FOLDER", tmp_path)  # the data files are gone
    page = labview.results_html(path.enter(lab.NOTE, timed(EXAMINER, 10, exhibit=path.exhibit, text="x")))
    assert "Example kit" in page and "DNA examination form, version 1" in page


def test_typed_values_never_become_html(typed):
    page = labview.results_html(typed(dna(kit="<b>kit</b>", observations="<i>a</i>\n  b")))
    assert "&lt;b&gt;kit" in page and "<b>kit" not in page and "&lt;i&gt;a&lt;/i&gt;\n  b" in page


@pytest.mark.parametrize("values, message", [
    ({"kit": "a\u202eb"}, "Typing test kit"), ({"calibrated": "7 May"}, "Calibration date"),
    ({"blank": outcome("fine")}, "choose a result"), ({"score": "9"}, "no such field"),
    ({"blank": outcome("not applicable", "  ")}, "reason why it is not applicable"),
    ({"blank": outcome("failed", "why")}, "a reason is only for")])
def test_a_wrong_value_is_refused_and_nothing_is_saved(typed, log, values, message):  # noqa: F811
    before = len(log.entries())
    with pytest.raises(ValueError, match=message):
        typed(dna(**values))
    assert len(log.entries()) == before


# The control rule

@pytest.mark.parametrize("control", CONTROLS)
@pytest.mark.parametrize("what", ["failed", "not recorded"])
def test_each_control_that_failed_or_is_missing_stops_the_release(typed, path, control, what):  # noqa: F811
    typed(dna(**{control: outcome(what)}))
    review = approved(path)  # it can be recorded and reviewed
    assert f"{SAID[control]}: {what}" in labview.results_html(review)
    with pytest.raises(ValueError) as refused:
        path.release()
    assert str(refused.value) == f"result: it cannot be released yet: {SAID[control]}: {what}"


def test_all_controls_passed_can_be_released(typed, path):  # noqa: F811
    typed(dna())
    approved(path)
    assert path.release().lab.release_of(path.now())


def test_not_applicable_with_a_reason_does_not_block_and_the_reviewer_sees_it(typed, path):  # noqa: F811
    typed(dna(negative=outcome("not applicable", "Made-up reason")))
    review = approved(path)
    assert "not applicable. Reason: Made-up reason" in labview.results_html(review)
    assert path.release().lab.release_of(path.now())


def test_a_rerun_is_a_new_version_and_the_failed_run_stays_in_view(typed, path):  # noqa: F811
    typed(dna(positive=outcome("failed")))
    approved(path)
    review = typed(dna(), corrects=path.now().sequence, why="Run again")
    assert "Positive control: failed" in labview.results_html(review)
    assert "was replaced and never released" in labview.results_html(review)
    assert "failed" in labview.history_html(review)
    with pytest.raises(ValueError, match="no approval"):  # it needs its own review
        path.release()
    path.review(hour=13)
    assert path.release(hour=14).lab.release_of(path.now())


@pytest.mark.parametrize("form", [None, {"id": "fingerprint", "values": {}}])
def test_a_correction_cannot_drop_the_form_and_its_controls(typed, path, form):  # noqa: F811
    typed(dna(positive=outcome("failed")))
    with pytest.raises(ValueError, match="keeps the examination form"):
        typed(form, corrects=path.now().sequence, why="x")


def test_a_result_without_a_form_is_not_released_for_a_dna_exhibit(typed, book, path):  # noqa: F811
    typed(None)
    review = approved(path)
    assert lab.blocked(review.lab, review.exhibits, path.now()) == []
    book.mark_dna(path.exhibit, True, "Made up", "Asha", only(book).seen)
    with pytest.raises(ValueError, match="no examination form"):
        path.release()


# Flags

@pytest.mark.parametrize("due, late", [("2026-12-07", True), ("2026-12-08", False),
                                       ("2026-12-09", False), ("", False)])
def test_overdue_calibration_is_a_flag_and_does_not_block(typed, path, due, late):  # noqa: F811
    typed(dna(calibration_due=due))  # examined on 8 December
    review = approved(path)
    assert bool(lab.form_flags(path.now())) == late
    page = labview.results_html(review)
    assert ("Needs explanation" in page) == late
    assert ("Calibration due date was not checked: it is not recorded" in page) == (not due)
    assert path.release().lab.release_of(path.now())


def test_a_due_date_is_not_checked_without_the_time_of_the_examination(desk, path):  # noqa: F811
    review = desk(RESULT, {**timed(EXAMINER, 11, exhibit=path.exhibit, text=TEXT,
                                   form=dna(calibration_due="2020-01-01")), "at": None})
    assert not lab.form_flags(path.now())
    assert "the time of the examination is not known" in labview.results_html(review)


def explanation(path, flag="positive", text="Made-up explanation"):  # noqa: F811
    return timed(EXAMINER, 12, result=path.now().sequence, flag=flag, text=text)


def test_an_explanation_never_clears_a_flag_or_opens_the_release(typed, path):  # noqa: F811
    typed(dna(positive=outcome("failed")))
    approved(path)
    review = path.enter(EXPLANATION, explanation(path))
    page = labview.results_html(review)
    assert "Positive control: failed. Explanation recorded" in page and "Made-up explanation" in page
    assert "Needs explanation" not in page and lab.form_flags(path.now())
    with pytest.raises(ValueError, match="Positive control: failed"):
        path.release()
    old = review.lab.current(EXPLANATION)[0]
    path.enter(EXPLANATION, explanation(path, text="Better"), corrects=old.sequence, why="Typing")
    with pytest.raises(ValueError, match="same flag"):
        path.enter(EXPLANATION, explanation(path, "negative"), corrects=old.sequence + 1, why="x")


def test_an_explanation_names_a_flag_that_is_there(typed, path):  # noqa: F811
    typed(dna())
    with pytest.raises(ValueError, match="flag: choose"):
        path.enter(EXPLANATION, explanation(path))


# The report

def test_the_report_has_no_form_values_before_a_release_and_says_so_after(typed, path, build):  # noqa: F811
    typed(dna(kit="Secret kit", positive=outcome("not applicable", "Secret reason")))
    approved(path)
    assert "Secret" not in whole(build()[0])
    path.release()
    made = build()[0]
    assert "examination form, which this report does not show yet" in section(made)


# Exhibits

def test_a_new_type_can_be_taken_from_another_exhibit(book, app_db, log, tmp_path, build):  # noqa: F811
    parent = only(book)
    assert parent.taken_from == "" and parent.details["taken_from"] is None
    add(book, app_db, log, tmp_path, number="EX-2", type="print lift", taken_from=parent.id)
    lift = book.read().exhibits[1]
    assert lift.taken_from == "EX-1" and [e.kind for e in lift.events] == [exhibits.COLLECTED]
    assert "Taken from: exhibit EX-1" in whole(build()[0])
    with pytest.raises(ValueError, match="cannot come from itself"):  # through EX-2
        book.correct(parent.id, {**parent.details, "taken_from": lift.id}, "Asha", "x", parent.seen)
    with pytest.raises(ValueError, match="cannot come from itself"):
        book.correct(lift.id, {**lift.details, "taken_from": lift.id}, "Asha", "x", lift.seen)
    with pytest.raises(ValueError, match="from this case"):
        add(book, app_db, log, tmp_path, number="EX-3", taken_from=999)


def test_an_exhibit_kept_before_there_was_a_link_still_reads(monkeypatch, app_db, log, tmp_path):  # noqa: F811
    from test_exhibits import register
    real = exhibits._details
    made = exhibits.Exhibits(log)
    register(made, app_db, log, tmp_path)
    monkeypatch.setattr(made, "_parent", lambda *_: None)
    monkeypatch.setattr(exhibits, "_details",
                        lambda g: {k: v for k, v in real(g).items() if k != "taken_from"})
    add(made, app_db, log, tmp_path)
    assert only(made).taken_from == "" and not load_review(app_db, log, tmp_path).problems
