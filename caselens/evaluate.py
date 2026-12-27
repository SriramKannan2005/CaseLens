"""Evaluation on SIMULATED cases. Reports every miss and false alarm.

    python -m caselens.evaluate --seeds 100

Expected answers come from what the generator planted, never from the code being
tested. Tamper trials use the TEST database and leave rows in it.
"""

import argparse
import dataclasses
import hashlib
import json
import random
import tempfile
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from caselens.clock import estimate_offsets, to_events
from caselens.config import load_settings
from caselens.contradictions import GAP, HARD, NONE, SOFT, compare
from caselens.custody import CustodyLog, entry_hash
from caselens.db import connect
from caselens.generate import generate_boundary_case, generate_case
from caselens.importer import import_case
from caselens.parse import parse_case
from caselens.review import load_review
from caselens.speed import check_speed

MODES = {"ranges": "offset ranges and reading error (the method)",
         "point": "one median offset, no ranges",
         "raw": "clocks as shown, no correction"}
CONFLICT = (HARD, SOFT)
ROOT = Path(__file__).resolve().parent.parent


@dataclasses.dataclass
class Score:
    total: int
    correct: int
    false_contradictions: int  # expected consistent, reported HARD or SOFT
    called_consistent: int  # expected HARD or SOFT, reported consistent
    not_detected: int  # expected HARD or SOFT, reported consistent, GAP or not at all
    gap_instead: dict  # expected label -> times GAP was answered in its place
    overstated: int  # expected SOFT, reported HARD
    table: Counter  # (expected, got)
    wrong: list  # (seed, scenario, expected, got)


def score_labels(pairs):
    """pairs: (seed, scenario, expected, got). got is None if the pair was not compared."""
    return Score(
        len(pairs),
        sum(expected == got for _, _, expected, got in pairs),
        sum(expected == NONE and got in CONFLICT for _, _, expected, got in pairs),
        sum(expected in CONFLICT and got == NONE for _, _, expected, got in pairs),
        sum(expected in CONFLICT and got not in CONFLICT for _, _, expected, got in pairs),
        dict(Counter(expected for _, _, expected, got in pairs
                     if got == GAP and expected != GAP)),
        sum(expected == SOFT and got == HARD for _, _, expected, got in pairs),
        Counter((expected, got) for _, _, expected, got in pairs),
        [p for p in pairs if p[2] != p[3]])


def _make(folder, seed, jitter=5, generate=generate_case):
    generate(folder, seed, jitter=jitter)
    case = parse_case(lambda name: (folder / name).read_bytes())
    key = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    return case, key


def _pair(finding):
    return frozenset((e.source_file, e.source_line) for e in (finding.a, finding.b))


def contradictions(seeds, jitter):
    pairs = {mode: [] for mode in MODES}
    with tempfile.TemporaryDirectory() as temporary:
        for seed in seeds:
            case, key = _make(Path(temporary) / str(seed), seed, jitter)
            offsets = estimate_offsets(case)
            for mode in MODES:
                found = {_pair(f): f.label for f in
                         compare(to_events(case, offsets, mode), case.travel)}
                for s in key["scenarios"]:
                    where = frozenset((r["file"], r["line"]) for r in s["events"])
                    pairs[mode].append((seed, s["id"], s["expected"], found.pop(where, None)))
                for label in found.values():  # compared, but nothing was planted there
                    pairs[mode].append((seed, "unplanted pair", None, label))
    return {mode: score_labels(p) for mode, p in pairs.items()}


BOUNDARY_FIRST_SEED = 1000  # apart from the seeds used everywhere else
BANDS = ((0, 10), (15, 30), (35, 60))  # seconds between the true gap and the travel time


@dataclasses.dataclass
class TruthScore:
    possible: int  # pairs whose true gap is at least the travel time
    impossible: int
    hard_when_possible: int
    consistent_when_impossible: int
    soft: int
    gap: int

    @property
    def total(self):
        return self.possible + self.impossible


def score_truth(answers):
    """answers: (true gap, travel time, label given). Only planted facts decide."""
    possible = [label for true, travel, label in answers if true >= travel]
    impossible = [label for true, travel, label in answers if true < travel]
    labels = possible + impossible
    return TruthScore(len(possible), len(impossible), possible.count(HARD),
                      impossible.count(NONE), labels.count(SOFT), labels.count(GAP))


