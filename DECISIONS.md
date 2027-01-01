# Decisions

Choices made while building, with the reason. "You" means the project owner.

## M1: storage, hashing, custody

- The GitHub repository uses SHA-256 object format, so the local one does too (your choice).
- `file_path` was added to custody entries, relative to the case folder (approved).
- A test-only database user can alter and delete rows in the test custody log only (approved).
- The latest chain hash is saved in `<case_id>.anchor.json` outside the database (your rule).
- Saving that file is retried for up to 5 s if another program has it open (28 December 2026). Before,
  one refused save left the log one entry ahead of the file, and the case failed its checks for good.
- Nothing is appended to a log that fails its check, so damage is not hidden.
- Recovery after a stop between the two saves (approved 30 December 2026): a pending file holds the
  hash of the one entry about to be saved, and is written before it. Written afterwards, it could
  only repeat what the database says, including an entry somebody else added.
- The pending file also says whether a recovery has begun, so that a stop during the recovery cannot
  finish an entry without a `RECOVERED` note.
- Every save takes the case lock. A problem is reported only if it is still there while nobody else
  holds the lock, so a save in another window is not mistaken for damage. An import now holds the
  lock on the log's own connection, because its entries take the same lock.
- Someone who can change both the database and the anchor folder can still rewrite history.
- `.env` is read by a few lines of our own code, to avoid a package.
- One file has one name: other spellings and links are refused (from security review).

## M2: import and clocks

- Offset range: smallest difference - 10 s to largest + 10 s; each corrected reading +/-5 s (your rule).
- Differences spread over 20 s: the source's times are unknown, not widened (your rule).
- All or nothing import. Events are inserted but not committed, files are recorded on a
  second connection, then events are committed.
- An offset from one shared event is applied but shown as "unchecked" (your rule).
- One import per case at a time, using a MySQL named lock (from security review).
- Local times that daylight saving makes impossible or doubled are bad rows.

## M3: contradictions

- Each event is "within" or "throughout"; clock readings are "within" (your rule).
- Exactly the travel time counts as possible; one second less does not.
- Same place is consistent, even with an unknown time: no travel is needed.
- Missing travel time is GAP, even for overlapping "throughout" periods.
- Subject `unknown` is never compared. Travel time must be at least 1 s.
- Results are computed when asked and not stored.
- Stored events are compared with the evidence files on every read, because the app
  user can add rows. Any failed check withholds findings.
- **Changed from the approved plan:** events imported before time kinds are not judged.
  The security review found that empty time kinds switched off the file check, so the
  review now withholds findings and asks for a new import. The typer itself still
  gives GAP for an empty time kind. Only old test rows are affected.
- Control and hidden direction characters are refused at import and escaped in output.
- `migrate_m3.sql` adds the unique key in a second statement, so old duplicate test rows
  cannot stop the new columns being added.

## M4: speed check

- Speeds are in km/h. A claim touching the range at one value counts as overlap (UNDETERMINED).
- The claim, distance and error come from `case.json`; the video is recorded in custody like any file.
- The test video is written by our own uncompressed AVI writer, so OpenCV stays read-only.
- Frames are written top-down: bottom-up uncompressed AVI crashed OpenCV 5.1.0.
- OpenCV reads a private temporary copy of the bytes that passed the hash check.
- `opencv-python-headless` (no window code) is the OpenCV package used.
- Speed results are computed when asked and not written to the custody log.

## M5: screen

- Streamlit usage statistics and the email prompt are turned off; it listens on 127.0.0.1 only.
  The screen also refuses to show anything if its address is set to anything else.
- Findings and the speed verdict are withheld when any check fails. The timeline is then
  labelled NOT VERIFIED.
- Both frame sliders start at 0, so no verdict appears until frames are picked.
- Text from case files is shown as plain text or in tables, never as Markdown.
- The claim and distance are read from the case file and cannot be edited on screen.

## M6: evaluation

- Contradictions are reported three ways: offset ranges (the method), one median offset
  with no ranges, and uncorrected clocks.
- Stress runs go outside the assumed noise on purpose, so that failures show.
- Speed claims are built as multiples of the known speed. A false verdict is SUPPORTED
  for a false claim or CONTRADICTED for a true one. UNDETERMINED is counted, not hidden.
- Frame picks are simulated from the true frames with a seeded error.
- The one method known to go undetected is run and reported as a miss.
- The speed rule was left as written although one video within +/-1 frame picks fell
  outside its range. Changing it is your call.

## After the first review

- The speed rule stays at +/-1 frame per mark (your decision). +/-2 is an evaluation-only
  setting, run on the same videos and picks.
- A planted conflict answered `GAP` counts as not detected. The earlier "missed
  contradictions" column counted only conflicts called consistent, so it showed 0 where
  the method had not found 92 and 191 of 400. The labels and rules did not change.
- The second baseline applies the median of the shared differences with no range, even
  when they disagree; with no shared event the time stays unknown. It replaces the
  "middle offset" mode, which inherited the method's refusal and so was not independent.
- A `SOFT` pair answered `HARD` is counted as "overstated". The false-contradiction count
  only covered pairs expected to be consistent or `GAP`, which hid this.
- The planted cases were left as they are, although they cannot show false
  contradictions near the boundary. Adding such cases would change expected answers.
- A speed result is recorded when **Check speed** is pressed, not on each slider move,
  and is not shown if it cannot be recorded. It goes in the existing `action` field, so
  the hashed form of older entries does not change and no SQL is needed. Pressing again
  records again. The actor is `analyst`, as for import.
- A crash in OpenCV cannot be caught in Python, so frames are decoded in a second
  Python process and passed back in a temporary `.npy` file (`allow_pickle=False`).
  This imports numpy directly; it was already installed as part of OpenCV.
- Bottom-up uncompressed AVI is also refused from the header, to give a clear reason.
  The check reads only the usual AVI header layout; anything it misses still meets the
  separate process.
- A negative best gap is reported as the actual overlap of the two time ranges, which is
  not always the gap with its sign removed. If one record is a single moment inside the
  other's period, the overlap is 0 s, so the text says the time falls inside the period.
  The labels and the gap values are unchanged.
- The display zone is an optional `timezone` in `case.json`, not taken from the sources,
  which may differ. It applies to the screen and the review command; storage, rules,
  hashes and the import report stay in UTC. A zone with clock changes shows its UTC
  offset on each range. Generated cases declare `Asia/Kolkata`.

## Near-boundary set (27 December 2026)

- Added as a separate set with its own seeds (from 1000). The original cases are
  byte-identical and no rule changed.
- True gaps run from -60 to +60 s around the travel time in steps of 5 s, for each pair of
  the three clocks: 75 pairs a case.
- The key holds the true gap and travel time and no label. Travel is possible when the
  true gap is at least the travel time. `SOFT` and `GAP` both count as no firm answer.
- Uncorrected clocks are left out of this set: offsets of minutes swamp a 60 s margin.

## Speed rule for real footage (decided 27 December 2026)

