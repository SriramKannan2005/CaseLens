"""Who confirmed that a handover arrived, and when. A missing one is shown, and is not a flag."""

import re
from datetime import datetime, timezone

import pytest

from caselens import cases, custodychecks, exhibits, exhibitview, report
from caselens.review import load_review
from test_exhibits import (add, book, folders, log, only, record, register, retire)  # noqa: F401
from test_exhibits_app import home, new_case, press, record_trip, shown, widget  # noqa: F401
from test_exhibits_app import add as add_on_screen
from test_report import Page
from test_report_exhibits import build, unprinted  # noqa: F401

AT = "2026-12-07 11:05"


@pytest.fixture
def handed(book):  # noqa: F811
    """A handover to a person, with its receipt."""
    record(book, "handed over", receiver="Officer B")
    record(book, "received", receiver="Officer B")
    return book


def last_handover(book):  # noqa: F811
    return [e for e in only(book).current() if e.kind == "handed over"][-1]


def confirm(book, by="Officer B", at=AT, handover=None, why=""):  # noqa: F811
    exhibit = only(book)
    book.confirm(exhibit.id, handover or last_handover(book).sequence, by, at, "Asha",
                 exhibit.seen, why)


def test_a_confirmation_is_a_new_entry_with_a_name_and_a_time(handed, log):  # noqa: F811
    before = log.entries()
    assert only(handed).confirmation(last_handover(handed)) is None
    confirm(handed)
    found = only(handed).confirmation(last_handover(handed))
    assert (found.by, found.actor) == ("Officer B", "Asha")
    assert found.at == datetime(2026, 12, 7, 5, 35, tzinfo=timezone.utc)
    assert log.entries()[-1].action == "EXHIBIT_CONFIRM" and log.entries()[:-1] == before


def test_a_time_that_is_not_known_is_recorded_as_not_known(handed):
    with pytest.raises(ValueError, match="time of the confirmation"):
        confirm(handed, at="")
    confirm(handed, at=None)
    assert only(handed).confirmation(last_handover(handed)).at is None


def test_a_person_confirms_for_themselves_and_a_registered_person_for_a_place(handed):
    with pytest.raises(ValueError, match="who confirmed it: Officer B"):
        confirm(handed, by="Officer A")
    record(handed, "handed over", at="2026-12-07 12:00", giver="Officer B", receiver="Lab desk")
    for wrong in ("Lab desk", "Nobody"):
        with pytest.raises(ValueError, match="who confirmed it: choose a registered person"):
            confirm(handed, by=wrong)
    confirm(handed, by="Officer A")
    assert only(handed).confirmation(last_handover(handed)).by == "Officer A"


def test_only_a_handover_that_counts_can_be_confirmed(handed):
    receipt = only(handed).events[-1].sequence
    for wrong in (receipt, 999):
        with pytest.raises(ValueError, match="handover"):
            confirm(handed, handover=wrong)


def test_a_confirmation_never_changes_a_flag(book):  # noqa: F811
    record(book, "handed over", receiver="Officer B")
    before = custodychecks.check(only(book))
    assert before  # there is no receipt
    confirm(book)
    assert custodychecks.check(only(book)) == before


def test_a_missing_confirmation_is_not_a_flag(handed):
    assert custodychecks.check(only(handed)) == []


def test_a_corrected_handover_needs_its_own_confirmation_and_the_old_one_stays(handed):
    confirm(handed)
    old = last_handover(handed)
    record(handed, "handed over", receiver="Officer B", corrects=old.sequence, why="Typing slip")
    assert only(handed).confirmation(last_handover(handed)) is None
    assert only(handed).confirmations[0].handover == old.sequence


def test_a_wrong_confirmation_is_corrected_or_taken_back_by_a_new_entry(handed):
    confirm(handed)
    first = only(handed).confirmations[0]
    with pytest.raises(ValueError, match="why this is corrected"):
        confirm(handed, at="2026-12-07 11:10")
    confirm(handed, at="2026-12-07 11:10", why="Misread the clock")
    second = only(handed).confirmation(last_handover(handed))
    assert (second.corrects, second.why) == (first.sequence, "Misread the clock")
    confirm(handed, by="", at=None, why="Entered for the wrong exhibit")
    assert only(handed).confirmation(last_handover(handed)) is None
    assert len(only(handed).confirmations) == 3
    with pytest.raises(ValueError, match="who confirmed it"):
        confirm(handed, by="", at=None, why="x")  # there is nothing left to take back
    confirm(handed)
    assert only(handed).confirmation(last_handover(handed)).by == "Officer B"


