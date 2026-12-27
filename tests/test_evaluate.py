"""The evaluation script counts honestly: misses and false alarms are reported."""

import dataclasses

import pytest

from caselens import evaluate


def test_wrong_missed_and_false_results_are_counted_and_listed():
    pairs = [("s1", "hard", "HARD", "HARD"), ("s1", "consistent", "NONE", "HARD"),
             ("s2", "soft", "SOFT", "NONE"), ("s2", "gap_time", "GAP", None)]
    score = evaluate.score_labels(pairs)
    assert (score.total, score.correct) == (4, 1)
    assert score.false_contradictions == 1  # consistent called HARD
    assert score.called_consistent == 1  # SOFT called consistent
    assert score.not_detected == 1
    assert [(s, name) for s, name, _, _ in score.wrong] == [
        ("s1", "consistent"), ("s2", "soft"), ("s2", "gap_time")]


def test_within_the_assumed_noise_the_ranges_give_the_planted_labels():
    result = evaluate.contradictions(seeds=range(4), jitter=5)
    assert set(result) == {"ranges", "point", "raw"}
    assert result["ranges"].total == 36 and result["ranges"].correct == 36
    assert result["raw"].false_contradictions > 0


def test_speed_counts_every_verdict():
    result = evaluate.speeds(seeds=range(4), pick_error=1)
    assert result.claims == sum(result.verdicts.values()) == 4 * 5
    assert result.false_supported == result.false_contradicted == 0


def test_every_kind_of_tampering_is_tried_and_the_known_limit_is_reported(settings):
    on_test_db = dataclasses.replace(settings)
    results = evaluate.tampering(on_test_db, seeds=range(1))
    assert results["nothing changed (false alarm)"] == (0, 1)
    missed = [name for name, (found, tried) in results.items()
              if found < tried and name != "nothing changed (false alarm)"]
    assert missed == ["log and saved hash both rewritten (known limit)"]
    assert len(results) == 11


def test_the_report_is_labelled_and_says_what_it_cannot_show(tmp_path):
    text = evaluate.report(seeds=2, tamper_seeds=0, settings=None)
    assert "SIMULATED DATA" in text
    assert "not accuracy on real evidence" in text
    assert "Tamper detection: not run" in text


def test_the_sensitivity_run_uses_the_same_videos_and_picks():
    main = evaluate.speeds(seeds=range(6), pick_error=1)
    wider = evaluate.speeds(seeds=range(6), pick_error=1, mark_error=2)
    assert wider.videos == main.videos == 6
    assert wider.verdicts["UNDETERMINED"] >= main.verdicts["UNDETERMINED"]
    assert wider.true_speed_outside_range <= main.true_speed_outside_range
    text = evaluate.report(seeds=2, tamper_seeds=0, settings=None)
    assert "rule +/-1" in text and "sensitivity +/-2" in text and "more UNDETERMINED" in text


def test_a_conflict_answered_gap_counts_as_not_detected():
    pairs = [("s", "hard", "HARD", "GAP"), ("s", "soft", "SOFT", "GAP"),
             ("s", "soft2", "SOFT", None), ("s", "consistent", "NONE", "GAP"),
             ("s", "gap_time", "GAP", "GAP")]
    score = evaluate.score_labels(pairs)
    assert score.not_detected == 3 and score.called_consistent == 0
    assert score.gap_instead == {"HARD": 1, "SOFT": 1, "NONE": 1}


def test_the_stress_report_shows_gap_errors_by_expected_label():
    text = evaluate.report(seeds=8, tamper_seeds=0, settings=None)
    assert "answered GAP by expected label: HARD" in text
    assert "conflicts not detected" in text
    assert "missed contradictions 0" not in text


def test_a_soft_pair_answered_hard_counts_as_overstated():
    score = evaluate.score_labels([("s", "soft", "SOFT", "HARD"), ("s", "hard", "HARD", "HARD")])
    assert score.overstated == 1 and score.false_contradictions == 0


def test_firm_answers_are_scored_against_the_true_gap_not_a_label():
    score = evaluate.score_truth([
        (600, 600, "HARD"),  # exactly the travel time is possible
        (599, 600, "NONE"),
        (599, 600, "HARD"), (600, 600, "NONE"),
        (590, 600, "SOFT"), (610, 600, "GAP")])
    assert (score.possible, score.impossible) == (3, 3)
    assert score.hard_when_possible == 1 and score.consistent_when_impossible == 1
    assert (score.soft, score.gap) == (1, 1)


def test_near_boundary_cases_score_both_methods_on_the_same_pairs():
    result = evaluate.near_boundary(seeds=range(1000, 1003), jitter=5)
    assert set(result) == {"ranges", "point"}
    for score in result.values():
        assert score.possible == 3 * 39 and score.impossible == 3 * 36
    text = evaluate.report(seeds=2, tamper_seeds=0, settings=None)
    assert "Near-boundary" in text and "Seeds 1000 to 1001" in text