- **+/-2 frames per mark will be the main speed rule for real footage.** This was decided
  before any real footage was recorded, so no real result influenced it.
- Simulated results keep +/-1 as the main rule, with +/-2 reported beside it.
- numpy is an approved dependency. It is installed with OpenCV.
- Built the same day: see the next section.

## Own speed clips (27 December 2026)

- One exception to "simulated data only", approved by you: speed clips you record, marked
  `"data_origin": "own experiment"` in `case.json`. Any other unmarked data is refused, and
  so is a case marked as both.
- Such a case holds only the clip, because the approval covers only speed clips. It has no
  events, so "already imported" is now read from the custody log as well.
- The label comes from a `case.json` that still matches its recorded hash. If it does not,
  the label is DATA TYPE NOT VERIFIED. Before a case is open it is NO CASE OPEN; it used to
  say SIMULATED DATA, which would be wrong above an own clip.
- +/-2 frames per mark (your rule); simulated video keeps +/-1.
- **Variable frame rate: the stored frame times are used, not refused.** OpenCV's times
  were compared with known times on made-up uneven clips: exact in MP4 and MOV (H.264,
  H.265, 10-bit H.265). Its frames-per-second figure was not: 22 for a 30 frames/s clip
  with frames missing. H.264 in AVI and raw H.264 gave wrong or no times, so only MP4 and
  MOV are accepted. No real phone clip has been tested yet.
- The +/-2 frames are taken as the times of the actual neighbouring frames, so a gap near a
  mark widens the range. At an even rate this equals (frames +/- 4) / rate. Without those
  neighbours the answer is UNDETERMINED, since assuming their times would assume a rate.
- Own results are logged as `OWN SPEED` and reported in their own section of EVALUATION.md.
- Fixed on the way: the import report showed the video's file name as the case name.

## Added scope (approved 27 December 2026)

- Five features may now be built, in this order: next-evidence suggestions, report builder,
  knowledge base with scene checklist, scene entry screen, similar simulated past cases.
- The report builder was "proposed only" before. Everything else on that list stays there.
- The knowledge base (feature 3) may use a local model through Ollama, over PDFs you
  approve. This replaces "no LLM". The other features use rules only.
- Each feature is planned, approved, built, tested and pushed before the next.

## Next-evidence suggestions

- Worked out from the records, offsets and numbers behind a result, not its wording. Shown
  on the screen only, not stored, and withheld when any check fails.
- "Wide" means a "within" range over 10 s, because the reference clock's own reading error
  leaves 10 s. Shorter ranges, single moments and "throughout" periods are never asked to
  be narrowed (your rule; the 10 s limit is my definition).
- More shared events cannot narrow a corrected time: the offset range runs from the smallest
  to the largest difference, so it only grows. A second one is suggested only as a check.
- The travel time advice gives no thresholds and says to re-measure without looking at the
  result, so that nobody measures towards an answer (your rule).
- A claim narrower than the measured range is not questioned; the screen says that, with
  these marks, the footage cannot support it (your rule).
- A new case id does not link to the old custody log. This is stated, not solved.

## Report builder

- The report is a PDF (your change; it was one HTML file before). The HTML page is still built,
  and Edge or Chrome on this computer prints it without a window. Nothing is installed for this.
- The recorded hash covers the PDF as downloaded. Printing the same case again gives a file
  with another hash, because the PDF holds its own build time.
- streamlit-pdf 2.1.0 (Apache-2.0, no other packages) shows it. All its files come with the
  package, so it works offline. It has no download button, so there is one directly above the
  pages, shown only if the viewer accepted the PDF.
- The PDF is read back, and refused if a page lacks the data label or the failed-check notice.
  Only then is its hash logged, so a failed print leaves no `REPORT` entry.
- Findings now come before the hash tables. Table columns have fixed widths, so long text wraps
  in its cell and no table is wider than the page.
- Every recorded speed attempt is listed, so choosing only a favourable one would show.
- A speed result that no longer matches its log entry fails the checks, worded without a
  cause: file, log or software version (your rule).
- The commit id says "with uncommitted changes" when the code differs from the commit, and
  "unknown" without Git or when the code only sits inside another project's repository.
- The hash is in `file_hash` of a `REPORT` entry; no database change was needed.
- Custody log times are in UTC, the form that is hashed. Event times use the case's zone.
- The screen stops offering an earlier report once the case, its log or its checks change.

## Knowledge base, part 3a: sources and search

- pypdf 7.4.2 (BSD licence, no dependencies) and mistral:7b are approved. `docs/questions.csv`
  may be committed; PDFs may not.
- Approvals use the custody log table under the reserved id `knowledge-base`, so no database
  change was needed. The logged path names the document, so a damaged newest version cannot
  let the old one back into search.
- Approved PDFs are copied to `docs/sources/approved` under their hash, so replacing or
  deleting the original cannot lose an old version.
- The index is rebuilt in memory from checked text on each search. There is no index file to
  go stale or be altered.
- Questions become plain words before search (your rule). Each is quoted for FTS5 and passed
  as a parameter.
- Ligatures are mapped one by one. Unicode's general conversion would also turn a raised 2
  into a plain 2 and change a meaning.
- One result per page, from passages of 150 words that share 30 with the next.

Decided for part 3b (your rules):

- Verified quotes come first. The model's own words are apart, labelled "model's summary, not
  checked". A quote counts only from 8 words, after the normalisation in the README.
- The model's name and digest are recorded with every answer; temperature 0; localhost only.
- Of the 30 questions, 10 are for tuning, in `docs/questions.csv`. You keep the 20 held-out
  ones outside the project and give the path only for the final run, after search, prompts
  and model are fixed. They are reported separately.

## Knowledge base, part 3b: answers with checked quotes

- A quote is checked against the passage the model was shown, which is stricter than its
  page. A quote that cites the wrong passage does not count, even if it is right elsewhere.
- Without a checked quote no summary is shown, because nothing would stand behind it.
- In a trial on made-up PDFs, mistral:7b changed "Package" to "Pack" inside a quote. The
  check refused it and the answer was "not found". The rule was not loosened.
- The Ollama client uses a plain connection to 127.0.0.1, since Python's usual one obeys
  proxy settings. The model's digest is read before and after each answer.
- Evaluation reports name misses by line number only, so held-out questions are not copied
  into the project. Every completed run is logged with the report's hash.
- Nothing has been tuned. Prompt, passage size and number of passages are first choices, and
  the owner's PDFs and questions have not been used.
- Fixed after an automated security review of 3a: a very long run of letters made the
  hyphen rule extremely slow, and printed page labels in a crafted PDF could be huge.

## Knowledge base, part 3c: checklist

- "Verified" is worked out on each read and never stored: a confirmation must exist for the
  document's current version, and the quote must still be on the page.
- A quote is checked when an item is added as well as when it is confirmed, so a typing
  mistake shows at once.
- A confirmation is tied to the version that was on screen. If another was approved in the
  meantime it is refused.
