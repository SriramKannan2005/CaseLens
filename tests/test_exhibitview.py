"""How exhibits, their custody chain and their flags are drawn."""

import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from caselens import custodychecks, exhibits, exhibitview as view
from caselens.exhibits import Event, Exhibit, Explanation

START = datetime(2026, 12, 7, 4, 30, tzinfo=timezone.utc)  # 10:00 in India
DETAILS = dict(number="EX-1", type="phone", description="Black phone", place="Hall table",
               collected="2026-12-07 10:00", collected_by="Officer A", packaging="Bag",
               seal="S-1", zone="Asia/Kolkata")


def event(n, kind, minutes, giver, receiver="", seal="S-1", **more):
    at = None if minutes is None else START + timedelta(minutes=minutes)
    return Event(n, kind, at, giver, receiver, seal, more.pop("reason", ""), False, "Asha", START,
                 **more)


def exhibit(*events, **more):
    return Exhibit(1, {**DETAILS, **more.pop("details", {})},
                   [event(1, "collected", 0, "Officer A"), *events], **more)


def kinds(made):
    return [(r.kind, r.text) for r in view.rows(made)]


GAP = (event(2, "handed over", 60, "Officer A", "Store desk"),
       event(3, "received", 255, "Officer A", "Store desk"))
CARRIED = (event(2, "handed over", 60, "Officer A", "Lab desk", carrier="Driver D"),
           event(3, "received", 105, "Officer A", "Lab desk"))


def test_a_direct_handover_runs_from_holder_to_holder_without_a_break():
    made = exhibit(event(2, "handed over", 60, "Officer A", "Store desk"),
                   event(3, "received", 60, "Officer A", "Store desk"))
    assert custodychecks.check(made) == []
    assert kinds(made) == [
        ("holder", "Officer A"), ("event", "Collected"), ("event", "Handed over to Store desk"),
        ("holder", "Store desk"), ("event", "Received from Officer A"), ("now", "Store desk")]


def test_a_gap_is_drawn_as_a_break_with_its_duration():
    row, = [r for r in view.rows(exhibit(*GAP)) if r.kind == "break"]
    assert "3 h 15 min" in row.text and row.flag.kind == custodychecks.HOLDER
    page = view.chain_html(exhibit(*GAP))
    assert "cl-break" in page and "3 h 15 min" in page


def test_a_break_whose_length_cannot_be_known_says_so():
    made = exhibit(GAP[0], event(3, "seal checked", None, "Officer B"))
    text = " ".join(r.text for r in view.rows(made) if r.kind == "break")
    assert "length not known" in text


def test_a_named_carrier_is_drawn_between_the_holders_with_the_time_taken():
    made = exhibit(*CARRIED, transit_hours=2)
    assert custodychecks.check(made) == []
    row, = [r for r in view.rows(made) if r.kind == "carry"]
    assert "Driver D" in row.text and "45 min" in row.detail and "within the limit of 2 h" in row.detail
    assert "break" not in [r.kind for r in view.rows(made)]


def test_an_exhibit_still_on_its_way_ends_with_the_carrier():
    rows = view.rows(exhibit(CARRIED[0]))
    assert rows[-1].kind == "now" and rows[-1].text == "Driver D, on the way to Lab desk"
    assert any("No receipt is recorded" in r.detail for r in rows)


def test_a_handover_without_a_receipt_is_not_drawn_as_being_carried():
    page = view.chain_html(exhibit(GAP[0]))
    assert "No receipt recorded" in page and "cl-loose" in page and "cl-carry" not in page


def test_a_receipt_before_its_handover_is_one_step_and_not_two_moves():
    made = exhibit(event(2, "handed over", 60, "Officer A", "Store desk"),
                   event(3, "received", 45, "Officer A", "Store desk"))
    assert [t for k, t in kinds(made) if k in ("holder", "now")] == [
        "Officer A", "Store desk", "Store desk"]


@pytest.mark.parametrize("seal, kinds_", [
    ("S-1", ["holder", "event", "event", "carry", "holder", "event", "now"]),
    ("S-2", ["holder", "event", "break", "holder", "event", "holder", "event", "now"])])
def test_a_handover_typed_after_its_receipt_is_drawn_first_and_a_gap_only_if_the_seal_differs(seal, kinds_):
    made = exhibit(event(2, "received", 60, "Officer A", "Lab desk"),
                   event(3, "handed over", 60, "Officer A", "Lab desk", seal, carrier="Driver D"))
    assert [kind for kind, _ in kinds(made)] == kinds_


def test_every_entry_shows_its_seal_number_or_that_there_is_none():
    page = view.chain_html(exhibit(GAP[0], event(3, "received", 60, "Officer A", "Store desk",
                                                 seal="")))
    assert "Seal S-1" in page and "No seal number" in page


def test_corrected_entries_are_not_in_the_chain():
    made = exhibit(event(2, "seal checked", 10, "Officer A", seal="S-9"),
                   event(3, "seal checked", 10, "Officer A", corrects=2, why="Misread"))
    page = view.chain_html(made)
    assert "S-9" not in page


