# Overnight run, 31 December 2026

**Later the same day, the owner decided:** video frame scores are switched off, video facts and a replaced
hash mismatch are in the report, and the step bar fault is fixed. Both strict comparison rules stay, and so
does the rule that a questioned print has its own exhibit. No licence is added here. See "After the
overnight run" in DECISIONS.md. The rest of this file describes the state in the morning.

All ten items are built, on the branch `overnight-31dec`, which starts from `92c6b78`. Nothing was merged
into or pushed to `main`. Every choice below was made without you, so please check the ones you care about.

## What was built

| Item | Commit | Whole suite on that commit |
|---|---|---|
| 1. Test database emptied, tests clean up | `8c1780a` | 1,469 passed, 1 skipped |
| 2. Forms in the report | `d3b25f6` | 1,478 passed, 1 skipped |
| 3. Fingerprint comparison register | `cc912f9` | 1,534 passed, 1 skipped |
| 4. Face comparison | `1528a25` | 1,540 passed, 1 skipped |
| 5. Demo case | `a144621` | 1,540 passed, 1 skipped |
| 6. Video module | `e2b2b21` | 1,578 passed, 1 skipped |
| 7. ForensiX code copied | `d2a843a` | 1,586 passed, 1 skipped |
| 8. Image scores | `4504877` | 1,597 passed, 1 skipped |
| 9. Document indicators | `72bc83c` | 1,615 passed, 1 skipped |
| 10. Video frame scores, experimental | `f0ebb2d` | 1,621 passed, 1 skipped |
| Correction to 8 and 10 after the browser check | `906a5b4` | tested with the next one |
| Correction to 7: ForensiX's log switched off | `97910af` | 1,623 passed, 1 skipped |

The one skipped test was skipped before tonight too.

**First runs that failed, and why**
- Item 5, four tests: they still expected the old demo with four exhibits. I corrected what they expect.
- Item 5, one more test in the next run: the demo's confirmation was missing. The likely cause is my own
  copy of the app, which was open on the test database and may have held the new case for a moment. I did
  not prove it. Seven demo loads at once all worked, and so did the full run after I closed the app.
- Item 6, one test: it listed the steps of the case page without the new "File checks".

No test was removed, skipped or loosened. One test that used JPEG bytes as "a file that is refused" now
uses GIF bytes, because JPEG images are accepted since item 8.

## What came from ForensiX

`forensix/` holds the image pipeline, the document pipeline and five small shared files, copied from commit
`1b079a3`. `D:\forensix_ai` was only read. The two calls to language models were removed, and the
requirements file was cut to six packages. Everything else in those files is unchanged. The runner
`forensix/caselens_run.py`, the screens and all words shown are new. The model and the Python environment
are on this computer only, not in Git. The search for keys, passwords, e-mail addresses and personal paths
found none.

## Look at these first

1. **The image model is not usable on drawn pictures.** Plain grey test frames that nobody had changed
   scored up to 1.00, above the strict setting. The page now says beside each image and frame if it is not
   like a photograph. Be careful before you show these scores in a demo.
2. **"Saved again" in a PDF is often harmless.** Three published PDFs got that indicator only because they
   were saved for fast web view. The page names that cause.
3. **Known gaps in the ForensiX document code**, found by an automated review and listed in
   `forensix/README.md`: a later signature can hide a change made after an earlier one, and one Word check
   can stop without saying so. I did not rewrite the code. Its process is limited to 4 GB and 300 seconds.
   The review also named the code that opens pictures inside documents. CaseLens switches that part off, and
   I confirmed on a real PDF that it opens none.
4. **An older screen fault, not fixed.** If you click a step while a case is still loading, the step bar
   moves but the page does not. Clicking another step puts it right.

## What was checked in a browser

At 1366 pixels, in Chromium, on the test database: the new demo, its overview, the comparison register, the
DNA form with the rerun line, "No examination form was used", a downloaded report PDF (its text was read),
and "File checks" with a generated video, image and PDF and the real ForensiX.

**Not checked in a browser:** typing a new comparison, a face outcome or a candidate list; the hidden outcome
while only one examiner has saved; an own clip after it is added; AVI videos; Word, Excel and PowerPoint
files; a real photograph; taking a bookmark back; "File checks" on a computer without ForensiX; other
browsers; the layout of the PDF pages. Narrow windows were only checked for sideways scrolling, at 900
pixels, on one page. Automated tests cover most of these, but not how they look.

No real photograph, video or document was used as test evidence. The three published PDFs in point 2 were
standards that I had downloaded as sources. They were only read.

## Choices I made

The reasons are in DECISIONS.md, under "Overnight run".

**Test database**
- 220,123 custody rows were deleted. The `event` rows stay, because no CaseLens user may delete them.
- Each test run lists only its own cases.

**Forms and comparison**
- Explanations in the report are shown as they stood at the release. Later ones are only counted.
- The rerun line names controls only. A replaced hash mismatch is named on the screen, not in the report.
- An outcome is hidden from everybody until both examiners have saved.
- Both examiners give an outcome for every candidate and every reference that was shown.
- Any result on an exhibit with a questioned print or face must list the comparisons it covers.
- If the examiners disagree, the reviewer must give a written reason to release.
- A description changed after approval needs a new review.
- Case codes need a digit. Words such as "rank", "score", "percent" and "match" are refused in candidates.
- The face label stands beside every outcome, also an exclusion.
- The demo has eight exhibits and takes about 13 seconds to make, instead of 9.

**Video facts**
- Videos, images and documents share one step, "File checks". A case holds simulated files or your own
  clips, never both.
- Only exactly equal frames count as repeated. Gaps are listed from 1.5 times the usual interval, and jumps
  from 1 second. These are descriptions, not measured limits.
- AVI has no frame times, so that check says "cannot be checked".

**ForensiX, images, documents and frames**
- It runs on the processor, not the graphics card, and refuses any model file but the one that was measured.
- Its verdict, overall score and strengths are never shown or stored.
- An image must belong to an exhibit and is always simulated. The picture itself is not drawn on the page,
  because the browser would receive the original with its metadata.
- The error rates stand beside every image score, as counts. For frames they are not repeated, because they
  do not hold there.
- Each document indicator stands beside an ordinary cause. The wording of the causes is mostly mine.
- Pictures inside documents are not scored.
- Up to 12 frames of a video are scored, with no average or total.

## What needs your decision

1. **Merge:** do you want this branch in `main`, all of it or up to a certain item?
2. **Old event rows:** about 275,000 are left in `caselens_test`. Removing them needs your MySQL admin user.
3. **Hash mismatch in the report:** should the report also name an earlier version that was replaced because
   of one?
4. **Strict readings:** do you want to keep "both examiners for every candidate" and "a written reason when
   they disagree"? Neither was in your rule in those words.
5. **Exhibit with a questioned print:** a result from another discipline on it needs its own exhibit, such as
   a lift. Is that right for your lab?
6. **Item 4e:** should any file check go in the report? Tonight none does.
7. **Frame scores:** keep them, or hide them until they are measured on your clips?
8. **ForensiX:** it has no licence file. Do you and the team want to add one? And who fixes the gaps in
   point 3 above?
9. **The step bar fault** in point 4 above: shall I fix it?

Not built, as you asked: procedure help, AI draft, post-mortem, toxicology, ballistics and vehicle routes.