def test_a_replaced_name_is_replaced_in_confirmations_too(handed):
    record(handed, "handed over", at="2026-12-07 12:00", giver="Officer B", receiver="Lab desk")
    confirm(handed, by="Driver D")
    with pytest.raises(ValueError, match="is used in entry"):
        retire(handed, "Driver D")
    retire(handed, "Driver D", "Driver Dee")
    found = only(handed).confirmation(last_handover(handed))
    assert found.by == "Driver Dee" and found.name == "Driver D (now Driver Dee)"


def test_handovers_without_a_confirmation_are_counted(handed, app_db, log, tmp_path):  # noqa: F811
    def counted():
        return cases.unconfirmed(load_review(app_db, log, tmp_path))

    assert counted() == (1, 1)
    confirm(handed)
    assert counted() == (0, 1)
    next((tmp_path / "exhibits").rglob("*.json")).write_bytes(b"{}")
    assert counted() is None  # withheld


# On the screen and in the report

def test_the_chain_shows_the_confirmation_or_that_there_is_none(handed):
    page = exhibitview.chain_html(only(handed))
    assert "Receiver confirmation: not recorded" in page and "cl-open" not in page
    confirm(handed)
    page = exhibitview.chain_html(only(handed))
    assert "Receiver confirmation: Officer B, 2026-12-07 11:05" in page
    assert "not recorded" not in page and "signature" not in page.lower()


def verdict(made):
    return re.search(r'<p class="verdict">(.*?)</p>',
                     made.data.decode("utf-8").split("<h2>Summary</h2>")[1])[1]


def test_the_report_counts_them_beside_the_flags(build, handed):  # noqa: F811
    made, page = build()
    assert verdict(made).endswith("0 FLAGS NEED EXPLANATION."
                                  " 1 OF 1 HANDOVERS WITHOUT RECEIVER CONFIRMATION")
    top = made.data.decode("utf-8").split("<h2>Exhibits</h2>")[0]
    assert re.search(r"Exhibit flags</td>.*?</tr>\s*<tr><td>Handovers without receiver confirmation"
                     r"</td><td>1 of 1</td>", top, re.S)
    assert "Receiver confirmation: not recorded" in page.text


def test_the_report_lists_every_confirmation(build, handed):  # noqa: F811
    confirm(handed)
    confirm(handed, at="2026-12-07 11:10", why="Misread the clock")
    first, second = only(handed).confirmations
    made, page = build()
    assert "0 OF 1 HANDOVERS WITHOUT RECEIVER CONFIRMATION" in verdict(made)
    assert "2026-12-07 11:10 Asia/Kolkata" in page.text and "2026-12-07 11:05" in page.text
    assert f"corrects entry {first.sequence}: Misread the clock" in page.text
    assert "signature" not in page.text.lower()


def test_a_report_without_handovers_does_not_count_any(build, book):  # noqa: F811
    made, _ = build()
    assert "HANDOVER" not in verdict(made)


def test_a_confirmation_is_entered_on_the_screen(home):  # noqa: F811
    add_on_screen(new_case(home))
    record_trip(home, "Driver D")
    assert "Receiver confirmation: not recorded" in shown(home)
    home.selectbox(key="confirm_which").select_index(0).run()
    who = widget(home.selectbox, "confirm_by")
    assert who.value is None and "Lab desk" not in who.options  # nobody is chosen for the user
    press(home, "exhibit_confirm")
    assert "Not recorded" in shown(home) and "EXHIBIT_CONFIRM" not in shown(home)
    widget(home.selectbox, "confirm_by").set_value("Officer A")
    widget(home.datetime_input, "confirm_at").set_value(datetime(2026, 12, 7, 13, 35))
    press(home, "exhibit_confirm")
    text = shown(home)
    assert not home.error and "Receiver confirmation: Officer A, 2026-12-07 13:35" in text
    assert "EXHIBIT_CONFIRM" in text and "not proof" in text
