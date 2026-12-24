# Evaluation results

**SIMULATED DATA.** One run of `python -m caselens.evaluate` on 24 December 2026:
seeds 0 to 99, 20 tamper rounds, on a temporary MySQL 8.0.45 server.

The expected answers come from facts the generator planted, and the generator was
written around these rules. This shows the code follows its rules under its own
assumptions. **It is not accuracy on real evidence.**

## Contradiction labels (900 planted pairs)

Of the 900 pairs, 400 are planted conflicts (200 `HARD`, 200 `SOFT`). A conflict is
**not detected** when it is answered consistent or `GAP`.

| Clock noise | Method | Correct | False contradictions | `SOFT` overstated as `HARD` | Conflicts not detected | of which called consistent | of which answered `GAP` |
|---|---|---|---|---|---|---|---|
| +/-5 s (assumed) | offset ranges | 900 | 0 | 0 | 0 | 0 | 0 |
| +/-5 s (assumed) | one median offset, no ranges | 800 | 0 | 36 | 64 | 64 | 0 |
| +/-5 s (assumed) | clocks as shown | 700 | 100 | 0 | 100 | 100 | 0 |
| +/-10 s (outside) | offset ranges | 745 | 0 | 0 | 92 | 0 | 92 |
| +/-10 s (outside) | one median offset, no ranges | 800 | 0 | 45 | 55 | 55 | 0 |
| +/-10 s (outside) | clocks as shown | 700 | 100 | 0 | 100 | 100 | 0 |
| +/-30 s (outside) | offset ranges | 610 | 0 | 0 | 191 | 0 | 191 |
| +/-30 s (outside) | one median offset, no ranges | 800 | 0 | 53 | 47 | 47 | 0 |
| +/-30 s (outside) | clocks as shown | 700 | 100 | 0 | 100 | 100 | 0 |

`GAP` answered where something else was expected, by expected label:

| Clock noise | Method | Expected `HARD` | Expected `SOFT` | Expected consistent |
|---|---|---|---|---|
| +/-10 s | offset ranges | 29 | 63 | 63 |
| +/-30 s | offset ranges | 92 | 99 | 99 |

- **Failures of the method:** none within the assumption. Outside it, 155 wrong at
  +/-10 s and 290 wrong at +/-30 s, every one a `GAP`: the shared events disagreed by
  more than 20 s, so the source's times were marked unknown.
- **The method misses conflicts when it abstains.** 92 of 400 at +/-10 s and 191 of 400
  at +/-30 s are not detected. It asserted nothing false about them, but it did not find
  them either.
- At +/-30 s, uncorrected clocks detect more conflicts than the method (300 against 209
  of 400) and get more labels right (700 against 610), at the cost of 100 false
  contradictions.

### What the single-offset baseline shows

The baseline takes the median of the shared differences as each clock's offset and
always uses it, even when the shared events disagree. It has no ranges and never
abstains for disagreement.

- **It beats the method outside the assumption.** It gets 800 labels right at every
  noise level, and at +/-30 s detects 353 of 400 conflicts against the method's 209.
  It never reports a false contradiction on this data.
- **Where the ranges help:** `SOFT` pairs. With one offset, a pair that sits on the
  travel-time boundary becomes a firm yes or no. It answers `HARD`, "the two records
  cannot both be correct", 36, 45 and 53 times where they could, and consistent 64, 55
  and 47 times. The method never does either: it answers `SOFT`, or `GAP` outside its
  assumption.
- **This data cannot test the baseline's false contradictions.** Every clock-based
  `HARD` and consistent pair is planted at least 300 s from the travel-time boundary, so
  an offset wrong by tens of seconds cannot flip it. The 0 in that column says nothing
  about cases near the boundary.
- An earlier version of this table had a "middle offset" row. It was not an independent
  baseline, because it also marked times unknown when shared events disagreed.

## Speed verdicts (100 videos, 500 claims)

The rule is **+/-1 frame per mark**. The +/-2 rows are a sensitivity run on the same
videos and the same picks. They are not the rule and nothing else uses them.

| Frame picks | Setting | False SUPPORTED | False CONTRADICTED | True speed outside the range | UNDETERMINED |
|---|---|---|---|---|---|
| up to 1 frame off | +/-1 (rule) | 0 | 0 | 1 of 100 | 194 |
| up to 1 frame off | +/-2 | 0 | 0 | 0 of 100 | 200 |
| up to 3 frames off (outside) | +/-1 (rule) | 3 | 27 | 37 of 100 | 144 |
| up to 3 frames off (outside) | +/-2 | 0 | 8 | 10 of 100 | 195 |

- **+/-2 gives 6 more UNDETERMINED verdicts** of 500 with picks within 1 frame, and 51
  more with picks up to 3 frames off.
- **Failure of the rule within +/-1 picks:** seed 68. The vehicle took 60.38 frames; the
  picks gave 63. Frame sampling plus opposite pick errors exceed the 2 frames allowed.
  At +/-2 that video falls inside the range.
- The price of +/-2: with picks within 1 frame, none of the 100 claims just above the true
  speed is CONTRADICTED any more (6 are at +/-1). Claims within 1% of the truth are
  UNDETERMINED at both settings.

## Tamper detection (20 rounds each)

| Method | Detected |
|---|---|
| nothing changed (false alarms) | 0 |
| one byte of an evidence file changed | 20 |
| evidence file deleted | 20 |
| custody entry altered | 20 |
| middle custody entry removed | 20 |
| newest custody entry removed | 20 |
| every custody entry removed | 20 |
| forged custody entry appended | 20 |
| event row added to the database | 20 |
| saved latest hash file deleted | 20 |
| **log and saved hash both rewritten** | **0** |

The last one is the known limit: someone who can change both the database and the saved
hash file can rewrite history unnoticed.
