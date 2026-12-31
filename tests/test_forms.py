"""Examination forms: sourced fields, the control rule, and flags that ask for an explanation."""

import html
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


@pytest.mark.parametrize("compares", [["source_hash"], ["source_hash", "nobody"]])
def test_a_match_field_must_compare_two_fields_of_its_form(tmp_path, monkeypatch, compares):
    form = json.loads((forms.FOLDER / "digital.json").read_text("utf-8"))
    next(f for f in form["fields"] if f["type"] == "match")["compares"] = compares
    (tmp_path / "digital.json").write_text(json.dumps(form), "utf-8")
    (tmp_path / "common.json").write_text((forms.FOLDER / "common.json").read_text("utf-8"), "utf-8")
    monkeypatch.setattr(forms, "FOLDER", tmp_path)
    with pytest.raises(ValueError, match="compares no two fields"):
        forms.definition("digital")


@pytest.mark.parametrize("discipline", ["toxicology", "../common", "x"])
def test_a_discipline_without_a_sourced_list_is_not_supported(typed, discipline):
    with pytest.raises(ValueError, match="not yet supported"):
        typed({"id": discipline, "values": {}})


def names_of(discipline):
    common = json.loads((forms.FOLDER / "common.json").read_text("utf-8"))["fields"]
    fields = forms.definition(discipline)["fields"]
    assert fields[:len(common)] == common
    return [f["name"] for f in fields[len(common):]]


def test_fingerprint_has_the_approved_fields_and_no_comparison_outcome():
    assert names_of("fingerprint") == ["surface", "development", "recovered", "suitability",
                                       "limitations"]


def test_the_surface_is_shown_as_based_on_a_draft_wherever_it_is_shown():
    form = forms.filled("fingerprint", {})
    label, _, source = next(x for x in forms.lines(form) if x[0].startswith("Surface"))
    assert "based on a draft standard" in label and "draft" in source


def test_digital_has_the_approved_fields_and_no_unsourced_limitations():
    assert names_of("digital") == ["make", "model", "serial", "tool", "write_blocker",
                                   "source_hash", "image_hash", "hashes", "imei", "isolation"]


def test_only_a_form_with_controls_speaks_of_controls():
    assert forms.CONTROL_RULE in forms.rules(forms.definition("dna"))
    assert forms.rules(forms.definition("fingerprint")) == []
    assert forms.rules(forms.definition("digital")) == [forms.HASH_RULE]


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


# The statement for an exhibit that is marked for DNA examination

FINGERPRINT = {"id": "fingerprint", "values": {}}


@pytest.fixture
def marked(typed, book, path):  # noqa: F811
    book.mark_dna(path.exhibit, True, "Made up", "Asha", only(book).seen)

    def enter(form=FINGERPRINT, not_dna=None, **options):
        said = {} if not_dna is None else {"not_dna": not_dna}
        return path.enter(RESULT, timed(EXAMINER, 11, exhibit=path.exhibit, text=TEXT, form=form,
                                        **said), **options)
    return enter


@pytest.mark.parametrize("form", [FINGERPRINT, {"id": "digital", "values": {}}])
@pytest.mark.parametrize("said", [None, False])
def test_another_form_on_a_dna_exhibit_is_not_released_without_the_statement(marked, path, form, said):  # noqa: F811
    marked(form, said)  # it can be recorded and reviewed
    review = approved(path)
    assert lab.NOT_SAID in html.unescape(labview.results_html(review))
    assert "Statement by" not in labview.results_html(review)
    with pytest.raises(ValueError, match="this is not a DNA result"):
        path.release()


def test_with_the_statement_it_is_released_and_shown_with_the_name(marked, path, build):  # noqa: F811
    words = f'Statement by {EXAMINER}: "This is not a DNA result". CaseLens cannot check'
    assert words in html.unescape(labview.results_html(marked(not_dna=True)))  # before the review
    approved(path)
    assert "Statement by" not in html.unescape(section(build()[0]))  # not released yet
    review = path.release()
    assert review.lab.release_of(path.now()) and not review.problems
    assert words in html.unescape(labview.results_html(review))
    assert words in html.unescape(section(build()[0]))


def test_a_correction_needs_the_statement_again(marked, path):  # noqa: F811
    marked(not_dna=True)
    approved(path)
    marked(corrects=path.now().sequence, why="Typing")
    path.review(hour=13)
    with pytest.raises(ValueError, match="this is not a DNA result"):
        path.release(hour=14)
    marked(not_dna=True, corrects=path.now().sequence, why="Stated again")
    path.review(hour=15)
    assert path.release(hour=16).lab.release_of(path.now())


