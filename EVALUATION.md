# Evaluation results

**SIMULATED DATA.** One run of `python -m caselens.evaluate` on 24 December 2026:
seeds 0 to 99, 20 tamper rounds, on a temporary MySQL 8.0.45 server. The near-boundary
section was added on 27 December 2026 (seeds 1000 to 1099). The other label and speed
figures were run again that day and did not change; the tamper rounds were not repeated.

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
  about cases near the boundary. The next section tests those.
- An earlier version of this table had a "middle offset" row. It was not an independent
  baseline, because it also marked times unknown when shared events disagreed.

## Near the boundary (a separate set, 7,500 pairs)

100 new cases with 75 clock-based pairs each. The true gap runs from 60 s below to 60 s
above the travel time, in steps of 5 s. Both methods are scored against the **planted
true gap**, not against a label. Travel was possible in 3,900 pairs (a gap exactly equal
to the travel time counts as possible) and impossible in 3,600.

| Clock noise | Method | `HARD` although possible | Consistent although impossible | No firm answer (`SOFT` + `GAP`) | Firm and right |
|---|---|---|---|---|---|
| +/-5 s (assumed) | offset ranges | 0 (0.0%) | 0 (0.0%) | 3,533 (47.1%): 3,533 + 0 | 3,967 (52.9%) |
| +/-5 s (assumed) | one median offset | 195 (5.0%) | 69 (1.9%) | 0 | 7,236 (96.5%) |
| +/-10 s (outside) | offset ranges | 0 (0.0%) | 0 (0.0%) | 5,056 (67.4%): 2,431 + 2,625 | 2,444 (32.6%) |
| +/-10 s (outside) | one median offset | 291 (7.5%) | 187 (5.2%) | 0 | 7,022 (93.6%) |
| +/-30 s (outside) | offset ranges | 8 (0.2%) | 4 (0.1%) | 7,319 (97.6%): 144 + 7,175 | 169 (2.3%) |
| +/-30 s (outside) | one median offset | 786 (20.2%) | 683 (19.0%) | 0 | 6,031 (80.4%) |

The first percentage is of the possible pairs, the second of the impossible pairs, the
last two of all 7,500.

By distance between the true gap and the travel time, firm and wrong / no firm answer:

| Clock noise | Method | 0 to 10 s | 15 to 30 s | 35 to 60 s |
|---|---|---|---|---|
| +/-5 s | offset ranges | 0.0% / 99.9% | 0.0% / 72.7% | 0.0% / 8.1% |
| +/-5 s | one median offset | 17.5% / 0% | 0.1% / 0% | 0.0% / 0% |
| +/-10 s | offset ranges | 0.0% / 98.8% | 0.0% / 82.1% | 0.0% / 44.5% |
| +/-10 s | one median offset | 28.1% / 0% | 2.4% / 0% | 0.0% / 0% |
| +/-30 s | offset ranges | 0.6% / 98.4% | 0.1% / 98.2% | 0.0% / 96.8% |
| +/-30 s | one median offset | 42.7% / 0% | 25.0% / 0% | 6.3% / 0% |

- **The single offset does give false `HARD` answers near the boundary**, which the first set
  could not show: `HARD` for 5.0% of possible pairs at +/-5 s, and 20.2% at +/-30 s.
- **The ranges avoid this by answering less.** Within the assumption they were never
  firmly wrong, but gave no firm answer for 47.1% of pairs. No error at +/-5 s is what
  the rules guarantee there, since the simulated noise is the noise they assume.
- **The ranges are more cautious than this data needs.** From 15 s away at +/-5 s, the
  single offset was wrong for 2 of 6,000 pairs, while the ranges withheld 2,034.
- **The ranges can be firmly wrong outside the assumption.** At +/-30 s, 12 of their 181
  firm answers were wrong (6.6%). The four shared events can agree within 20 s by chance
  although the clocks are noisier than assumed, and then nothing warns of it.
- At +/-30 s the ranges are close to useless here: 97.6% of pairs get no firm answer.
- Which is better depends on the cost of a wrong `HARD` against the cost of no answer.
  These figures do not settle that.