def _boundary_answers(seeds, jitter):
    answers = {mode: [] for mode in ("ranges", "point")}
    with tempfile.TemporaryDirectory() as temporary:
        for seed in seeds:
            case, key = _make(Path(temporary) / str(seed), seed, jitter,
                              generate_boundary_case)
            offsets = estimate_offsets(case)
            for mode in answers:
                found = {_pair(f): f.label for f in
                         compare(to_events(case, offsets, mode), case.travel)}
                for p in key["pairs"]:
                    where = frozenset((e["file"], e["line"]) for e in p["events"])
                    answers[mode].append(
                        (p["true_gap_seconds"], p["travel_seconds"], found[where]))
    return answers


def near_boundary(seeds, jitter):
    return {mode: score_truth(a) for mode, a in _boundary_answers(seeds, jitter).items()}


def _of(number, total):
    return f"{number} of {total} ({100 * number / total:.1f}%)" if total else "0 of 0"


def _truth_lines(answers):
    lines = []
    for mode, given in answers.items():
        score = score_truth(given)
        lines += [
            f"  {MODES[mode]}:",
            "    HARD although travel was possible: "
            + _of(score.hard_when_possible, score.possible),
            "    consistent although travel was impossible: "
            + _of(score.consistent_when_impossible, score.impossible),
            f"    no firm answer: {_of(score.soft + score.gap, score.total)},"
            f" SOFT {score.soft}, GAP {score.gap}"]
        for low, high in BANDS:
            band = score_truth([a for a in given if low <= abs(a[0] - a[1]) <= high])
            wrong = band.hard_when_possible + band.consistent_when_impossible
            lines.append(f"      true gap {low} to {high} s from the travel time:"
                         f" firm and wrong {_of(wrong, band.total)},"
                         f" no firm answer {_of(band.soft + band.gap, band.total)}")
    return lines


@dataclasses.dataclass
class SpeedScore:
    claims: int
    verdicts: Counter
    by_claim: dict  # claim kind -> Counter of verdicts
    false_supported: int  # SUPPORTED although the true speed is outside the claim
    false_contradicted: int  # CONTRADICTED although the true speed is inside it
    true_speed_outside_range: int
    videos: int


# Claims as multiples of the true speed.
CLAIMS = {"wide, true": (0.7, 1.3), "far above": (1.3, 1.6), "far below": (0.4, 0.7),
          "just above (false)": (1.03, 1.2), "narrow, true": (0.99, 1.01)}


def speeds(seeds, pick_error, mark_error=1):
    """Picks are the true frames, each moved by up to pick_error frames."""
    by_claim = {name: Counter() for name in CLAIMS}
    false_supported = false_contradicted = outside = videos = 0
    with tempfile.TemporaryDirectory() as temporary:
        for seed in seeds:
            case, key = _make(Path(temporary) / str(seed), seed)
            truth, check = key["speed"], case.speed_check
            rng = random.Random(f"picks-{seed}")
            start, end = (truth[k] + rng.randint(-pick_error, pick_error)
                          for k in ("start_frame", "end_frame"))
            videos += 1
            true = truth["true_kmh"]
            for name, (low, high) in CLAIMS.items():
                result = check_speed(start, end, 25, check.distance_m,
                                     check.distance_error_m, true * low, true * high, mark_error)
                by_claim[name][result.verdict] += 1
                inside = low <= 1 <= high
                false_supported += result.verdict == "SUPPORTED" and not inside
                false_contradicted += result.verdict == "CONTRADICTED" and inside
            outside += result.low is not None and not result.low <= true <= result.high
    verdicts = sum(by_claim.values(), Counter())
    return SpeedScore(sum(verdicts.values()), verdicts, by_claim, false_supported,
                      false_contradicted, outside, videos)


class _Trial:
    """One freshly imported case that can then be tampered with."""

    def __init__(self, settings, folder, seed):
        self.folder = folder / "case"
        generate_case(self.folder, seed)
        self.rng = random.Random(f"tamper-{seed}")
        self.case_id = f"eval-{uuid.uuid4().hex}"
        database = settings.test_database
        self.conn = connect(settings, database)
        self.log_conn = connect(settings, database)
        self.admin = connect(settings, database, settings.tamper_user,
                             settings.tamper_password)
        self.log = CustodyLog(self.log_conn, self.case_id, folder / "anchors")
        import_case(self.conn, self.log, self.folder, "evaluation")

    def close(self):
        for conn in (self.conn, self.log_conn, self.admin):
            conn.close()

    def sql(self, conn, statement, *params):
        with conn.cursor() as cursor:
            cursor.execute(statement, params)

    def detected(self):
        return bool(load_review(self.conn, self.log, self.folder).problems)

    def entry(self):
        return self.rng.choice(self.log.entries())

    def evidence_file(self):
        return self.folder / self.rng.choice(
            [e.file_path for e in self.log.entries() if e.action == "INGEST"])


