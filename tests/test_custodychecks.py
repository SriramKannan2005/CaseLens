"""Every custody check, with a faulty and a clean example. No database is needed."""

from datetime import datetime, timedelta, timezone

import pytest

from caselens import custodychecks as cc
from caselens.exhibits import (COLLECTED, DISPOSED, HANDED_OVER, HELD, KINDS, MISTAKE, OPENED, RECEIVED,
                               RESEALED, RETURNED, SEAL_CHECKED, SEALED, Event, Exhibit,
                               Mark)

START = datetime(2026, 12, 7, 4, 30, tzinfo=timezone.utc)  # 10:00 in India
A, B, LAB = "Officer A", "Officer B", "Lab desk"


def exhibit(*steps, limit=None, transit=None, seal="S1"):
    """steps: (hours after collection, kind, from, to, seal[, changes]). Entry 1 is the collection."""
    made = Exhibit(1, dict(number="EX-1", type="phone", zone="Asia/Kolkata"), limit_hours=limit,
                   transit_hours=transit)
    rows = [(0, COLLECTED, A, "", seal), *steps]
    for sequence, (hours, kind, giver, receiver, number, *changes) in enumerate(rows, start=1):
        made.events.append(Event(**{**dict(
            sequence=sequence, kind=kind,
            at=None if hours is None else START + timedelta(hours=hours), giver=giver,
            receiver=receiver, seal=number, reason="", at_lab=False, actor="Asha",
            entered=START), **(changes[0] if changes else {})}))
    return made


CLEAN = [
    (1, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, B, "S1"),
    (3, HANDED_OVER, B, LAB, "S1"), (3, RECEIVED, B, LAB, "S1", {"at_lab": True}),
    (4, SEAL_CHECKED, LAB, "", "S1"), (5, OPENED, LAB, "", "S1"), (6, RESEALED, LAB, "", "S2"),
    (7, HANDED_OVER, LAB, A, "S2"), (7, RECEIVED, LAB, A, "S2"), (8, RETURNED, A, "Owner", "S2")]


def flags(*steps, **options):
    return [(f.kind, f.events) for f in cc.check(exhibit(*steps, **options))]


def test_a_complete_record_has_no_flags():
    assert flags(*CLEAN, limit=24) == []
    assert flags() == []  # only just collected
    assert flags((1, SEALED, A, "", "S1"), (2, DISPOSED, A, "", "S1"), seal="") == []


# Time with no recorded holder

def test_time_between_a_handover_and_its_receipt_has_no_holder():
    made, = cc.check(exhibit((1, HANDED_OVER, A, B, "S1"), (2.5, RECEIVED, A, B, "S1")))
    assert (made.kind, made.events) == (cc.HOLDER, (2, 3))
    assert "1 h 30 min" in made.text and "2026-12-07 11:00:00 Asia/Kolkata" in made.text
    assert flags((1, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, B, "S1")) == []


def test_an_exhibit_that_changes_hands_without_a_handover_is_flagged():
    assert flags((1, SEAL_CHECKED, B, "", "S1")) == [(cc.HOLDER, (1, 2))]
    assert flags((1, HANDED_OVER, B, LAB, "S1"), (1, RECEIVED, B, LAB, "S1")) == [
        (cc.HOLDER, (1, 2))]
    assert flags((1, SEAL_CHECKED, " officer  a", "", "S1")) == []  # the same name


def test_an_event_during_a_handover_has_no_holder():
    assert (cc.HOLDER, (2, 3)) in flags(
        (1, HANDED_OVER, A, B, "S1"), (2, SEAL_CHECKED, B, "", "S1"), (3, RECEIVED, A, B, "S1"))


# Transit with a named carrier

D = {"carrier": "Driver D"}


def trip(hours=2, sent="S1", got="S1", to=LAB, by=A, **handover):
    """A handover to the lab with a carrier, and a receipt some hours later."""
    return [(1, HANDED_OVER, A, LAB, sent, {**D, **handover}), (1 + hours, RECEIVED, by, to, got)]


def test_normal_transit_within_the_limit_is_not_flagged():
    assert flags(*trip(), transit=2) == []  # exactly on the limit
    assert flags(*trip(by="Driver D"), transit=2) == []  # received from the carrier's hands
    note, = cc.transit_notes(exhibit(*trip(), transit=2))
    assert "Driver D" in note and "2 h" in note and "within the limit" in note


def test_without_a_limit_the_transit_time_is_shown_and_not_flagged():
    assert flags(*trip(hours=50)) == []
    note, = cc.transit_notes(exhibit(*trip(hours=50)))
    assert "2 d 2 h" in note and "No transit limit is set" in note