def test_any_record_shows_each_entry_once_and_each_gap_as_a_break():
    """Random records: the drawing must agree with the checks, whatever was entered."""
    pick = random.Random(7)
    people = ["Officer A", "Store desk", "Driver D", "Lab desk"]
    broken = 0
    for _ in range(1500):
        made = exhibit(*(event(
            n, pick.choice(exhibits.KINDS), pick.choice([None, *range(-60, 600, 30)]),
            pick.choice(people), pick.choice(people), pick.choice(["S-1", "S-2", ""]),
            carrier=pick.choice(["", "Driver D"])) for n in range(2, pick.randint(3, 9))))
        for e in made.events:  # as the entry form makes them
            object.__setattr__(e, "carrier", e.carrier if e.kind == "handed over" else "")
            if e.kind not in exhibits.TRANSFERS:
                object.__setattr__(e, "receiver", "")
        rows = view.rows(made)
        assert sorted(r.event.sequence for r in rows if r.kind == "event") == [
            e.sequence for e in made.events]
        gaps = [f for f in custodychecks.check(made) if f.kind == custodychecks.HOLDER]
        assert sorted(r.flag.events for r in rows if r.kind == "break") == sorted(
            f.events for f in gaps)
        assert rows[-1].kind == "now" and view.chain_html(made)
        broken += len(gaps)
    assert broken > 500


# Flags and cards

def test_every_kind_of_flag_says_why_it_matters_and_what_to_do():
    assert set(view.WHY) == set(view.TO_DO) == set(custodychecks.CHECKS)
    words = " ".join([*view.WHY.values(), *view.TO_DO.values()]).lower()
    for banned in ("tamper", "guilt", "blame", "fault", "suspicious", "theft", "stolen", "lied"):
        assert banned not in words


def test_a_flag_says_what_is_missing_why_and_what_to_do():
    made = exhibit(*GAP)
    flag, = custodychecks.check(made)
    page = view.flag_html(made, flag, 1)
    for part in ("What is missing", "Why it matters", "What to do", "3 h 15 min",
                 "Needs explanation", view.WHY[flag.kind], view.TO_DO[flag.kind]):
        assert part in page
    assert "cl-open" in page


def explained(made):
    flag, = custodychecks.check(made)
    made.explanations.append(Explanation(9, flag.kind, flag.events, flag.text, "Desk <closed>",
                                         "Asha", START))
    return flag


def test_an_explained_flag_stays_and_is_no_longer_amber():
    made = exhibit(*GAP)
    page = view.flag_html(made, explained(made), 1)
    assert "Explanation recorded" in page and "cl-open" not in page
    assert "Desk &lt;closed&gt;" in page and "not checked" in page and "What is missing" in page
    assert "Needs explanation" not in page


def test_a_card_has_the_icon_number_holder_and_flag_count():
    made = exhibit(*GAP)
    page = view.card_html(made)
    for part in ("cl-icon-phone", "EX-1", "Black phone", "Store desk", "1 flag", "Needs explanation"):
        assert part in page
    explained(made)
    page = view.card_html(made)
    assert "1 flag" in page and "Explanation recorded" in page and "cl-open" not in page
    assert "No flags" in view.card_html(exhibit())


def test_every_type_has_its_own_icon():
    assert set(view.ICONS) == set(exhibits.TYPES) and len(set(view.ICONS.values())) == len(exhibits.TYPES)


def test_typed_text_can_never_become_html():
    bad = "<img src=x onerror=alert(1)>\"'&\u202e"
    made = exhibit(event(2, "handed over", 60, bad, bad + "2", seal=bad, carrier=bad + "3",
                         reason=bad),
                   event(3, "received", 300, bad, bad + "4", seal=bad),
                   event(4, "opened", 301, bad, seal=bad, reason=bad),
                   details=dict(number=bad, description=bad, place=bad, packaging=bad))
    pages = [view.card_html(made), view.chain_html(made), view.facts_html(made)] + [
        view.flag_html(made, f, 1) for f in custodychecks.check(made)]
    assert len(pages) > 4
    for page in pages:
        assert "<img" not in page and "\u202e" not in page
        assert set(re.findall(r"<(\w+)", page)) <= {
            "div", "ol", "li", "span", "p", "strong", "h4", "dl", "dt", "dd"}


def test_the_style_loads_nothing_and_amber_is_only_for_what_needs_an_explanation():
    assert "@import" not in view.STYLE and "http:" not in view.STYLE
    assert view.STYLE.count("url(") == view.STYLE.count('url("data:image/svg+xml,') == len(exhibits.TYPES)
    for rule in re.findall(r"([^{}]+)\{([^}]*)\}", view.STYLE):
        if any(c in rule[1] for c in view.AMBER):
            assert "cl-open" in rule[0], rule[0]


@pytest.mark.parametrize("message, field", [
    ("exhibit number EX-1 is already used in this case", "number"),
    ("the seal number must be 1 to 128 ordinary characters", "seal"),
    ("time of the event: give a date and time, or say that it is not known", "at"),
    ("your name must be 1 to 128 ordinary characters", "by"),
    ("the carrier must be somebody other than from and to; leave it", "carrier"),
    ("the limit must be a number of hours above 0", "hours"),
    ("something else", None),
])
def test_a_message_is_put_beside_the_field_it_is_about(message, field):
    assert view.field_of(message) == field
