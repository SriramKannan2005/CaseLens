"""The evaluation of the rules: its cases, its counting and its words. SIMULATED cases only."""

import random

import pytest

from caselens import custodychecks as checks, evaluate_rules as rules, lab
from caselens.exhibits import HANDED_OVER, RECEIVED

SEEDS = range(8)


def by_name(rows):
    return {r.name: r for r in rows}


@pytest.fixture(scope="module")
def parts():
    return {p.title: p for p in (rules.custody(SEEDS), rules.court(SEEDS), rules.gates(SEEDS))}


@pytest.mark.parametrize("title", ["Custody flags", "Court rules", "Release gates"])
def test_every_planted_fault_is_found_and_every_blind_spot_is_counted_as_a_miss(parts, title):
    part = parts[title]
    assert part.faults and all(r.tried == len(SEEDS) == r.found for r in part.faults)
    assert part.unseen and all(r.found == 0 for r in part.unseen)


def test_complete_records_raise_nothing(parts):
    assert not [r for p in parts.values() for r in p.clean if r.found]


def test_every_kind_of_custody_flag_is_planted():
    planted = {kind for _, kind, _ in rules.CUSTODY.values()} | {checks.DNA_LATE, checks.HELD_OPEN}
    assert planted == set(checks.CHECKS)


def test_the_false_alarm_that_was_fixed_is_gone_only_if_the_seal_agrees():
    """A handover typed in after its receipt, with the same time."""
    steps = rules.history(random.Random(1))
    handover = next(s for s in steps if s.kind == HANDED_OVER)
    assert steps[steps.index(handover) + 1].kind == RECEIVED
    steps.remove(handover)
    steps.append(handover)
    assert checks.check(rules.exhibit(steps)[0]) == []
    handover.seal = "S-0"
    assert {f.kind for f in checks.check(rules.exhibit(steps)[0])} == {checks.HOLDER, checks.SEAL}


def test_only_the_right_flag_at_the_planted_entry_counts_as_found():
    row = rules.Row("x")
    flags = [checks.Flag(checks.SEAL, (12, 13), "", ""), checks.Flag(checks.ORDER, (14,), "", "")]
    rules._count(row, flags, checks.SEAL, [13])
    rules._count(row, flags, checks.SEAL, [14])  # the right kind, somewhere else
    rules._count(row, flags, checks.LATE, [14])
    assert (row.tried, row.found) == (3, 1)
    assert row.also == {checks.ORDER: 3, checks.SEAL: 2}


def test_every_reason_that_can_stop_a_release_is_planted():
    said = {words for _, _, words in rules.GATES.values()}
    assert {lab.NOT_ACCEPTED, lab.NO_APPROVAL, lab.NEW_REVIEW, lab.NOT_SECOND, lab.NO_FORM, lab.NOT_SAID} <= said


def test_the_video_facts_are_measured_against_what_was_planted():
    part = rules.videos(range(1))
    assert all(r.found == 1 for r in part.faults) and not any(r.found for r in part.unseen)
    clean = by_name(part.clean)
    assert clean["even rate"].found == 0 and clean["8 frames of a still scene"].found == 1


def test_the_report_says_who_wrote_it_and_counts_misses_and_false_alarms(parts, monkeypatch, tmp_path):
    monkeypatch.setattr(rules, "videos", lambda seeds: rules.Part("Video facts", [], [], []))
    out = tmp_path / "out.md"
    rules.main(["--seeds", "2", "--video-seeds", "1", "--out", str(out)])
    text = out.read_text("utf-8")
    assert "SIMULATED DATA" in text and "The same person wrote these rules" in text
    assert "missed" in text and "false alarms" in text and "not accuracy on real records" in text
    assert not {"guilt", "tamper", "innocen"} & set(text.lower().split())