def test_transit_over_the_limit_is_flagged():
    assert flags(*trip(hours=2.5), transit=2) == [(cc.TRANSIT, (2, 3))]
    made, = cc.check(exhibit(*trip(hours=2.5), transit=2))
    assert "2 h 30 min" in made.text and "limit set for this exhibit is 2 h" in made.text


def test_without_a_carrier_the_time_is_still_flagged():
    assert flags(*trip(carrier=""), transit=2) == [(cc.HOLDER, (2, 3))]
    assert cc.transit_notes(exhibit(*trip(carrier=""))) == []


@pytest.mark.parametrize("limit", [None, 24])
def test_transit_is_flagged_if_somebody_else_gives_the_receipt(limit):
    assert flags(*trip(to=B), transit=limit) == [(cc.TRANSIT, (2, 3)), (cc.RECEIPT, (2, 3))]


@pytest.mark.parametrize("limit", [None, 24])
@pytest.mark.parametrize("sent, got", [("S1", "S7"), ("S1", ""), ("", "S1"), ("S7", "S7")])
def test_transit_is_flagged_if_the_seal_does_not_match(limit, sent, got):
    assert {k for k, _ in flags(*trip(sent=sent, got=got), transit=limit)} == {
        cc.TRANSIT, cc.SEAL}


def test_transit_is_flagged_if_the_seal_was_changed_on_the_way():
    steps = trip(hours=4, got="S2")
    steps[1:1] = [(2, OPENED, "Driver D", "", "S1"), (3, RESEALED, "Driver D", "", "S2")]
    assert flags(*steps, transit=24) == [(cc.TRANSIT, (2, 5))]


def test_a_named_carrier_without_a_receipt_is_flagged():
    assert flags((1, HANDED_OVER, A, LAB, "S1", D), transit=24) == [(cc.RECEIPT, (2,))]


def test_only_the_carrier_has_it_on_the_way():
    def check_by(who):
        steps = trip()
        return flags(steps[0], (2, SEAL_CHECKED, who, "", "S1"), steps[1], transit=24)
    assert check_by("Driver D") == []
    assert check_by(B) == [(cc.HOLDER, (2, 3))]


def test_an_unknown_time_in_transit_is_not_guessed():
    steps = [trip()[0], (None, RECEIVED, A, LAB, "S1")]
    assert flags(*steps, transit=2) == [(cc.UNTIMED, (3,))]
    note, = cc.transit_notes(exhibit(*steps, transit=2))
    assert "cannot be worked out" in note


def test_a_receipt_from_the_carrier_goes_to_the_carriers_own_handover_first():
    assert flags(trip()[0], (2, HANDED_OVER, "Driver D", LAB, "S1"),
                 (2, RECEIVED, "Driver D", LAB, "S1")) == [(cc.RECEIPT, (2,))]


# Seals

@pytest.mark.parametrize("kind", [SEAL_CHECKED, OPENED])
def test_a_missing_or_different_seal_number_is_flagged(kind):
    assert flags((1, kind, A, "", "")) == [(cc.SEAL, (2,))]
    assert flags((1, kind, A, "", "S7")) == [(cc.SEAL, (1, 2))]
    assert flags((1, kind, A, "", " s1")) == []  # spaces and capitals do not matter


def test_seals_are_compared_at_each_handover():
    assert flags((1, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, B, "S9")) == [(cc.SEAL, (1, 3))]
    assert flags((1, HANDED_OVER, A, B, ""), (1, RECEIVED, A, B, "S1")) == [(cc.SEAL, (2,))]


def test_the_new_seal_counts_after_resealing():
    opened = (1, OPENED, A, "", "S1")
    assert flags(opened, (2, RESEALED, A, "", "S2"), (3, SEAL_CHECKED, A, "", "S2")) == []
    assert flags(opened, (2, RESEALED, A, "", "S2"), (3, SEAL_CHECKED, A, "", "S1")) == [
        (cc.SEAL, (3, 4))]
    assert flags(opened, (2, RESEALED, A, "", "")) == [(cc.SEAL, (3,))]


def test_an_unsealed_exhibit_that_changes_hands_is_flagged():
    move = [(2, HANDED_OVER, A, B, ""), (2, RECEIVED, A, B, "")]
    assert flags(*move, seal="") == [(cc.SEAL, (2,)), (cc.SEAL, (3,))]
    assert flags((1, OPENED, A, "", "S1"), (2, HANDED_OVER, A, B, "S5"),
                 (2, RECEIVED, A, B, "S5")) == [(cc.SEAL, (2, 3)), (cc.SEAL, (2, 4))]


# Handover and receipt

