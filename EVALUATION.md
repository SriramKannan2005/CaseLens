# Evaluation results

**SIMULATED DATA.** One run of `python -m caselens.evaluate` on 24 December 2026:
seeds 0 to 99, 20 tamper rounds, on a temporary MySQL 8.0.45 server.

The expected answers come from facts the generator planted, and the generator was
written around these rules. This shows the code follows its rules under its own
assumptions. **It is not accuracy on real evidence.**

## Contradiction labels (900 planted pairs)

| Clock noise | Method | Correct | False contradictions | Missed contradictions |
|---|---|---|---|---|
| +/-5 s (assumed) | offset ranges | 900 | 0 | 0 |
| +/-5 s | middle offset, no ranges | 800 | 0 | 58 |
| +/-5 s | clocks as shown | 700 | 100 | 100 |
| +/-10 s (outside) | offset ranges | 745 | 0 | 0 |
| +/-10 s | middle offset, no ranges | 708 | 0 | 21 |
| +/-10 s | clocks as shown | 700 | 100 | 100 |
| +/-30 s (outside) | offset ranges | 610 | 0 | 0 |
| +/-30 s | middle offset, no ranges | 609 | 0 | 0 |
| +/-30 s | clocks as shown | 700 | 100 | 100 |

- **Failures of the method:** none within the assumption. Outside it, 155 wrong at
  +/-10 s and 290 wrong at +/-30 s. Every one was `GAP`: the shared events disagreed by
  more than 20 s, so the source's times were marked unknown.
- At +/-30 s, uncorrected clocks get more labels right by count (700 against 610), but
  with 100 false and 100 missed contradictions. The method abstains instead.
- Without ranges at +/-5 s, all 100 `SOFT` pairs are wrong: 42 become `HARD`, 58 consistent.

## Speed verdicts (100 videos, 500 claims)

| Frame picks | False SUPPORTED | False CONTRADICTED | True speed outside the range |
|---|---|---|---|
| up to 1 frame off | 0 | 0 | 1 of 100 |
| up to 3 frames off (outside) | 3 | 27 | 37 of 100 |

- **Failure within +/-1 frame:** seed 68. The vehicle took 60.38 frames; the picks gave
  63. Frame sampling plus opposite pick errors exceed the 2 frames the rule allows.
- Claims just above the true speed were CONTRADICTED only 6 times in 100; the other 94
  were UNDETERMINED. Claims within 1% of the truth were always UNDETERMINED.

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