- Pairs in one case share its clock-offset error, so the 7,500 pairs are not independent.
  Treat this as 100 cases, not 7,500 trials.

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

# Own experiment results

**OWN EXPERIMENT DATA**, kept apart from the simulated results above and never added to
them. Rule: +/-2 frames per mark, timed from each frame's stored time.

None recorded yet.

# Knowledge base results

Tuning questions and held-out questions are reported separately. The held-out questions
are run once search, prompts and model are fixed.

- **Tuning (10 questions):** none run yet.
- **Held out (20 questions):** none run yet.

## Custody flags, court rules, release gates and video facts

**SIMULATED DATA.** One run of `python -m caselens.evaluate_rules --seeds 100 --video-seeds 20` on 1 January 2027, after
one custody rule was changed. The run of 31 December 2026 gave the same numbers, except where it is said below.

**We wrote the rules, the generator that plants the faults, and the tests.** So this shows that the code follows its own
rules on made-up cases. It is not accuracy on real records, and nobody independent has checked it.

Each case is made clean and then one fault is planted. It counts as found only if the right flag or fact names the place
where it was planted. Some faults were planted that these rules cannot see, to show where they are blind: every
one of those was missed.

### Custody flags

Planted faults that the rules are for: 1300 of 1300 found, 0 missed. Clean cases: 0 false alarms in 300.

| planted fault | tried | found | missed | other flags on the same case |
|---|---|---|---|---|
| receipt not recorded | 100 | 100 | 0 | Time with no recorded holder (83) |
| handover not recorded | 100 | 100 | 0 | Time with no recorded holder (16) |
| receipt by another person | 100 | 100 | 0 | Time with no recorded holder (83), Transit not confirmed, or over the limit (36) |
| time between handover and receipt, no carrier | 100 | 100 | 0 | none |
| held by somebody it was never handed to | 100 | 100 | 0 | none |
| seal number not recorded | 100 | 100 | 0 | Transit not confirmed, or over the limit (14) |
| one digit of a seal number differs | 100 | 100 | 0 | Transit not confirmed, or over the limit (23) |
| receipt before its handover | 100 | 100 | 0 | none |
| resealed, but no opening recorded | 100 | 100 | 0 | none |
| an event after the exhibit was returned | 100 | 100 | 0 | none |
| a time not known | 100 | 100 | 0 | none |
| transit over the limit that was set | 100 | 100 | 0 | none |
| at the lab after the limit that was set | 100 | 100 | 0 | none |

| fault that these rules cannot see | tried | found | missed |
|---|---|---|---|
| taken away and back, nothing recorded | 100 | 0 | 100 |
| opened and closed under the same seal, not recorded | 100 | 0 | 100 |
| a handover and its receipt with the same wrong time | 100 | 0 | 100 |

| clean case | tried | false alarms | what was flagged |
|---|---|---|---|
| complete, no limits set | 100 | 0 | none |
| complete, inside both limits | 100 | 0 | none |
| complete, one event entered late | 100 | 0 | none |

- **The first run gave 10 false alarms in 300, and the rule was then changed.** A handover typed in after its receipt,
  with the same time, was flagged "Time with no recorded holder". It no longer is, if the people and the recorded
  seal agree. The rule was changed after this result was seen and was measured on the same cases, so the 0 shows that the
  fix works, not how often a false alarm comes up elsewhere.
- The other flags on a faulty case are not all wrong: a missing receipt also leaves a time with no holder.

### Court rules

Planted faults that the rules are for: 300 of 300 found, 0 missed. Clean cases: 0 false alarms in 400.

| planted fault | tried | found | missed |
|---|---|---|---|
| over 48 hours to the FSL, from 1 minute over | 100 | 100 | 0 |
| opened while held, no permission | 100 | 100 | 0 |
| resealed while held, no permission | 100 | 100 | 0 |

| fault that these rules cannot see | tried | found | missed |
|---|---|---|---|
| over 48 hours, but nobody marked it for DNA examination | 100 | 0 | 100 |
| over 48 hours, but the collection time is not known | 100 | 0 | 100 |