def test_a_handover_without_a_receipt_is_flagged():
    assert flags((1, HANDED_OVER, A, B, "S1")) == [(cc.RECEIPT, (2,))]
    assert flags((1, HANDED_OVER, A, B, "S1"), (2, HANDED_OVER, B, LAB, "S1"),
                 (2, RECEIVED, B, LAB, "S1")) == [(cc.HOLDER, (2, 3)), (cc.RECEIPT, (2,))]


def test_a_receipt_without_a_handover_is_flagged():
    assert flags((1, RECEIVED, A, B, "S1")) == [(cc.RECEIPT, (2,))]


def test_a_receipt_with_other_names_is_flagged_with_both_entries():
    assert flags((1, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, LAB, "S1")) == [
        (cc.RECEIPT, (2, 3))]


def test_the_same_trip_twice_is_matched_trip_by_trip():
    there, back = ("S1",), ("S1",)
    trips = [(1, HANDED_OVER, A, B, *there), (2, HANDED_OVER, B, A, *back),
             (2, RECEIVED, B, A, *back), (3, HANDED_OVER, A, B, *there),
             (3, RECEIVED, A, B, *there)]
    assert [f for f in flags(*trips) if f[0] == cc.RECEIPT] == [(cc.RECEIPT, (2,))]
    assert flags((1, RECEIVED, A, B, "S1"), *trips[1:])[0] == (cc.RECEIPT, (2,))


# Order

def test_events_out_of_order_are_flagged():
    assert flags((-1, SEAL_CHECKED, A, "", "S1")) == [(cc.ORDER, (1, 2))]
    assert flags((2, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, B, "S1")) == [(cc.ORDER, (2, 3))]
    assert flags((1, RETURNED, A, "Owner", "S1"), (2, SEAL_CHECKED, "Owner", "", "S1")) == [
        (cc.ORDER, (2, 3))]


def test_opening_and_sealing_must_alternate():
    assert flags((1, OPENED, A, "", "S1"), seal="") == [(cc.ORDER, (2,))]
    assert flags((1, RESEALED, A, "", "S2")) == [(cc.ORDER, (1, 2))]
    assert flags((1, RESEALED, A, "", "S2"), seal="") == [(cc.ORDER, (2,))]
    assert flags((1, OPENED, A, "", "S1"), (2, RESEALED, A, "", "S2")) == []


# A handover entered after its receipt, with the same time

def entered_after(giver=A, to=B, sent="S1", got="S1", by=A, hours=1, receipt_at=1, **handover):
    """Two entries in the order they were typed: the receipt, and then its handover."""
    return [(receipt_at, RECEIVED, by, to, got), (hours, HANDED_OVER, giver, B, sent, handover)]


def test_a_handover_entered_after_its_receipt_with_the_same_time_is_not_flagged():
    assert flags(*entered_after()) == []
    assert flags(*entered_after(sent=" s1", by="officer  a")) == []  # the same seal and name, typed differently
    assert flags(*entered_after(**D), transit=1) == []
    after = (2, SEAL_CHECKED, B, "", "S1")
    assert flags(*entered_after(), after) == [] and cc.holder_now(exhibit(*entered_after())) == B
    assert cc.holder_now(exhibit(*entered_after(**D))) == B  # not still on the way
    assert cc.in_order(exhibit(*entered_after()).current())[1].kind == HANDED_OVER
    assert flags((1, RECEIVED, A, B, "S1"), (1, HANDED_OVER, A, B, "S1"),
                 (3, RECEIVED, B, LAB, "S1"), (3, HANDED_OVER, B, LAB, "S1")) == []  # twice


@pytest.mark.parametrize("change", [
    dict(hours=1.01), dict(hours=.99), dict(hours=None), dict(receipt_at=None), dict(hours=None, receipt_at=None),
    dict(to=LAB), dict(by=LAB), dict(giver=LAB), dict(giver=LAB, by=LAB), dict(by="Driver D", **D),
    dict(sent="S7"), dict(got="S7"), dict(sent=""), dict(got=""), dict(sent="", got=""), dict(sent="S7", got="S7")],
    ids=str)
def test_any_other_handover_entered_after_its_receipt_is_still_flagged(change):
    assert flags(*entered_after(**change))


@pytest.mark.parametrize("change", [dict(sent="S7"), dict(got="S7"), dict(sent="", got=""), dict(by="Driver D", **D)],
                         ids=str)
def test_the_holder_is_still_flagged_if_the_seal_or_the_giver_differs(change):
    assert cc.HOLDER in {kind for kind, _ in flags(*entered_after(**change))}


def test_an_entry_between_the_two_keeps_the_flag():
    receipt, handover = entered_after()
    assert cc.HOLDER in {k for k, _ in flags(receipt, (1, SEAL_CHECKED, B, "", "S1"), handover)}
    assert cc.HOLDER in {k for k, _ in flags(receipt, (None, SEAL_CHECKED, B, "", "S1"), handover)}