def test_the_statement_is_refused_where_it_does_not_belong(marked, typed, book, path, log):  # noqa: F811
    before = len(log.entries())
    for form in (dna(), None):
        with pytest.raises(ValueError, match="only for a result with another form"):
            marked(form, True)
    with pytest.raises(ValueError, match="only for a result with another form"):
        marked(not_dna="yes")
    assert len(log.entries()) == before
    book.mark_dna(path.exhibit, False, "Made up", "Asha", only(book).seen)
    with pytest.raises(ValueError, match="only for a result with another form"):
        marked(not_dna=True)


def test_the_control_rule_is_unchanged_on_a_dna_exhibit(marked, path):  # noqa: F811
    marked(dna(positive=outcome("failed")))
    approved(path)
    with pytest.raises(ValueError) as refused:
        path.release()
    assert str(refused.value) == "result: it cannot be released yet: Positive control: failed"
    marked(dna(), corrects=path.now().sequence, why="Run again")
    path.review(hour=13)
    assert path.release(hour=14).lab.release_of(path.now())


def test_a_mark_made_after_the_approval_still_needs_the_statement(typed, book, path):  # noqa: F811
    typed(FINGERPRINT)
    approved(path)
    book.mark_dna(path.exhibit, True, "Made up", "Asha", only(book).seen)
    with pytest.raises(ValueError, match="this is not a DNA result"):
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


def digital(**values):
    return {"id": "digital", "values": values}


@pytest.mark.parametrize("values, flagged", [
    ({"hashes": "mismatch"}, "mismatch"),
    ({"hashes": "mismatch", "source_hash": "ab", "image_hash": "ab"}, "mismatch"),
    ({"hashes": "match", "source_hash": "ab", "image_hash": "cd"}, "typed are not the same"),
    ({"source_hash": "ab", "image_hash": "cd"}, "typed are not the same"),
    ({"hashes": "match", "source_hash": "AB cd", "image_hash": "abCD\n"}, None),
    ({"hashes": "match", "source_hash": "ab"}, None), ({"hashes": "match"}, None), ({}, None)])
def test_a_hash_mismatch_is_flagged_even_if_it_was_recorded_as_a_match(typed, path, values, flagged):  # noqa: F811
    page = labview.results_html(typed(digital(**values)))
    found = lab.form_flags(path.now())
    assert list(found) == (["hashes"] if flagged else [])
    assert ("Needs explanation" in page) == bool(flagged)
    if flagged:
        assert flagged in found["hashes"]


def test_a_wrong_hash_outcome_is_refused(typed):
    with pytest.raises(ValueError, match="choose a result"):
        typed(digital(hashes="fine"))


@pytest.mark.parametrize("values", [{"hashes": "mismatch"},
                                    {"hashes": "match", "source_hash": "a", "image_hash": "b"}])
def test_a_hash_mismatch_is_released_only_with_the_reviewers_written_reason(typed, path, values):  # noqa: F811
    typed(digital(**values))
    path.accept()
    path.enter(EXPLANATION, explanation(path, "hashes"))  # this does not stand in for the reason
    with pytest.raises(ValueError, match="the reason"):
        path.review()
    path.review(reason="Made-up reason to accept it")
    review = path.release()
    assert review.lab.release_of(path.now()) and lab.form_flags(path.now())
    assert "Made-up reason to accept it" in labview.results_html(review)


def test_matching_hashes_need_no_reason(typed, path):  # noqa: F811
    typed(digital(hashes="match", source_hash="ab", image_hash="ab"))
    approved(path)
    assert path.release().lab.release_of(path.now())


def test_a_correction_does_not_hide_an_earlier_mismatch(typed, path):  # noqa: F811
    typed(digital(hashes="mismatch"))
    page = labview.results_html(typed(digital(hashes="match"), corrects=path.now().sequence, why="x"))
    assert "was replaced and never released: Source and image hash: mismatch" in page


def test_a_fingerprint_result_has_no_controls_and_can_be_released(typed, path):  # noqa: F811
    page = labview.results_html(typed({"id": "fingerprint", "values": {"surface": "Glass <b>"}}))
    assert "Glass &lt;b&gt;" in page and "based on a draft standard" in page
    approved(path)
    assert path.release().lab.release_of(path.now())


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

def reported(build):
    return html.unescape(section(build()[0]))


def test_the_report_has_the_form_only_after_a_release(typed, path, build):  # noqa: F811
    typed(dna(kit="Made-up kit", method="Line one", positive=outcome("not applicable", "Told why")))
    approved(path)
    assert "Made-up kit" not in whole(build()[0]) and "Told why" not in whole(build()[0])
    path.release()
    text = reported(build)
    for words in ("DNA examination form, version", "Made-up kit", "not applicable. Reason: Told why",
                  forms.NOT_RECORDED, forms.CONTROL_RULE, "Needed fields that are not"):
        assert words in text, words
    form = path.now().data["form"]
    for label, _, source in forms.lines(form):
        assert label in text and source in text