def _flip_byte(t):
    path = t.evidence_file()
    data = bytearray(path.read_bytes())
    data[t.rng.randrange(len(data))] ^= 1
    path.write_bytes(data)


def _alter_entry(t):
    column, value = t.rng.choice(
        [("actor", "someone"), ("action", "NOTE"), ("file_path", "x.csv"),
         ("file_hash", "0" * 64), ("timestamp", "2020-01-01 00:00:00")])
    t.sql(t.admin, f"UPDATE custody_log SET `{column}` = %s WHERE case_id = %s"
                   " AND `sequence` = %s", value, t.case_id, t.entry().sequence)


def _delete(t, sequence):
    t.sql(t.admin, "DELETE FROM custody_log WHERE case_id = %s AND `sequence` = %s",
          t.case_id, sequence)


def _delete_all(t):
    t.sql(t.admin, "DELETE FROM custody_log WHERE case_id = %s", t.case_id)


def _forge_entry(t):
    last = t.log.entries()[-1]
    when = datetime.now(timezone.utc)
    fields = (t.case_id, last.sequence + 1, when, "intruder", "NOTE", None, None,
              last.entry_hash)
    t.sql(t.conn, "INSERT INTO custody_log VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
          *fields[:2], when.replace(tzinfo=None), *fields[3:], entry_hash(*fields))


def _add_event(t):
    t.sql(t.conn, "INSERT INTO `event` (case_id, source_file, source_line, module,"
                  " description, subject, location, time_kind)"
                  " VALUES (%s, 'gate_access.csv', 999, 'm', 'd', 'P1', 'Hostel', 'within')",
          t.case_id)


def _rewrite_everything(t):
    """Change entry 1, recompute every later hash and the saved latest hash."""
    previous = None
    for e in t.log.entries():
        actor = "someone" if e.sequence == 1 else e.actor
        link = previous or e.previous_entry_hash
        previous = entry_hash(e.case_id, e.sequence, e.timestamp, actor, e.action,
                              e.file_path, e.file_hash, link)
        t.sql(t.admin, "UPDATE custody_log SET actor = %s, previous_entry_hash = %s,"
                       " entry_hash = %s WHERE case_id = %s AND `sequence` = %s",
              actor, link, previous, t.case_id, e.sequence)
    t.log.anchor_path.write_text(json.dumps(
        {"sequence": e.sequence, "entry_hash": previous}), encoding="utf-8")


FALSE_ALARM = "nothing changed (false alarm)"
TAMPERING = {
    FALSE_ALARM: lambda t: None,
    "one byte of an evidence file changed": _flip_byte,
    "evidence file deleted": lambda t: t.evidence_file().unlink(),
    "custody entry altered": _alter_entry,
    "middle custody entry removed": lambda t: _delete(t, t.rng.randint(2, 6)),
    "newest custody entry removed": lambda t: _delete(t, t.log.entries()[-1].sequence),
    "every custody entry removed": _delete_all,
    "forged custody entry appended": _forge_entry,
    "event row added to the database": _add_event,
    "saved latest hash file deleted": lambda t: t.log.anchor_path.unlink(),
    "log and saved hash both rewritten (known limit)": _rewrite_everything,
}


def tampering(settings, seeds):
    """Return {method: (times detected, times tried)}."""
    found = Counter()
    for seed in seeds:
        for name, act in TAMPERING.items():
            with tempfile.TemporaryDirectory() as temporary:
                trial = _Trial(settings, Path(temporary), seed)
                try:
                    act(trial)
                    found[name] += trial.detected()
                finally:
                    trial.close()
    return {name: (found[name], len(seeds)) for name in TAMPERING}


