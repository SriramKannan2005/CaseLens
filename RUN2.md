# Second long run, 31 December 2026

All eight items are built, on branch `build2`. `main` was not merged into or pushed, and is still at `92c6b78`.
No commit has a co-author line, nothing was force-pushed, and no package or model was added.

## Built

| # | Item | Commit | Whole suite, on that commit |
|---|---|---|---|
| 1 | Fault hunt: eight faults, each with a test (FAULTS.md) | `c779a13` | 1,668 passed, 1 skipped |
| 2 | Browser check of what OVERNIGHT.md left open, and four fixes | `cc9a210` | 1,672 passed, 1 skipped |
| 3 | Evaluation of the rules (EVALUATION.md) | `4bbaa2e` | 1,682 passed, 1 skipped |
| 4 | Measurement script for the picture checks on video | `233c7aa` | 1,693 passed, 1 skipped |
| 5 | Vehicle records | `a009e51` | 1,738 passed, 1 skipped |
| 6 | Procedure help on the examination forms | `20e384c` | 1,744 passed, 1 skipped |
| 7 | AI draft of how an examination was done | `5eb75b1` | 1,800 passed, 1 skipped, on the third run (see below) |
| 8 | Field lists for three more forms, no forms (FIELDS_PROPOSED.md), and this file | the commit that adds this file | in my closing message |

ForensiX was linked in every run, so none of its tests were skipped. The one skip is
`tests/test_evidence.py:160`: this Windows account may not create file links.

**Item 7 needed three runs of the whole suite, all on the same commit.** No test, time limit or code was changed between them.

| Run | Test groups at once | Passed | Failed | Skipped | Minutes |
|---|---|---|---|---|---|
| 1 | 5 | 1,799 | 1 | 1 | about 16 |
| 2 | 5 | 1,769 | 31 | 1 | 36 |
| 3 | 2 | 1,800 | 0 | 1 | 57 |

The failure in run 1 and at least 22 of the 31 in run 2 were screen tests that reached their 60-second limit. My
runner cut off the messages of the other 9, so their cause is not confirmed; they passed in run 3. The processor was
held at about 1.5 GHz during these runs, and loading the demo was just as slow on older commits. I do not know why it
was slow, and I did not change any power setting. On a slow computer these tests can fail again.

## What each item found or does

1. **Fault hunt.** The three that matter most: a failed DNA run could be hidden by taking the result back; taking
   back the DNA mark could open a blocked release; an examiner could take back the reviewer's rejection.
2. **Browser check.** Fixed: cut names, a custody log wider than the page, the timeline on narrow windows, and
   half-empty report pages.
3. **Evaluation.** The same person wrote the rules and the tests, and EVALUATION.md says so.
   - Custody flags: 1,300 of 1,300 planted faults found, 10 false alarms in 300 clean cases.
   - Court rules: 300 of 300 found, no false alarm in 400.
   - Release gates: all found, no false alarm.
   - Video facts: 100 of 100 found. 34 facts were listed in 80 untouched files (14 with an uneven frame rate, 20
     with a still scene). They have ordinary causes, and are not flags.
   - Faults that the rules cannot see are planted too, and counted as missed. EVALUATION.md lists them.
4. **Measurement script.** It ran from start to end on ten generated videos. No accuracy is reported from them, and
   the script refuses to print one. The frame scores stay switched off.
5. **Vehicle records.** Only in the demo case. No route is drawn. With no speed limit set, the check says that it
   was not run, and the demo sets none.
6. **Procedure help.** A fixed question for each field of a form. Nothing typed in a case reaches the search, the
   model or its log. It stays empty until you approve documents in `docs/sources`.
7. **AI draft.** The model sees only the names of the fields. CaseLens fills the gaps from the record.
   - I tried the real mistral:7b on all three forms. The first prompt failed: it wrote "A write blocker was employed"
     with nothing recorded behind it. Now every sentence needs a gap, and controls and results are not offered to
     the model. With the final prompt all three forms gave an accepted draft, one try each. That is not a measurement.
8. **Field lists.** Read from the published pages, each field with its source and page. Nothing was built from them.

## What was not checked

- Other browsers than Chromium.
- Real photographs and your own clips. No real data was used.
- The picture checks on real video. Nothing about their accuracy is known.
- Procedure help on your own documents. It was tried on one made-up guide.
- Whether a draft says the right thing about a field. CaseLens cannot check that, and says so on the screen.
- A released AI-drafted text in a downloaded PDF. Automated tests cover the report's text.
- The answer button of the procedure help in a browser with the real model. Automated tests use a stand-in model.

Checked in the browser (Chromium, test database): the vehicle map, the records in order, setting a speed limit and the
report's vehicle pages; procedure help on a made-up guide; and an AI draft from the real model, refused unedited, then
edited, approved, and read at 1280 and 390 pixels.

## Choices I made (the stricter reading each time)

- **DNA rules after the mark is taken back:** they stay, if the exhibit was marked at any time since its first result.
- **A failed run that was taken back** is named in one line, also in the report.
- **Measurement videos are not compressed,** because CLAUDE.md allows OpenCV only for reading. This is easier than
  real edited footage.
- **The map has no lines,** not even roads, because a road between two dots looks like a route.
- **Vehicle codes only** (`VEHICLE-1`). Plates and coordinates are refused.
- **The speed check never says "speeding".** It says "needs more than the limit", "does not need more than the limit"
  or "depends on the times". Its results are not flags.
- **Procedure help takes no free question,** only a field picked from the form.
- **An AI draft is refused** for a number, an unknown gap, a possible name or any word that could state a result. The
  word list also refuses some harmless drafts.
- **Only the examiner of the result can approve the text,** it must differ from the draft, and if it changes after the
  review, the release needs a new review.
- **An unapproved draft does not block a release.** It never leaves the screen, and the report says only that a draft
  was not approved.

More detail is in DECISIONS.md.

## Needs your decision

1. **`main`.** Before this run you asked me to merge `overnight-31dec` into `main` and push it if the suite passed. I
   merged it on this computer only (`37393e8`). Three screen tests hit their 60-second limit there and passed when run
   alone. Then this run's instructions said not to push `main`, so I did not. `build2` contains all of that work. Do you
   want `main` moved to `build2`?
2. **A false alarm in the custody flags.** A handover typed in after its receipt, with the same time, is flagged "Time
   with no recorded holder". A fix would remove a flag, so I left it. May I fix it?
3. **Measuring the picture checks.** May OpenCV write compressed copies, for this measurement only? Without that, the
   test is easier than real footage. Your clips are due by 15 January 2027.
4. **New forms.** FIELDS_PROPOSED.md ends with five questions. The first is which of the three forms to build, if any.
5. **An unapproved AI draft:** should it block the release of its result? I read your words as: the draft itself cannot
   go out.
6. **The test database** holds about 375,000 old event rows that CaseLens's own database users may not delete. Your
   MySQL admin user can.