def test_typed_form_values_stay_text_and_keep_their_lines_in_the_report(typed, path, build):  # noqa: F811
    typed(dna(observations="One <b>\n\ttwo", kit="<i>kit"))
    approved(path)
    path.release()
    page = whole(build()[0])
    assert "One &lt;b&gt;\n\ttwo" in page and "&lt;i&gt;kit" in page and "<i>" not in page


def test_a_form_flag_and_its_explanation_are_in_the_report(typed, path, build):  # noqa: F811
    typed(digital(hashes="mismatch"))
    path.accept()
    path.enter(EXPLANATION, explanation(path, "hashes", "Said before the release"))
    path.review(reason="Reviewer's own reason")
    path.release()
    path.enter(EXPLANATION, explanation(path, "hashes", "Secret later words"))
    text = reported(build)
    assert "Source and image hash: mismatch. EXPLANATION RECORDED" in text
    assert "Said before the release" in text and "Reviewer's own reason" in text
    assert forms.HASH_RULE in text and "Secret" not in text
    assert "1 explanation entered after the release is not shown" in text


def test_a_flag_without_an_explanation_says_so_in_the_report(typed, path, build):  # noqa: F811
    typed(dna(calibration_due="2026-12-07"))
    approved(path)
    path.release()
    assert "before the examination on 2026-12-08. NEEDS EXPLANATION" in reported(build)


@pytest.mark.parametrize("control", ["failed", "not recorded"])
def test_a_released_rerun_names_the_earlier_version_and_its_control(typed, path, build, control):  # noqa: F811
    typed(dna(positive=outcome(control), kit="Secret kit"), text="Secret first text")
    first = path.now().sequence
    typed(dna(), corrects=first, why="Secret why")
    approved(path)
    assert "replaced" not in reported(build)
    review = path.release()
    text = reported(build)
    line = (f"Version 1 (entry {first}) was replaced and never released. Positive control: {control}."
            " Its results are not shown.")
    assert text.count(line) == 1 and "Secret" not in whole(build()[0])
    assert f"Positive control: {control}" in html.unescape(labview.results_html(review))


@pytest.mark.parametrize("values, words", [
    ({"hashes": "mismatch"}, "Source and image hash: mismatch"),
    ({"hashes": "match", "source_hash": "5ec1", "image_hash": "5ec2"},
     "Source and image hash: match, but the two hashes typed are not the same")])
def test_a_released_correction_names_the_earlier_hash_mismatch(typed, path, build, values, words):  # noqa: F811
    typed(digital(**values), text="Secret first text")
    first = path.now().sequence
    typed(digital(hashes="match"), corrects=first, why="Secret why")
    approved(path)
    assert "replaced" not in reported(build)
    path.release()
    text = reported(build)
    assert text.count(f"Version 1 (entry {first}) was replaced and never released. {words}."
                      " Its results are not shown.") == 1
    assert not any(kept in whole(build()[0]) for kept in ("Secret", "5ec1", "5ec2"))


def test_a_released_mismatch_is_shown_itself_and_not_as_replaced(typed, path, build):  # noqa: F811
    typed(digital(hashes="mismatch"))
    path.accept()
    path.review(reason="Read twice")
    path.release()
    typed(digital(hashes="match"), corrects=path.now().sequence, why="x")
    path.review(hour=14)
    path.release(hour=15)
    text = reported(build)
    assert "was replaced and never released" not in text and "Read twice" in text


def test_a_newer_rerun_that_is_not_released_is_not_in_the_report(typed, path, build):  # noqa: F811
    typed(dna())
    approved(path)
    path.release()
    typed(dna(positive=outcome("failed")), corrects=path.now().sequence, why="Secret why")
    text = reported(build)
    assert "failed" not in text.replace(forms.CONTROL_RULE, "") and "Version 2" not in text


def test_a_rerun_names_every_earlier_version_once(typed, path, build):  # noqa: F811
    typed(dna(blank=outcome("failed")))
    typed(dna(negative=outcome("failed")), corrects=path.now().sequence, why="x")
    typed(dna(), corrects=path.now().sequence, why="x")
    approved(path)
    path.release()
    typed(dna(), corrects=path.now().sequence, why="x")
    path.review(hour=14)
    path.release(hour=15)
    text = reported(build)
    assert text.count("Version 1 (entry") == 1 and text.count("Version 2 (entry") == 1


def test_a_released_result_without_a_form_says_so(typed, path, build):  # noqa: F811
    words = "No examination form was used"
    page = labview.results_html(typed(None))
    assert words not in page  # nothing is released yet
    approved(path)
    review = path.release()
    assert labview.results_html(review).count(words) == 1 and reported(build).count(words) == 1


def test_a_released_result_with_a_form_does_not_say_that_none_was_used(typed, path, build):  # noqa: F811
    typed(FINGERPRINT)
    approved(path)
    review = path.release()
    assert "No examination form" not in labview.results_html(review) + reported(build)
    assert "based on a draft standard" in reported(build)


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