| clean case | tried | false alarms |
|---|---|---|
| within 48 hours, exactly 48 included | 100 | 0 |
| opened only before it was held | 100 | 0 |
| late and opened, collected before the judgment | 100 | 0 |
| late and opened, not marked for DNA examination | 100 | 0 |

- The two blind spots are the design: the mark is set by a person and never guessed, and without a collection time the 48
  hours cannot be worked out. The screen says so, and the unknown time gets a flag of its own.

### Release gates

Planted faults that the rules are for: 1700 of 1700 found, 0 missed. Clean cases: 0 false alarms in 600.

| planted fault | tried | found | missed |
|---|---|---|---|
| exhibit never accepted | 100 | 100 | 0 |
| exhibit returned after the approval | 100 | 100 | 0 |
| no review | 100 | 100 | 0 |
| approved, then sent back | 100 | 100 | 0 |
| corrected after the approval | 100 | 100 | 0 |
| approved by the examiner, name written another way | 100 | 100 | 0 |
| approved by somebody else, typed by the examiner | 100 | 100 | 0 |
| withdrawn, no new review | 100 | 100 | 0 |
| DNA: no form | 100 | 100 | 0 |
| DNA: a control failed | 100 | 100 | 0 |
| DNA: a control not recorded | 100 | 100 | 0 |
| DNA: another form, no statement | 100 | 100 | 0 |
| DNA: mark taken back after a failed run | 100 | 100 | 0 |
| print: an examiner's outcome is missing | 100 | 100 | 0 |
| print: the result does not list an outcome | 100 | 100 | 0 |
| print: nothing was compared | 100 | 100 | 0 |
| print: described again after the approval | 100 | 100 | 0 |

| fault that these rules cannot see | tried | found | missed |
|---|---|---|---|
| the examiner approves under quite another name | 100 | 0 | 100 |
| "this is not a DNA result" is stated, and is not true | 100 | 0 | 100 |
| a control that failed is recorded as passed | 100 | 0 | 100 |

| clean case | tried | false alarms |
|---|---|---|
| plain result, everything in place | 100 | 0 |
| DNA result, controls passed | 100 | 0 |
| DNA rerun after a failed run | 100 | 0 |
| DNA: a control not applicable, with a reason | 100 | 0 |
| sent back, corrected and approved | 100 | 0 |
| print, both outcomes listed | 100 | 0 |

- These cases are made in memory. That the screens and the log refuse the same releases is tested in `tests/`.
- CaseLens compares names as text and cannot check whether a statement or a control is true.

### Video facts

Planted faults that the rules are for: 100 of 100 found, 0 missed. Clean cases: 34 false alarms in 80.

| planted fault | tried | found | missed |
|---|---|---|---|
| 1 to 5 repeated frames | 20 | 20 | 0 |
| a sequence of 3 to 8 frames there twice | 20 | 20 | 0 |
| 1 to 5 missing frames, even rate | 20 | 20 | 0 |
| 1 to 5 missing frames, uneven rate like a phone's | 20 | 20 | 0 |
| a time jump of 1 to 60 s | 20 | 20 | 0 |

| fault that these rules cannot see | tried | found | missed |
|---|---|---|---|
| repeated frames that differ by one brightness level | 20 | 0 | 20 |
| missing frames, with the times written new | 20 | 0 | 20 |
| missing frames in an AVI, which holds no frame times | 20 | 0 | 20 |

| clean case | tried | false alarms |
|---|---|---|
| even rate | 20 | 0 |
| uneven rate, 25 to 45 ms | 20 | 0 |
| very uneven rate, 15 to 60 ms | 20 | 14 |
| 8 frames of a still scene | 20 | 20 |

- Here a "false alarm" is something that was listed in an untouched video. It is a fact, not a flag, and the screen
  gives its ordinary cause beside it. A recording with very uneven gaps, or of a still scene, is listed.
- The videos are generated, small and uncompressed, with flat grey frames. A phone's clip is compressed, so a
  repeated frame there may differ a little and is then not found. No own clip has been measured.