- Names are typed and not checked, because roles and accounts are out of scope.
- Withdrawing was added beyond the plan: a verified item found to be wrong needs a way off
  the list. The log keeps everything, and names the item, so a damaged withdrawal does not
  bring it back.
- Case and device types were free words at first. They are now fixed lists approved by the
  owner, so an item cannot be missed at a scene over a spelling. Records from before are never
  rewritten: a type not on the list makes its item unverified, and no near match is guessed.

## Scene entry screen

- A scene can start before any import, under the same case id (owner's rule). `imported` is
  kept apart from the checks: no import yet is not a failure, but events that are missing
  after a finished import are.
- An own experiment cannot be imported into a case that has a scene, since scenes are
  simulated only and the two kinds are never mixed.
- Each list that was shown is kept with its items, quotes and versions, so the record does
  not change when the checklist does.
- Items about a device are listed once per device, so one mark cannot stand for two phones.
  Devices cannot be removed, because a number used again could inherit another's marks.
- A mark names the earlier mark that was on screen. If another window marked the item since,
  it is refused. Imports and scene entries of one case share a lock.
- A damaged scene file or photo is a failed check like any other, so findings are withheld too.
- Photos are never opened. That avoids another decoder and any use of their metadata. The
  original file name is not recorded either, since phones put dates in it.
- Scene entries are not timeline events: their time is when they were typed.
- `software_version` moved to its own module to avoid an import loop.

## Screen redesign

- The data label sticks to the top while scrolling, with a hazard-tape edge, so its meaning
  does not depend on colour alone.
- No colour is given to HARD, SOFT or GAP: a colour could suggest that someone is at fault.
- The theme uses fonts already on the computer. Nothing is loaded from the internet.
- The page's own style is fixed text. Text from a case file is never put into HTML.
- The demo is generated and imported on each press by the existing generator and import code.
  Nothing about it is written by hand, and the answer key is not read by the screen.
- The folder of a case is asked for, not stored: recording it would have changed the custody
  code. A demo case's folder has a fixed place, so it can be filled in.
- A new scene refuses an id that already has log entries, so that it cannot open another
  case by mistake.
- The overview only counts what the checked review already holds. After a failed check even
  the number of events is withheld there.
- It never shows "0 of 0" scene items, which would read as finished work: it says that there
  is no scene, or no items.

## Separate demo database (30 December 2026)

- Demos can run in a database of their own (owner's decision). It is optional: the demo buttons still
  work in the main database.
- It is a switch in the environment, set by `python -m caselens.demo`, so that every command and the
  screen use it in the same way.
- It has its own data folder. Both databases hold a log called `knowledge-base`, and they would
  otherwise overwrite each other's saved hash and fail the check.
- Without the demo database nothing starts, because a demo in the main database by mistake could not
  be removed.

## Exhibits and custody checks (step 1 of the wider scope)

- 28 December 2026: CaseLens now covers all forensic exhibits (owner's decision). Feature 5, the
  rest of the screen redesign and further work on the PDF report are paused. The PDF report was
  committed as it stood, by the owner's choice, and does not include exhibits.
- Exhibits use the case's existing custody log. The details are in a file whose hash is in the
  entry, as for scenes, so no database change was needed and a changed file is a failed check.
- Adding an exhibit is also its "collected" event, so the same facts are not typed twice.
- A correction is a new entry that names the one it replaces. The checks use the correction, and
  the history shows both. An event entered by mistake is corrected to "entered in error".
- Times are typed in Asia/Kolkata or UTC, chosen for each exhibit. Neither has clock changes, so
  no typed time is ambiguous. A time can be recorded as not known.
- Simulated exhibits only, like scenes.
- The custody checks are fixed rules over one exhibit's record. Events are taken by their recorded
  time, not by the order they were typed, so a paper record entered late is not flagged for that.
  For equal times see "Evaluation of the rules".
- Without a named carrier, any time between a handover and its receipt is flagged, however short.
  No tolerance is hidden in the code. Names are compared without regard to capitals and spaces, and otherwise exactly.
- A flag about the time without a holder, the order or the lab limit is never worked out from a
  time that is not known. The unknown time gets its own flag instead.
- An exhibit that changes hands unsealed is flagged under the seal check.
- "Late" means strictly more than the limit the user set. Without a limit the screen says that
  lateness is not checked, so silence is not read as "in time".
- The exhibits demo is entered through the same code as on the screen, so its flags are worked out,
  not written. Its 24 h and 48 h limits are made up and say so. A test checks that it covers every
  check and that one exhibit has no flags.
- Amber means "needs explanation" and nothing else (owner's decision, 30 December 2026). It always has
  words and a triangle with it. A flag with an explanation is grey. HARD, SOFT and GAP still have no
  colour. The data label used to be yellow and is now grey with black and white stripes, so that amber
  has one meaning.
- The custody chain takes its breaks and trips from the custody checks, so that the drawing cannot say
  something else than the flags. A test compares the two on 1,500 random records.
- The chain, cards and flags are HTML made in one module, which escapes all typed text. Icons are drawn
  by the style, because Streamlit removes SVG from HTML.
- A backup (owner's decision, 30 December 2026) is a plain folder with a list of hashes, so it can be
  read without CaseLens. It is refused inside the project, where it would be lost with the originals.
- The backup check also reads the custody logs, because a copy of a file that was already changed
  matches its own list. It restores nothing: writing over evidence files is left to a person.
- Holders are picked from people and places registered in the case (owner's decision). Each name is
  an entry in the custody log. The code refuses any other name, not only the screen. Entries made
  before this keep their typed names. Exhibits are collected and carried by a person, not a place.
- A registered name can be retired or replaced by a new entry (owner's decision, 30 December 2026). A
  replacement is the same holder written another way, so the checks treat both names as one. It must
  be a name that nobody else has or had. Merging two registered holders is refused, because it would
  say that two people were one and could remove a flag. A name still in use cannot be retired without
  a replacement, because the exhibit could then not be handed over by the one who holds it.
- A replaced name also changes in the wording that ties an explanation to its flag. The kept file and
  the person's own words do not change.
- A handover can name a carrier, who then has the exhibit until the receipt. The owner's rule:
  transit is normal if the named recipient gives the receipt, the seal matches and it is within the
  transit limit the owner sets. If any of these is not met, the trip is flagged. With no limit, the
  time is shown and not flagged for its length. Without a carrier, the old flag stays.
- "The seal matches" means that the handover and the receipt have the same number and neither has a
  seal flag. An exhibit opened and resealed on the way is therefore flagged.
- The receipt may say that the exhibit came from the giver or from the carrier.
- An explanation is a new custody event with a name and time (owner's decision). The checks never
  read explanations, so one cannot clear a flag, and the flag counts do not change.
- An explanation is tied to the flag's kind, entries and exact wording. A flag that says something
  new, for example after a correction or another limit, starts without an explanation. The old one
  stays in the history. Rewording a flag in the code would also unmark older explanations.

## Stage 3 of the screen, step 1: home (30 December 2026)
- Colours, chosen by the owner, mean the same on every screen: blue for cases, teal for exhibits,
  violet for scenes, green for done, and amber only for "needs explanation". No red for a finding.
  A failed check is dark with words. A colour never stands alone.
- The icons are our own SVG drawings. Streamlit removes SVG from HTML, so the style sheet holds
  them. Nothing is loaded from the internet.
- A recent case's status is never stored. It is worked out by the same checks each time, so a
  changed file shows on the card at once. Three cards keep this to a fraction of a second.
- A case whose evidence folder is not known is not called failed, because nothing was checked.
- "Checks passed" means the custody and file checks. It says nothing about the findings.
  (Replaced on 30 December 2026: the words are now "Files and log passed".)
- Technical things are under "Advanced": case ids, folders, the exhibits demo, the knowledge base
  and the note about the separate demo database.
- "Try the demo" makes one case with the records and the three exhibits (owner's decision). All
  exhibit times move by 28 days, to the day of the records, so every gap and flag stays the same.

## Stage 3 of the screen, step 2: case page (30 December 2026)
- The step bar replaces the tab row and the sidebar. A step's state is worked out from the review
  that was just checked, never stored. After a failed check, no step shows a number.
- "Done" means that there is nothing left to do there, as far as the records show. A scene with an
  empty list needs attention, because an empty list is not "nothing to do".
- A report counts as done only until something else is recorded in the case.
- Warnings are dark grey, not Streamlit's yellow, because amber has one meaning. The box for failed
  checks is dark, not red.

## Stage 3 of the screen, step 3: the other screens (30 December 2026)
- Every screen has the same parts: a coloured heading, cards, an empty state that says what to do,
  and the technical text, tables and hashes under "Details". The wording under "Details" is the same
  as before the redesign.
- The timeline draws the range of each record, never a point. A very short range is drawn a little
  wider and the legend says so. Records without a time are listed beside it, not left out.
- The two records of a conflict are drawn alike, and no word or colour says which one is wrong.
- After a failed check the custody log's entries are marked NOT VERIFIED and only listed. A speed
  entry in the short list does not repeat its result.
- On the scene screen green is only for "collected". "Not found" and "not applicable" are plain.
- The note that a checklist may be incomplete stays in view, outside "Details".

## Stage 4: order and conditions (30 December 2026, owner's decisions)
- Order: the report with exhibits, image checks through ForensiX, video facts, picture checks on
  video, their results in the report, then documents if there is time.
- Image checks wait until the owner confirms that the team agrees. ForensiX runs from a copy in
  `D:\forensix_run`, outside Git and without `.env` or keys. The original is never changed.
- CaseLens may open an image and read its metadata only if it was added as an exhibit for analysis.
  Location data is never shown or stored. Scene photos are still never opened.
- Image scores are shown with both measured settings and their limits. They are never a pass or
  fail, and never part of a flag.
- The owner may film ordinary clips for the video module: no people, number plates, documents or
  screens. They are labelled OWN EXPERIMENT DATA and reported separately.

## Exhibits in the report (30 December 2026)
- The report shows every custody entry of an exhibit, corrected ones included, in the order entered.
  The flags come from the same checks as on the screen, run again on the entries that count.
- A flag says NEEDS EXPLANATION or EXPLANATION RECORDED in words, because the report has no colour.
  An explained flag keeps its number, wording and question.
- An explanation of a flag that has changed since is still listed, and the report says that the
  flag is no longer shown.
- "No flags" is followed by what that does not mean: the entries can agree and still be untrue or
  incomplete.
- Any failed check withholds the exhibits too, even when the exhibit files themselves are sound.
- A case with only exhibits can have a report. It says NO EVIDENCE IMPORTED, not CHECKS FAILED.

## What "passed" covers (30 December 2026)
- The report said ALL CHECKS PASSED while exhibit flags were open. It now says FILES AND CUSTODY LOG
  PASSED, followed by the number of flags that need explanation. The home cards, the case header,
  the custody step and the overview say the same.
- An explained flag is not in that number, but it stays in the report and in the total.
- With no exhibits there is no flag count, because nothing was looked at.

## Video checks: how they are tested (30 December 2026, owner's decisions)
- Every clip goes through the same encoder and settings: the untouched controls and the copies with
  planted faults. False alarms on the controls are reported.
- 6 clips are for setting thresholds and 4 for testing. They are chosen before any result is seen.
  Nothing is ever tuned on the 4.
- The thresholds are written down before the test run.
- Every result says that it comes from one phone, 10 clips and faults planted by our own script, so
  it does not show how real edited footage would be judged.

## New dates, and one fixed limit (30 December 2026, owner's decisions)
- The deadline is 31 March 2027 and features freeze on 15 March 2027. These replace 13 and 6 January.
- "Never suggest a limit" has one exception: 48 hours from collection to the FSL, for an exhibit
  marked "for DNA examination". It comes from Kattavellai @ Devakar v State of Tamil Nadu, 2025 INSC
  845, paragraph 44, direction 2. CaseLens claims no legal compliance.
- The target for filming the 10 clips stays 4 January 2027. Picture checks may use clips that arrive
  by 15 January 2027.

## Custody rules from court directions (30 December 2026, owner's decisions)
- They are built before the video module. The source is Kattavellai @ Devakar v State of Tamil Nadu,
  2025 INSC 845, 15 July 2025, paragraph 44, read in the copy on the Andhra Pradesh High Court's
  site. That copy was not compared with the Supreme Court's own file.
- Direction 3 is about DNA samples, so "held pending trial or appeal" is offered only for an exhibit
  marked "for DNA examination".
- Samples collected before 15 July 2025 in India get neither flag, because the directions apply
  "henceforth". The screen and the report say so.
- The reason for a delay belongs in the case diary. CaseLens asks for its reference and cannot look
  in the diary. A typed explanation does not stand in for it.
- A missing receiver confirmation is shown and counted, but is not a flag.
- These are checks on what was recorded. They do not show compliance with the judgment.
- If the collection time is not known, neither check is run, because it cannot be said whether the
  sample is from before the judgment. The screen says so, and the unknown time has its own flag.
- An explanation without a case diary reference still marks the 48-hour flag "explanation recorded".
  The missing reference is shown under it as "not recorded".
  So that it cannot look finished, those flags are counted beside "need explanation", on screen and
  in the report, and the Exhibits step stays open. Not amber: amber is only for "needs explanation".
- The demo has a fourth exhibit for these rules. It now has 10 flags, 9 of them without an explanation.
  The phone is not marked as held, because only an exhibit marked for DNA examination can be.

## Lab workflow (30 December 2026, owner's decisions)
- It comes before the video module and is built in three parts: request to seal check with a draft
  letter; examination, review and release; the lab section of the report.
- Gates block only the release of results. What happened can always be recorded, even out of order.
- Open flags do not block release. Their count is shown beside it.
- Roles are labels, because there is no login. One person using two names cannot be detected.
- Unreleased results and examination notes stay out of the report. A released result that is
  corrected stays visible as "superseded, new version not yet released".
- The draft letter follows "Guidelines for Forwarding Crime Exhibits", Forensic Science Laboratory,
  Government of NCT of Delhi, printed pages 13 and 45 (file dated 31 May 2016). Page 13 is in guidance
  that covers poisoning cases; page 45 is general. It is not an official form, other laboratories may
  differ, and no compliance is claimed.
- Page 45 also asks for exhibits within 7 days of collection. This is not a check, because CaseLens
  does not suggest limits.

### Part 1: request to seal check (30 December 2026)
- The seal number in the letter is the one recorded at the time of submission, so a letter built late
  does not show a seal that the lab put on.
- Decisions of the desk are ordered by their own times, not by when they were typed. A return entered
  late does not undo a later acceptance.
- A question can be recorded before any exhibit exists.
- A question or submission taken back keeps its number, and the number is not used again.
- An unused Lab step reads "Not used" and does not count as open.
- The report gives the number of lab entries and says that it does not show them yet. That is part 3.
- The demo has 2 questions, 2 submissions and 4 decisions. EX-3 has no question, was returned, and has
  no trip back recorded. This changes none of the demo's 10 flags.

### Part 2: examination, review and release (30 December 2026)
- An approval and a release name the log entry of one exact version, so a corrected result needs both again.
- The second-person rule covers the named reviewer or releaser and the name typed with the entry. It
  compares them with everyone assigned to the exhibit and everyone who gave or typed its notes or
  results. Corrected entries count, or a correction could make room for a review.
- The rule is checked again at the release. A reviewer who works on the exhibit after approving it no
  longer counts as a second person.
- The reviewer may also release. The owner's rule asks for a second person, not a third.
- A released version, its approval and its release cannot be changed or taken back. The result can be
  corrected, which makes a new version. An exhibit returned after a release does not undo the release.
- Results and notes keep their spaces and line breaks. Hidden characters are refused, not removed.
- The demo has one released example result on EX-1, and an assignment and a note on EX-4. EX-2 has no
  assignment, note or result. This changes none of the 10 flags.

### Withdrawing a release (30 December 2026, owner's decision)
- A withdrawal is a new entry that names one release. The release stays in the history.
- Reviews from before a withdrawal no longer count, and they stay locked. If an old review could be
  corrected, the correction would pass as a new review.
- A new review or release cannot have a time before the withdrawal. Unknown times are not compared.
- The second-person rule holds for a withdrawal as for a release.
- Withdrawing a version does not bring an earlier released version back.

### Part 3: the lab section of the report (30 December 2026)
- Only released results and notes are shown. An unreleased newer version, its review and the reason for
  its correction are left out. That it exists is said, because the owner asked for the mark
  "superseded, new version not yet released", and other unreleased results are counted.
- Reviews entered after the last release or withdrawal of a version are left out too.
- Notes are released with a result on the same exhibit, as they stood then. The reviewer approves the
  result, not each note, and the release form says that the notes go with it.
- A note corrected or taken back after a release stays in the report as it was released, and is marked.
- Questions, submissions, desk decisions and assignments are shown before any release. The rule about
  releases covers results and notes.
- The custody log at the end of the report still lists every lab entry by kind, name and hash, without
  its text.

### Planned vehicle records (30 December 2026)
- GPS records will name made-up places like the other logs, not raw coordinates. Nothing is built.

### Lab examination forms, row 1: engine and DNA (30 December 2026)
- A form is saved inside its result, not as an entry of its own. An approval names one entry, so a form
  outside it could change after the approval. Each result also keeps a copy of the form definition.
- The control rule is the owner's. The FBI guidance (July 2025) says in 9.6.1 that control results must
  meet the laboratory's guidelines for all reported results, and on page 47 that the laboratory's own
  procedures cover samples processed beside a failed control. It sets no automatic block. Only the
  guidance document was read, not the standard itself.
- A DNA result could avoid the rule by having no form. So an exhibit marked for DNA examination needs a
  form before a release, and a correction keeps its form. An exhibit that is not marked is not caught:
  CaseLens does not guess that typed text is a DNA result.
- "Quantity" is not marked as needed, because 9.4 allows exceptions. "Limitations" has no source for DNA,
  so the form does not have it.
- Calibration is overdue if the due date is before the date of the result. The due date itself is not
  overdue. Without either date the screen says that it was not checked.
- Explanations of form flags are lab entries. They are not counted with the custody flags of an exhibit.
- Until row 3 the report shows the released conclusion and says that its form is not shown yet.
- Form fields use our own short names with a clause and page, and copy no text from a standard.

### Lab examination forms, row 2: fingerprint and digital (31 December 2026)
- Each is a data file. The engine got one new type of field, "match", because a hash mismatch is neither
  a control, which would block, nor plain text, which would not be flagged.
- All page numbers are those of the PDF. In NIST SP 800-101r1 they are 10 more than the printed ones.
- ASB 188 was read as the draft for ballot 03. It defines the surface and orders the techniques by it, but
  does not say that the surface must be recorded. The words "based on a draft standard" are in the
  field's own label, so they show wherever the field does.
- ASB 167, 4.3.1 c says that it does not cover the limits of development or enhancement techniques. So
  the field is called "Limitations of the examination, not of the development method".
- The table on page 7 of the SWGFAST standard counts only suitable prints. "Prints recovered" also cites
  3.9.3.1, which covers unsuitable prints and items with none.
- A field is marked as needed if its source says "shall", or "should" for SWGDE, which is best practice and
  not a standard. The development method is only a suggested element, limitations are "as applicable"
  and a write blocker is "when possible", so these are not marked.
- SWGDE 17-F-002 is about computers and their storage. A phone's IMEI and isolation come from NIST. The
  form shows both to every exhibit, labelled "phones only". A version 2.1 of the SWGDE document exists;
  2.0 is the one that was approved and read.
- The two typed hashes are compared as text, without spaces and capitals. If they differ, the flag shows
  even if "match" was chosen, because a wrong choice would otherwise hide a mismatch. A typed prefix such
  as "SHA-256:" on only one of them also raises it.
- The reviewer's written reason is the reason of the approval, which names one exact version. An
  explanation of the flag does not stand in for it.
- A version with a mismatch that was corrected before any release stays named on the screen, like a
  version with a failed control.
- An exhibit marked for DNA examination can be released with a fingerprint or digital form, because one
  exhibit can have several examinations. CaseLens does not notice a DNA result typed under another form.
  (Changed on 31 December 2026: it now needs a statement. See the next section.)

### A result that is not a DNA result (31 December 2026, owner's decision)
- With a second form in place, an exhibit marked for DNA examination could have a result released
  without any DNA control, by choosing another form. Refusing every other form would also stop real
  fingerprint or phone work on that exhibit. So the examiner has to state "this is not a DNA result".
- CaseLens cannot check whether the statement is true, and says so beside it. It makes the choice a
  recorded one with a name, which a second person sees before approving. It does not prevent a false one.
- It is kept inside the result entry, so it belongs to one version, like the form. A correction starts
  without it. It is never ticked by default, and a tick is not carried over to another form or exhibit.
- It is refused for the DNA form, for a result without a form and for an exhibit that is not marked,
  where it would mean nothing. The DNA control rule is unchanged.
- The mark is read at the release. An exhibit marked after the approval needs a corrected result with the
  statement. A result released before this rule stays released.

## Overnight run, 31 December 2026 (branch overnight-31dec)
- The owner asked for these items to be built one after another without a review between them, on a
  branch of their own. Nothing is merged into main. Choices made without the owner are in OVERNIGHT.md.

### Cleaning the test database
- It held 220,123 custody rows and 240,441 event rows, because tests never removed anything. Every
  screen test loads the list of cases from the custody log, so the suite had become slow.
- The custody log was emptied after the server itself named the database as caselens_test. The tests now
  remove their own custody rows. The user for this may delete there and nowhere else.
- Tests that run side by side share this database. The home screen checks the newest cases, which can
  belong to a test that is running, so each run of the tests lists only its own cases. The old rows had
  hidden this. The product code is unchanged.
- The event rows were not removed. No CaseLens user has the right to, and a test checks exactly that.
  They do not slow the screens, because events are only read by case id.

### Lab examination forms, row 3: forms in the report (31 December 2026)
- Only the form of a released version is shown, every field with its source, and "not recorded" where
  nothing was entered. Explanations of its flags are shown as they stood at the last
  release. Later ones are counted, not shown, because nobody approved them for release.
- The rerun line names controls only, as the owner asked. It is one line for each earlier version since
  the last released one. An earlier version replaced because of a hash mismatch is named on the screen,
  but not in the report.
- The screen now also names a replaced version whose control was not recorded, so that it says no less
  than the report.

### Lab examination forms, row 4: the fingerprint comparison register (31 December 2026)
- Its entries are lab entries, so the log, the files, corrections, backup and checks are the same.
- An outcome is hidden from everybody until both are saved, also from the examiner who saved it. There is
  no login, so CaseLens cannot tell who is looking. It is not shown on the board, in the history, in the
  list of entries to correct, or in a refusal, and it cannot be corrected until then. A result cannot list it.
- A reference or a candidate list is hidden until an entry shows it, so it cannot be changed before that,
  only taken back. After it was shown it stays. An outcome is never taken back, only corrected, and the
  correction says that it was made after both were shown.
- The exhibit of a reference sample can still be seen under Exhibits, like every exhibit. The rule
  allows for that: without a login this hides things only on the screens.
- Neither examiner can type for the other, because the name typed with an entry counts too. Whoever
  described the print is the examiner, so not the second one.
- A result on an exhibit with a questioned print cannot be released without the comparison entries it
  covers. This holds whatever form it has, or another form would be a way around it. A different
  examination belongs on an exhibit of its own, such as a lift.
- "Every candidate needs a typed outcome" is read strictly: both examiners give one, "not compared"
  included. A reference that was never shown needs none. A questioned print with nothing compared stops
  the release.
- A description changed after the approval stops the release until there is a new review. The report shows
  descriptions, and explanations of flags, as they stood at the release, not at a later withdrawal.
- Outcomes that differ do not block a release. As for a hash mismatch, the reviewer must give a written
  reason. This was not in the owner's rule and is the stricter reading.
- A code has a digit in it, so that a first name is refused. Lines with "rank", "score", "percent" or
  "match" are refused as candidates. A number hidden inside a code cannot be noticed.
- The order is shuffled once and kept, so the record shows what the examiner saw. The typed order is not
  kept anywhere.
- Roles are neutral: complainant, witness, had lawful access, person asked for a sample, not stated.

### Lab examination forms, row 5: faces (31 December 2026)
- The same register, with its own outcomes and the label. The label stands beside the item, every outcome,
  an exclusion included, and every result that covers one.
- A face is compared only with references of faces, so one person can have a sample of each kind.
- The text of a result is typed freely. CaseLens cannot stop an examiner from writing "identification"
  there, but the label stands beside it.

### Lab examination forms, row 6: the demo case (31 December 2026)
- Both demos now have eight exhibits. Four are made in the lab for the examples, with a short custody
  record, so the custody flags of the first four are as before: 10 flags, 9 without an explanation.
- EX-4 shows a DNA form whose control failed, its explanation, and the released rerun. EX-5 shows a
  fingerprint comparison in which the examiners disagree, released with the reviewer's written reason.
  The face comparison waits for the second examiner. EX-1 keeps its result without a form.
- Every result reads "Example text for the demo, not a real result". Prints and faces are descriptions
  of labelled placeholders. No picture is stored.
- The history had no plain words for a recorded explanation of a lab flag. It has them now.
- Making the exhibits takes about 13 seconds on the owner's laptop, where four took 9. Every entry checks the
  whole record again, and that is not skipped for the demo.

### Video module: the plan (31 December 2026)
Written before the code. The owner approved the module without a separate review of the plan.
- A new step, "File checks", holds files that are added for analysis. Tonight videos; images and documents
  use the same record if their items are reached. The exact bytes are kept under data/files, and the bytes,
  the details, each check, bookmark and extracted frame are entries in the case's custody log.
- A video is either simulated or the owner's own clip, and a person says which. A case holds one kind
  only, so the two are never pooled. A case with only an own clip is labelled OWN EXPERIMENT DATA and
  takes no exhibits, scene or lab entries.
- Container facts are read from the file's own tables, in plain Python, without a new package: format,
  times written in the file, duration, codec, size, frame counts, tracks, writing software and edit lists.
  Location data is neither read nor shown. It stays inside the kept original.
- Frames are decoded in the second process, one at a time, and only their hashes and times are kept.
- Repeated frames are frames whose decoded picture is exactly the same as the one before, or a sequence of
  at least 3 that appeared earlier. A still scene gives this too, and a copy that was encoded again may
  not. Both are said on screen. Nearly equal frames are not reported, because that needs a measured limit.
- Missing frames and time jumps come from the time stored with each frame, so only for MP4 and MOV. A gap
  of at least 1.5 times the usual one is listed as a gap, and one of a second or more, or a time that goes
  back, as a time jump. These two numbers are fixed descriptions, not measured limits. A phone
  records at an uneven rate, so a gap can be normal.
- AVI holds no time for each frame, so that check says "cannot be checked". Its empty frame entries, which
  recorders write for a dropped frame, are counted.
- Bookmarks are entries. One can be taken back with a reason, and both entries stay.
- An extracted frame is saved as PNG without loss, with its own hash, frame number, time and the hash of
  the video it came from.
- Nothing here is a flag, a score or a finding, and no result is in the report. The report says so. Results
  in the report are item 4e, which needs the owner's go-ahead.
- Tested on videos generated by the tests only.

### ForensiX code in this repository (31 December 2026, owner's decision)
- The owner confirmed that the ForensiX team and the guide agree to its code being copied here. This
  replaces the rule of a copy in `D:\forensix_run`, outside Git. `D:\forensix_ai` is still never changed.
- Copied from commit `1b079a3`, only from files that are in Git there: the image pipeline, the document
  pipeline and five small shared files. The specialists that call language models were not copied, and the
  two calls to them were removed. See `forensix/README.md`.
- The copied files were searched for keys, tokens, passwords, e-mail addresses and personal paths before
  the commit. None was found.
- CaseLens starts it as a process that ends after each job, as it does for OpenCV. The process gets no
  setting or password of CaseLens, and network access is switched off inside it. That is a safeguard in
  Python code, not a firewall.
- A small runner passes on only listed fields. ForensiX forms a verdict and an overall authenticity
  score, and those never leave its process. Neither does a location. Its log file, which would hold the
  verdicts, is switched off.
- Only the `model.pt` whose hash is written in `caselens/forensix.py` is used, because the error rates
  belong to that file. It is not in Git, so another computer needs a copy of it.
- Its process may use at most 4 GB of memory and 300 seconds, because the copied readers have no size limit
  of their own for compressed parts. Two known gaps in what it notices are in `forensix/README.md`.
- It runs on the processor, not on the graphics card, so Ollama is not disturbed and the scores do not
  depend on the card. The packages are ForensiX's own versions, only the six that this code imports.

### Image exhibits: scores (31 December 2026)
- An image is one more kind of file on the "File checks" step. It must belong to an exhibit, because the
  rule allows only an image that is added as an exhibit to be opened. So it is always simulated.
- The score stands beside both settings, and each setting beside its measured counts from ForensiX's
  `docs/PHASE27_EMBEDDED_IMAGE_PROBE.md` (400 unchanged and 400 changed CASIA v2 photographs). Counts are
  shown, not only percentages. The page says that the model was trained on pictures from the same set.
- Words are "above this setting" and "not above this setting". There is no pass, fail, verdict or colour.
- For an image that is not like a photograph (ForensiX's own limits for grain, fine detail and size), the
  page says that the error rates do not apply. The score is still shown.
- The result records the model's hash and the ForensiX commit. Another model file is refused.
- Metadata comes from a fixed list: format, size, camera, software and two dates. A location is not in it.
  The picture is not drawn on the page, because a browser would receive the original with its metadata.
- Error-level analysis is not shown: in ForensiX's own measurement it never raised its flag on 800 images.

### Document checks: indicators only (31 December 2026)
- PDF, Word, Excel and PowerPoint files, new and old formats, are known by their contents and not by their
  name. They are simulated only, and belong to an exhibit if a person picks one.
- Every indicator that the copied code can raise has plain words and an ordinary cause beside it. A test
  reads the code and fails if one has none. The words are this project's own. Where ForensiX's notes give
  no ordinary cause, the page says that, and that damage was not ruled out.
- ForensiX's strengths (low to high) and its verdict are not shown, because no error rate for them was
  measured here. The names of its indicators are not shown either.
- A part that could not be completed is named. "No indicator" is never shown as "unchanged".
- Pictures inside a document are not scored: the error rates are for photographs that are files of their own.
- Tried on three published PDFs, the code reported a second save for each. They had only been saved for
  fast web view, which also leaves two end marks. So that cause is named beside this indicator.
- Known gaps of the copied code (signatures, unreadable parts) are in `forensix/README.md`.

### Video frame scores: experimental (31 December 2026)
- Up to 12 frames, spread evenly with the first and the last, are decoded and scored with the ForensiX
  image model, under the facts of the same video. The facts must have been read first.
- "Experimental, not measured on video" stands before any score, and in the title of the closed section.
  The error rates for images are not repeated there, because they do not hold for video frames.
- In the browser check, plain grey frames made by a test, which nobody had changed, scored up to 1.00 and
  above the strict setting. So each row says if a frame is not like a photograph, and the page tells of it.
- Each frame has its own row. There is no highest, average or count, because that would be a summary.
- The scores are in the custody log as a check of their own, so they are never mixed with the facts. No
  flag, step summary or report reads them, and a test compares all three before and after.
- Measuring them on untouched clips and clips with planted faults is still to do, under "Video checks:
  how they are tested". Until then nothing may be concluded from a score.

## After the overnight run (31 December 2026, owner's decisions)

### Video frame scores are switched off
- The code stays, with one switch in the code (`FRAME_SCORES_ON` in `caselens/filechecks.py`). There is no
  setting for it on a screen or in .env, so it cannot be switched on by accident.
- While it is off, no screen shows the check or a score recorded before, and a new one is refused. An
  entry made before stays in the custody log, because nothing there is ever removed.
- It stays off until the scores are measured on the owner's clips.
- The owner also decided: both strict readings of the comparison rules stay, a questioned print keeps its
  own exhibit, and no licence is added to `forensix/`, because that is for the ForensiX team.

### Videos in the report (item 4e, video part only)
- A section "Videos" shows, for each video: its label, note, exhibit and hash, the latest facts, repeated
  frames, gaps and time jumps, bookmarks and extracted frames, each with its entry number and the name
  that was typed. It stands only in a report whose checks passed, like every other section.
- It uses the recorded entries. Nothing is decoded again when a report is built.
- If the facts were read more than once, the latest are shown and the earlier entries are named. If they
  were never read, the report says so. A bookmark that was taken back stays, with the reason.
- An extracted frame is named by its number, time and hash. The picture itself is not printed. That was
  chosen while building, as the stricter reading, and the report says so.
- No ForensiX result is in the report. Images and documents are only counted, with the words "not in this
  report".
- The summary now also says that the added files were checked again. They always were, but it was not said.

### A replaced hash mismatch is named in the report
- The rerun line now also names an earlier version that had a hash mismatch and was never released. This
  replaces the choice of the overnight run to name it on the screen only.
- It names the mismatch, not the hashes that were typed and not the results. It does not say that the
  mismatch was why the version was replaced, because the record cannot show that.
- A version with a mismatch that was itself released is shown in full with the reviewer's reason, so it
  gets no such line.

### The step bar and the page no longer go apart
- The fault: after a click, the step bar could show the new step while the page stayed on the old one, and
  clicking the same step again did nothing. It was seen right after "Try the demo".
- The cause: Streamlit knows a block by its place on the page. The message above the step bar was there
  for one run only. When it went, the page below moved up and the browser built it again, tab by tab. If
  the first part arrived without the chosen tab, the browser stayed on the old tab.
- The fix: the messages, the note about a save that was cut off, and the box for failed checks each have a
  place that is always there. An empty one is not drawn. No checking logic changed.
- It was made to happen on purpose, by slowing the messages to the browser, before the fix. With the same
  delays after the fix, the page followed the step bar every time. A test keeps the place fixed.

## Long run, 31 December 2026 (branch build2)

The owner was not available, so unclear choices took the stricter reading. Each is listed here.

### Fault hunt
- FAULTS.md lists eight faults, each with a test that failed first.
- **A failed run that was taken back** is named on the screen and in the report, without its results. Refusing to take
  it back was the other choice, but a result typed on the wrong exhibit can only be put right that way.
- **DNA rules after the mark is taken back:** they stay if the exhibit was marked at any time since its first result was typed. If the mark
  was wrong, the examiner's statement "this is not a DNA result" still opens the release.
- **A review that sent a result back** counts if it is the latest by its typed time or by its entry. Only a second person can
  take it back. Anyone can take back an approval, because that only closes a release.
- **Names** are compared after Unicode normalisation (NFKC), without capitals and characters that show nothing.

### Browser check
- Done in Chromium on a demo case in the test database, with made-up text and generated files. Typing a comparison,
  a candidate list (one with ranks was refused), a face outcome, the hidden outcome, taking a bookmark back, AVI and
  Office files, and "File checks" without ForensiX all worked.
- Four faults were found and fixed, all in how things are drawn: button names cut off and step names broken
  in the middle of a word below 1150 pixels; the custody log wider than a phone window; the hours of the timeline
  on top of each other, so the chart now scrolls sideways; and half-empty report pages before a long result.
- All 29 pages of a report were looked at, in the preview on the screen.
- Not checked, because it needs real data or another program: a real photograph, an own clip, other browsers.

### Evaluation of the rules
- `caselens/evaluate_rules.py` plants one fault in a clean case and counts what is found, missed and wrongly flagged. The
  results are in EVALUATION.md. Nothing is stored in a database.
- A fault that the rules cannot see is planted too, and counted as missed.
- **It found a false alarm.** A handover typed in after its receipt, with the same time, was flagged as "Time with no
  recorded holder". The owner approved the fix on 1 January 2027: the handover is taken first if the time, both
  people and the recorded seal are the same. Stricter readings: a seal that is missing on both does not match, a receipt
  from the carrier's hands does not count as the same people, no entry may stand between the two, and the receipt may not
  belong to another handover. In all of those the flag stays. Old and new flags were compared on
  60,000 random records: they differed only where a receipt and a later typed handover had the same time, people and seal.
- The writer of made-up QuickTime files moved from the tests into `caselens/videowriter.py`, unchanged.

### Measuring the picture checks on video
- caselens/measure_video.py follows "Video checks: how they are tested" above. Each step writes one file and
  refuses to write it again: the plan (which 6 and which 4), the threshold, then one look at the 4.
- The 6 and 4 are chosen from the clips' hashes with a fixed seed, before any clip is scored.
- The threshold is the highest score of the 6 untouched controls. Only a higher score counts as a detection.
- Planted faults: a patch from the same frame, a patch from another clip, repeated frames, missing frames.
- **Two encoders, and one plan uses one of them for controls and faults alike:** the project's own uncompressed
  QuickTime writer, or MPEG-4 written by OpenCV (`--compressed`). The owner approved the second on 1 January 2027, for
  this script only. An edited clip is usually compressed again, so the uncompressed test is easier than real footage.
- A compressed copy is made in a temporary folder outside the project and deleted at once. Clips are only read.
  A test checks that no other file of the project writes video with OpenCV.
- OpenCV writes an even frame rate only, which would hide missing frames. So the script puts the clip's own frame times
  back into the copy, reads it again, and stops if a frame or a time is wrong.
- H.264 cannot be written here: OpenCV found no encoder for it, and none was added. Phones and editing
  programs usually use it or a newer one, so the result names the encoder and says so.
- It was run on ten generated videos only, to see that it works. No accuracy is reported from them, and the
  script refuses to print one. The frame scores stay switched off on every screen.

### Vehicle records
- Vehicle records are ordinary rows of the case's logs and statements, so clock correction, hashing, the
  timeline and the conflict rules treat them like any other record. No rule was changed.
- case.json declares the vehicle codes (VEHICLE-1), a map file and a table of road distances. A code that looks
  like anything else is refused, so no number plate gets in. So are coordinates, a place that is not on the map,
  and a vehicle that was not declared.
- What lies between two records is a row of its own that says "where it was is not known". If two time ranges
  touch or overlap, the row says that their order is not known. A record without a time is listed apart.
- The map shows places as dots and has no line at all, not even a road (stricter reading): a road between two
  dots would look like a route.
- The speed check divides the shortest road distance by the longest and the shortest time that the two time
  ranges allow. The answer is a range, so it can be "depends on the times". It looks at every pair of one
  vehicle's records at different places.
- One limit for the whole case, typed by a person with a name and a reason, kept as a custody log entry. A new
  one is a new entry, and an empty one stops the check. The demo sets none, and CaseLens suggests none.
- The results are not flags and have no colour. They say "needs more than the limit", because a record, its
  place, a clock or the table can be wrong. They never say that a vehicle was speeding.
- The demo's travel table holds shortest driving times between the vehicle places. They are made up, like its
  walking times. Vehicle records are in the demo only, so the data of the evaluation did not change.
- The browser check found that Streamlit removes an SVG from a page, so the map is made of placed text.

### Procedure help on the examination forms
- Help is about one field of a form, picked from a list. The question is made from the form's own definition, so
  no typed word, name, exhibit number or case number reaches the search, the model or the knowledge base log.
  Free questions stay in the knowledge base view (stricter reading).
- It uses the search, the quote check and the answer log of the knowledge base, unchanged. Without a quote that
  is word for word on the page, it says "not found in the sources".
- The pages found are shown with or without Ollama. The model is asked only when the button is pressed.
- The help says that it is not the laboratory's own procedure unless that document was approved here.

### AI draft of how an examination was done
- The model gets the kind of examination and the names of its fields, never what was recorded. It writes
  sentences with gaps such as {KIT}, and CaseLens fills them.
- Controls, "match or mismatch" and fields whose name speaks of a result or of isolation are not offered to the
  model. The examiner adds them if they are wanted. The form beside the text shows them anyway.
- A draft is refused if it has a digit or a number word, a gap that is not on the form, a word that could be a
  name, a sentence with no gap, or a word that states or weighs a result. The word list also refuses harmless sentences (stricter
  reading). It cannot see that a sentence uses the wrong gap, and the screen says so.
- Trying the real mistral:7b showed why a sentence needs a gap: it wrote "A write blocker was employed" with
  nothing recorded behind it. It could still put such a claim into a sentence that has a gap.
- At temperature 0 the same question gets the same reply, so a refused text is asked for again up to 4 times in
  all, with the reason. No rule is loosened on a later try. With the final prompt all three forms gave an accepted
  draft. That is one try for each form, not a measurement.
- A draft and the approved text are two kinds of lab entry. A draft is never changed. The approved text is
  corrected by a new entry, until that version is released.
- Approving needs the name of the result's own examiner, a tick that is never set, and a text that differs from
  the draft. CaseLens cannot tell a small edit from a careful one.
- A version has one approved text. A corrected result needs its own, because what was recorded has changed.
- If it is entered, changed or taken back after the approval of the result, the release needs a new review.
- An unapproved draft does not block a release: the draft is optional. The report says that a draft was not
  approved, without its words. "Not releasable until approved" is read as: the draft is what cannot go out.
  The owner confirmed this on 1 January 2027. The release form says, for the result that is chosen, that the draft will
  not be included.
- Only a result with an examination form can have a draft, because typed free text is never given to the model.