def test_a_receipt_that_belongs_to_an_earlier_handover_is_not_used_for_another():
    first = (0.5, HANDED_OVER, A, B, "S1")
    alone = flags(first, entered_after()[0])
    assert alone == [(cc.HOLDER, (2, 3))]
    both = flags(first, *entered_after())
    assert (cc.HOLDER, (2, 3)) in both and (cc.RECEIPT, (4,)) in both


def test_events_entered_late_but_timed_in_order_are_not_flagged():
    assert flags((3, HANDED_OVER, B, LAB, "S1"), (3, RECEIVED, B, LAB, "S1"),
                 (1, HANDED_OVER, A, B, "S1"), (1, RECEIVED, A, B, "S1")) == []


# The lab limit

def test_late_arrival_is_flagged_only_against_a_limit_the_user_set():
    trip = [(30, HANDED_OVER, A, LAB, "S1"), (30, RECEIVED, A, LAB, "S1", {"at_lab": True})]
    assert flags(*trip) == []
    assert flags(*trip, limit=24) == [(cc.LATE, (1, 3))]
    assert flags(*trip, limit=30) == []  # exactly on the limit
    made, = cc.check(exhibit(*trip, limit=24))
    assert "1 d 6 h" in made.text and "The limit set for this exhibit is 24 h" in made.text


def test_the_note_says_when_lateness_was_not_checked():
    assert "not checked" in cc.late_note(exhibit())
    assert "No arrival" in cc.late_note(exhibit(limit=24))
    unknown = exhibit((None, RECEIVED, A, LAB, "S1", {"at_lab": True}), limit=24)
    assert "cannot be checked" in cc.late_note(unknown)


# Unknown times and corrections

def test_an_unknown_time_is_named_and_no_length_is_invented():
    made = cc.check(exhibit((1, HANDED_OVER, A, B, "S1"), (None, RECEIVED, A, B, "S1"),
                            (2, SEAL_CHECKED, B, "", "S1")))
    assert [(f.kind, f.events) for f in made] == [(cc.UNTIMED, (3,))]


def test_a_corrected_event_no_longer_causes_a_flag():
    wrong = (1, SEAL_CHECKED, A, "", "S7")
    assert flags(wrong, (1, SEAL_CHECKED, A, "", "S1", {"corrects": 2})) == []
    assert flags(wrong, (None, MISTAKE, "", "", "", {"corrects": 2})) == []


# What is shown

def test_the_holder_now():
    assert cc.holder_now(exhibit()) == A
    assert cc.holder_now(exhibit(*CLEAN)) == "Owner"
    assert cc.holder_now(exhibit(*CLEAN[:2])) == B
    assert cc.holder_now(exhibit((1, HANDED_OVER, A, B, "S1"))) == "not recorded"
    assert cc.holder_now(exhibit((1, HANDED_OVER, A, LAB, "S1", D))) == (
        "Driver D, on the way to Lab desk")
    assert cc.holder_now(exhibit((1, DISPOSED, A, "", "S1"))) == "disposed of"


def every_flag():
    """Flags from every pair and triple of kinds, with good and bad fields."""
    kinds = [(k, g, r, s) for k in KINDS for g, r in ((A, B), (B, LAB)) for s in ("S1", "S7", "")]
    for i, first in enumerate(kinds):
        for j, second in enumerate(kinds):
            hours = (1, 2) if (i + j) % 3 else (2, None if j % 2 else 1)
            for carrier in ("", "Driver D"):
                yield from cc.check(exhibit(
                    (hours[0], *first, {"carrier": carrier if first[0] == HANDED_OVER else ""}),
                    (hours[1], *second, {"at_lab": True}), limit=0.5, transit=0.5))
    late = exhibit((49, HANDED_OVER, A, LAB, "S1"), (49, RECEIVED, A, LAB, "S1", {"at_lab": True}))
    late.marks.append(Mark(9, True, "Asked by the lab", "Asha", START))
    yield from cc.check(late)
    held = exhibit((1, HELD, A, "", "S1"), (2, OPENED, A, "", "S1"))
    held.marks = late.marks
    yield from cc.check(held)


def test_every_flag_names_its_events_asks_and_never_blames():
    seen = set()
    for flag in every_flag():
        seen.add(flag.kind)
        assert flag.events and set(flag.events) <= {1, 2, 3}
        assert flag.ask.endswith("?") and flag.text.endswith(".")
        words = (flag.kind + flag.text + flag.ask + cc.MEANING).lower()
        for word in ("tamper", "guilt", "innocen", "blame", "fault", "suspic", "lied", "stole",
                     "careless", "broke", "fail"):
            assert word not in words
    assert seen == set(cc.CHECKS)