def _label_lines(results, jitter):
    lines = []
    for mode, score in results.items():
        lines += [
            f"  {MODES[mode]}:",
            f"    correct {score.correct} of {score.total}, wrong {score.total - score.correct}",
            f"    false contradictions {score.false_contradictions},"
            f" SOFT overstated as HARD {score.overstated}",
            f"    conflicts not detected {score.not_detected}"
            f" (called consistent {score.called_consistent}, answered GAP "
            f"{score.gap_instead.get(HARD, 0) + score.gap_instead.get(SOFT, 0)})",
            "    answered GAP by expected label: " + ", ".join(
                f"{label} {score.gap_instead.get(label, 0)}"
                for label in (HARD, SOFT, NONE))]
        for (expected, got), number in sorted(score.table.items(), key=str):
            if expected != got:
                lines.append(f"    expected {expected}, got {got or 'not compared'}: {number}")
        by_scenario = {}
        for seed, scenario, expected, got in score.wrong:
            by_scenario.setdefault((scenario, expected, got), []).append(seed)
        for (scenario, expected, got), seeds in sorted(by_scenario.items(), key=str):
            lines.append(f"      {scenario} ({expected} -> {got}) seeds: "
                         + ",".join(map(str, seeds)))
    return lines


def _speed_lines(score):
    lines = [f"  {score.videos} videos, {score.claims} claims;"
             f" true speed outside the computed range: {score.true_speed_outside_range}",
             f"  false SUPPORTED {score.false_supported},"
             f" false CONTRADICTED {score.false_contradicted}"]
    for name, verdicts in score.by_claim.items():
        lines.append(f"    claim {name}: " + ", ".join(
            f"{n} {v}" for v, n in sorted(verdicts.items())))
    return lines


def report(seeds, tamper_seeds, settings):
    cases = range(seeds)
    lines = [
        "CaseLens evaluation. SIMULATED DATA.",
        "",
        "Expected answers come from facts the generator planted, and the generator was",
        "written around these rules. This checks the implementation under its own",
        "assumptions. It is not accuracy on real evidence.",
        f"Seeds 0 to {seeds - 1}. Each case has 9 planted pairs.",
    ]
    for jitter, title in ((5, "within the assumed +/-5 s"),
                          (10, "OUTSIDE the assumption: +/-10 s"),
                          (30, "OUTSIDE the assumption: +/-30 s")):
        lines += ["", f"Contradiction labels, clock noise {title}"]
        lines += _label_lines(contradictions(cases, jitter), jitter)
    boundary = range(BOUNDARY_FIRST_SEED, BOUNDARY_FIRST_SEED + seeds)
    lines += ["", "Near-boundary pairs, scored against the planted true gaps",
              f"  Seeds {boundary[0]} to {boundary[-1]}, 75 pairs each, true gap from 60 s"
              " below to 60 s above the travel time."]
    for jitter in (5, 10, 30):
        lines += ["", f" clock noise +/-{jitter} s"
                      + ("" if jitter == 5 else ", OUTSIDE the assumption")]
        lines += _truth_lines(_boundary_answers(boundary, jitter))
    for error, title in ((1, "up to 1 frame from the first frame at each mark"),
                         (3, "up to 3 frames off, OUTSIDE the assumption")):
        main_rule, wider = speeds(cases, error), speeds(cases, error, mark_error=2)
        lines += ["", f"Speed verdicts, frame picks {title}", " rule +/-1 frame per mark:"]
        lines += _speed_lines(main_rule)
        lines.append(" sensitivity +/-2 frames per mark (same videos and picks, not the rule):")
        lines += _speed_lines(wider)
        extra = wider.verdicts["UNDETERMINED"] - main_rule.verdicts["UNDETERMINED"]
        lines.append(f" +/-2 gives {extra} more UNDETERMINED verdicts of {wider.claims}.")
    lines.append("")
    if not tamper_seeds:
        lines.append("Tamper detection: not run.")
    else:
        lines.append("Tamper detection (detected / tried)")
        for name, (found, tried) in tampering(settings, range(tamper_seeds)).items():
            lines.append(f"  {name}: {found} / {tried}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate CaseLens on SIMULATED cases.")
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--tamper-seeds", type=int, default=20,
                        help="0 skips the tamper trials, which need the test database")
    parser.add_argument("--out", default=str(ROOT / "data" / "evaluation.txt"))
    args = parser.parse_args(argv)
    settings = load_settings() if args.tamper_seeds else None
    text = report(args.seeds, args.tamper_seeds, settings)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
