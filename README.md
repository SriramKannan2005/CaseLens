# CaseLens

Evidence analysis workbench for cyber forensics. A final-year **research prototype**
that works on **simulated data**, plus speed clips the project owner records, which are
labelled **OWN EXPERIMENT DATA**. Any other data is refused. It never states guilt or innocence, and it
claims no legal or standards compliance.

## What is built, and how far it was tested

State on 31 December 2026.

### Built

| Part | What it does |
|---|---|
| [Custody log](#custody-log-what-it-catches) | Hashes every file and entry in an append-only, hash-chained log. Tamper-evident, not tamper-proof |
| [Timeline](#clock-correction-the-assumptions) and [contradictions](#contradictions) | Corrects clocks with ranges, then says which pairs of records do not fit together, and suggests what to look for next |
| [Vehicle records](#vehicle-records) | A vehicle's records in order, with every gap named, a map of made-up places, and a comparison with a speed limit that you set |
| [Speed check](#speed-check) | Compares a claimed average speed with two marks in a video |
| [Scene record](#scene-record) | A checklist for a made-up scene, with staged photos |
| [Exhibits](#exhibits) and [custody checks](#custody-checks) | Who had each exhibit and when, with flags that ask for an explanation |
| [Lab workflow](#lab-workflow) | Request, seal check, notes, results, review and release; forms for DNA, fingerprint and digital examinations; a comparison register for fingerprints and faces |
| [File checks](#file-checks-videos) | Facts, bookmarks and extracted frames of a video; scores for an image; indicators for a document |
| [Report](#report) | A PDF whose hash is logged. Findings are left out if a check fails |
| [Knowledge base](#knowledge-base) | Search, answers with checked quotes, and checklists from approved PDFs, with a language model on this computer |

There is no login. Names and roles are typed, and nobody's identity is verified.

### Experimental, limited or hidden

- **Hidden: scores for video frames.** The code is there but switched off. No screen shows them and none
  can be recorded, because the model was never measured on video.
- **Limited: image scores.** They are shown on the screen only, never as a pass or a fail, never as a flag
  and not in the report. The error rates beside them hold only for photographs. Plain drawn pictures that
  nobody had changed scored up to 1.00, so a high score on such a picture means nothing.
- **Limited: document indicators.** They are shown on the screen only, each beside an ordinary cause where
  one is known. An indicator does not show that a document was changed, and no indicator does not show that
  it was not.

### What came from ForensiX

The image and document pipelines in [forensix/](forensix/README.md) are code of the **ForensiX AI** project,
copied with the agreement of its team. That file names the source, the commit, the team, every change and
the known gaps. The image model, its settings and its measured error rates are ForensiX's work too. The
model file is not in Git.

CaseLens runs that code as a separate process, without network access, and works without it. ForensiX's
verdict and overall score are not used. The code that starts it, the screens and the explanations are
CaseLens's own, and so are the video facts, which do not use ForensiX.

### Evaluated, and not evaluated

**Evaluated, on simulated data only** ([EVALUATION.md](EVALUATION.md), runs of 24 and 27 December 2026):
contradiction labels, speed verdicts and tamper detection. The data was made around the same rules, so this
shows that the code follows its rules. It is not accuracy on real evidence. That evaluation was not run again
after the later parts were added. A second one, of 31 December 2026, covers the custody flags, the court
rules, the release gates and the video facts, with planted faults and clean cases. We wrote both the rules
and the tests, and it lists what the rules cannot see. It was run again on 1 January 2027, after the one false
alarm that it found in the custody flags was fixed.

**Not evaluated:**
- Anything on real evidence. CaseLens refuses it.
- The speed check on the project's own clips: no result is recorded yet.
- The knowledge base's search and answers: neither the 10 tuning questions nor the 20 held-out questions
  have been run.
- Image scores in CaseLens. The error rates shown are ForensiX's own, from 400 unchanged and 400 changed
  public photographs of the set that its model was trained on, so real rates may be higher.
- Document indicators: how often they are wrong is not known.
- Video facts: tested on generated videos only, not on clips from a real camera. The limits for a gap and a
  time jump are fixed choices, not measured ones.
- Whether the custody flags, forms and screens help the people who would use them. No user study is recorded
  here.

The automated tests show that the code does what it was written to do. They are not an evaluation.

## Setup (Windows, PowerShell)

Needs Python 3.11 or newer and MySQL 8.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### Database

Run these as a MySQL admin, from the project folder, **in this order**.
Each command asks for your admin password.

```powershell
# 1. Databases and users. Prints two generated passwords ONCE: copy them now.
mysql -u root -p -t -e "source setup.sql"

# 2. Tables, once per database.
mysql -u root -p caselens -e "source schema.sql"
mysql -u root -p caselens_test -e "source schema.sql"

# 3. Privileges (the tables must exist first).
mysql -u root -p -e "source grants.sql"
```

Then fill in `.env`:

| Key | Value |
|-----|-------|
| `DB_HOST` | `localhost` |
| `DB_PORT` | `3306` |
| `DB_NAME` | `caselens` |
| `DB_USER` | `caselens_app` |
| `DB_PASSWORD` | the first password from step 1 (`caselens_app`) |
| `TEST_DB_NAME` | `caselens_test` |
| `TEST_TAMPER_USER` | `caselens_tamper` |
| `TEST_TAMPER_PASSWORD` | the second password from step 1 (`caselens_tamper`) |

Passwords are shown only when a user is first created. If you lose one, run
`ALTER USER 'caselens_app'@'localhost' IDENTIFIED BY RANDOM PASSWORD;` as admin.

| User | Can do |
|------|--------|
| `caselens_app` | `SELECT` and `INSERT` only, in every database |
| `caselens_tamper` | `SELECT`, `UPDATE`, `DELETE` on the **test** custody log only, so tests can tamper with real rows |

### A separate database for demos (optional)

Demo cases cannot be deleted in CaseLens. To keep them apart from your own cases, run this once as
admin from the project folder. It creates `caselens_demo` and changes nothing in the other databases.

```powershell
mysql -u root -p -e "source setup_demo.sql"
```

Add `DEMO_DB_NAME=caselens_demo` to `.env`, then start the demo with:

```powershell
.\.venv\Scripts\python -m caselens.demo
```

- The page says **DEMO DATABASE**. Saved hashes, exhibits, scenes and reports go into
  `data/demo_database`, so nothing is shared with your own cases.
- Its knowledge base is also separate and starts empty. It does not read `docs/sources`.
- If the demo database is not ready, it says how to make it and starts nothing. It never falls back
  to your main database.
- For another command, such as a backup, set `$env:CASELENS_DEMO = "1"` in that window first.
- Demo cases you already have stay in the main database.

### Upgrading a database made before M3

```powershell
mysql -u root -p caselens -e "source migrate_m3.sql"
mysql -u root -p caselens_test -e "source migrate_m3.sql"
```

A new install does not need this: `schema.sql` already has the columns.

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```

The tests that need ForensiX are skipped if it is not set up, see [forensix/README.md](forensix/README.md).
Database tests use `caselens_test` and a new `case_id` each time. Each test file removes the custody
rows it made when it is done. Its `event` rows stay, because no CaseLens user may delete them.

```powershell
.\.venv\Scripts\python tests\testdb.py          # how many rows it holds
.\.venv\Scripts\python tests\testdb.py --empty  # empty its custody log
```

It asks the server which database the connection is to, and refuses any other than `caselens_test`.

## Screen

```powershell
.\.venv\Scripts\streamlit run app.py
```

Opens on `127.0.0.1` only, from whichever folder it is started. If a command option,
an environment variable or a missing `.streamlit` folder gives it any other address,
it shows an error and nothing else, because CaseLens has no login. It cannot detect a
tunnel or proxy on this computer that passes the page on. It sends no usage statistics.

The home screen has three ways in:

- **Try the demo** generates the simulated case (seed 1) in `data/demo`, imports it with
  the same import code as any other case, under a new case id, enters eight made-up exhibits
  through the same custody code as the exhibits screen, and opens it. Every press
  makes a new case, and cases cannot be deleted in CaseLens. It does not need Ollama.
- **Open a case** lists every case, latest first, and finds one by part of its name. The three
  latest are also shown as cards. A card's status comes from the same checks as the case page,
  run when the card is drawn. If they fail, the card shows only that.
- **Start a scene** opens a new case under the name you type, on its scene step. The case is
  listed once something has been recorded in it.

The custody log does not record which folder a case came from. For a case whose folder is not
known, the card says "Checked when you open it", and opening it asks for the folder under
**Advanced**. A wrong folder shows as failed checks. **Advanced** also holds the exhibits demo and
the knowledge base. A demo case has a short name on this screen, such as "Demo d7a3", from the end
of its case id.

An open case has a header with its name, the kind of data and its state, and **Back to home**.
They stay in view. Below it is a step bar: scene, exhibits, lab, evidence, timeline, conflicts, speed
check, report and custody log. Each step says whether it is done, needs attention or is not
started. Amber is used only for flags without an explanation. **Next step** opens the first open
step after the one on screen.

The overview shows events, sources, the number of HARD, SOFT and GAP pairs, exhibit flags,
unmarked scene items, and whether the files and custody log passed their checks, with the number
of flags that still need explanation beside it. "Passed" covers only the files and the log. If any integrity check
fails, every number and every finding is withheld. Reloading the page in the browser closes the
case; open it again from the home screen.

## Simulated case

```powershell
.\.venv\Scripts\python -m caselens.generate --out data/sample_case --seed 1
```

Writes CSV logs, statements, a travel-time table and `answer_key.json`. The key
records the facts the generator planted. The same seed gives the same files.

**A simplification to keep in mind:** events seen by two sources carry a shared
`ref` value, so they arrive already matched. Real evidence rarely does this, and
matching them would be a problem of its own.

## Evidence files

Loading a file records its path (relative to the case folder) and SHA-256 in the
custody log. Every read hashes the bytes again and refuses them if they differ.
A file can be loaded only once per case, so a changed file cannot replace its own
recorded hash. Paths that go through a link are refused. A changed copy saved
under a new name can still be loaded, as a different file.

## Custody log: what it catches

Each entry's SHA-256 covers its fields, in a fixed order with the time in UTC,
plus the previous entry's hash. The latest hash is also saved in
`<case_id>.anchor.json`, outside the database. Every read checks all of it and
reports altered, missing, removed or added entries. Nothing is appended to a log
that fails the check.

It is **tamper-evident, not tamper-proof**:

- Someone who can change both the database and the saved hash file can rewrite
  the log without being noticed.
- Two windows can work on one case. One save waits for the other, up to 5 s, and then says
  that the case is being changed in another window. That is not a failed check.

### If CaseLens stops while saving

An entry is saved in the database first and its hash in the file second. Before both, the
hash of exactly that entry is written to `<case_id>.pending.json`, next to the saved hash.
When the case is opened again, or the next entry is made:

| Found | What CaseLens does |
|---|---|
| The log is one entry ahead, and that entry is exactly the pending one | Finishes the save and adds a `RECOVERED` entry |
| The entry is not in the log | Adds an `ENTRY_NOT_SAVED` entry with the planned hash. It never fills the entry in. An entry removed at that moment would look the same, so it asks why CaseLens stopped |
| Both saves were finished | Removes the pending file |
| Anything else, such as an added, edited or removed entry, or a changed pending file | The checks fail, as before |

A stop during the recovery is settled in the same way. A log damaged like this before
30 December 2026 has no pending file, so it stays failed. There is no way to accept it anyway.

## Import a case

```powershell
.\.venv\Scripts\python -m caselens.importer data/sample_case --case-id demo-1
```

This stores events in the main database. They cannot be deleted by the app, so a
case id can be imported only once. Every file is checked first: if any row is bad,
all bad rows are listed and **no** event is stored. Fix them and run the same
command again. The command prints how each clock offset range was worked out.

All times are stored in UTC. A statement with an unknown time is stored with no
time at all; no range is invented.

To show times in local time, declare the case's zone in `case.json`:
`"timezone": "Asia/Kolkata"`. The screen and the review command then show that zone and
name it. Without it, or if the checks fail, they show UTC. The zone is not guessed from
the sources, and it changes no rule. The import report still prints UTC.

A folder generated before this change has no zone. Regenerating it changes `case.json`,
which an already imported case reports as a changed file, so generate into a **new**
folder and use a new case id.

Every time is one of two kinds. **within**: one moment somewhere in the range
(all device clock readings). **throughout**: the person was there for the whole
range. A statement line must say which; nothing is guessed:

```
2027-01-04 11:00 - 11:05 | throughout | P3 | Canteen | I was having tea
```

A place written as `unknown` is stored empty.

### Clock correction: the assumptions

Offset = a source's clock minus the reference clock, estimated from events both saw.

1. **Each clock reading is uncertain by ±5 seconds**, so the difference between
   two readings is uncertain by ±10. The offset range runs from the smallest
   difference minus 10 s to the largest difference plus 10 s.
2. **Each corrected reading is also uncertain by ±5 seconds**, added to the range.
   Reference-clock readings get ±5 seconds too.

An offset resting on a single shared event is shown as **unchecked**: nothing
could disagree with it. If one source's differences spread by more than 20 seconds, no single offset fits
them. That is reported, and the source's event times are stored as unknown. The
same happens to a source with no shared events. Statement times are used as
stated. Clock drift over time is not modelled.

## Contradictions

```powershell
.\.venv\Scripts\python -m caselens.review data/sample_case --case-id demo-1
```

Only events of the same subject are compared, every pair of them, not only
neighbours. `T` is the travel time from the case's table. **Best gap**: the most
travel time any allowed choice of moments leaves. **Closest gap**: the distance
between the two time ranges. When the best gap is negative, the result says how many
seconds the periods overlap instead.

| Result | Rule | Meaning |
|---|---|---|
| `HARD` | best gap < `T` | The two records cannot both be correct. It does not say which is wrong or that anyone lied. |
| `SOFT` | best gap >= `T` > closest gap | Some allowed times conflict, others do not. |
| `GAP` | unknown time, time kind or place, or no travel time | Nothing is filled in by guessing. |
| consistent | closest gap >= `T`, or the same place | |

Exactly `T` counts as enough time. Before showing anything, the custody log and
every recorded file are re-checked, and the stored events are compared with the
files. If any check fails, no findings are shown.

### Vehicle records

A case can hold simulated records of a vehicle: a GPS log, toll crossings, camera sightings and what witnesses
said. They are rows of the case's normal logs and statements. `case.json` names them:

```json
"vehicles": {"codes": ["VEHICLE-1"], "map": "vehicle_map.csv", "distances": "road_distances.csv"}
```

The map file has the columns `place,x,y`, with numbers from 0 to 100, and the distance file `from,to,metres`.
Places are made-up names. Coordinates and number plates are refused.

The Timeline step and the report show each vehicle's records in order, with a line for every gap: where the
vehicle was in between is not known, and no route is drawn. **A vehicle record does not identify the driver.**

The speed check compares pairs of records with a limit that you type, with your name and a reason. CaseLens
suggests none, and without one it says that the check was not run. The result is the average speed that two
records would need, not a measured speed. The demo case has two vehicles.

### Suggestions

Under each `GAP` and `SOFT` pair, and each recorded `UNDETERMINED` speed result, the
screen lists evidence or measurements that **could** help settle it, and why. They come
from fixed rules in `caselens/suggest.py`, using the records and numbers behind the
result. They may not settle it and could point either way. They are not stored, and none
are shown when a custody or file check fails.

- Every missing item of a `GAP` is named, not only the first.
- A time range is **wide** when it is a "within" range longer than 10 s. A record on the
  reference clock still has a 10 s range, because the 5 s reading error of each clock is
  assumed and cannot be narrowed. A single moment or a "throughout" period is never wide.
- New evidence changes the case files, so it needs a new case id. The new case has its own
  custody log, which **does not link** to the old one.

## Speed check

A fixed camera sees two road marks a known distance apart. You pick the frame at
which the vehicle reaches each mark. The result is the **average speed between
the two marks**, as a range:

- low = (distance - error) / ((frames + 2) / fps)
- high = (distance + error) / ((frames - 2) / fps)

(one frame out on each mark; this is the rule for simulated video, and
[own clips](#your-own-speed-clips) use two). The claim is a range written in `case.json`.

| Verdict | Rule |
|---|---|
| `SUPPORTED` | the whole speed range is inside the claim |
| `CONTRADICTED` | the speed range and the claim do not overlap |
| `UNDETERMINED` | anything else, including 2 frames or fewer (own clips: 4 or fewer) |

No tolerance is added to the claim.

On the screen, press **Check speed**. Each result is written to the custody log as
`SPEED <verdict> f<start>-<end> <low>-<high>kmh`, with the video's path and hash, and is
shown only once it has been written. The claim and distance are in `case.json`, which
the log already records by hash. The simulated video is an uncompressed AVI
written by `caselens/videowriter.py`; OpenCV only reads it.

### Your own speed clips

Put the clip and a `case.json` in a folder under `data/` (never committed), then import
it like any case:

```json
{
  "data_origin": "own experiment",
  "name": "Bicycle, run 1",
  "timezone": "Asia/Kolkata",
  "speed_check": {
    "video": "clip.mp4",
    "distance_m": 5.0,
    "distance_error_m": 0.05,
    "claim_kmh_low": 10,
    "claim_kmh_high": 15
  }
}
```

Use your own measurements; the numbers above only show the form. The case holds only the
clip: no sources, statements or travel table. The marking is your statement; CaseLens
cannot check who recorded a clip. The screen and commands say **OWN EXPERIMENT DATA**, and
the custody log says `OWN SPEED`. Results belong in their own section of
[EVALUATION.md](EVALUATION.md), never mixed with simulated ones.

**Rule: +/-2 frames per mark**, so the frame difference is uncertain by +/-4, and 4 frames
or fewer is `UNDETERMINED`. Phones do not record at a steady rate, so no rate is assumed.
Each frame's own stored time is used:

- low = (distance - error) / (time of frame end+2 - time of frame start-2)
- high = (distance + error) / (time of frame end-2 - time of frame start+2)

The clip therefore needs 2 frames before the first mark and 2 after the second; without
them the answer is `UNDETERMINED`. A clip whose frame times are missing or do not increase
is refused.

**Formats.** MP4 and MOV work, with H.264 or H.265 (HEVC, also 10-bit) video: the usual
phone formats. AVI, MKV, WebM and others are refused for own clips, because OpenCV does
not give dependable frame times for all of them.

**Size.** At most 1920x1080 and 500 MB once decoded. That is about 80 frames at 1920x1080,
180 at 1280x720 and 320 at 960x540, so most phone clips must be cut and made smaller.
Upright 1080x1920 clips are too tall.

**Converting.** With [ffmpeg](https://ffmpeg.org) (a separate program, not part of
CaseLens), this keeps 5 seconds starting at second 3:

```powershell
ffmpeg -ss 3 -t 5 -i phone.mov -an -vf scale=-2:540 -fps_mode passthrough -enc_time_base demux -c:v libx264 -crf 18 -pix_fmt yuv420p clip.mp4
```

Keep `-fps_mode passthrough -enc_time_base demux`: they preserve the frame times. In a
test on a made-up uneven clip the times stayed exact with them, moved by up to 14 ms
without them, and by up to 60 ms with `-r 30`. CaseLens **cannot detect** times changed
this way, so do not use converters that set a frame rate, and keep the original clip.

**Recording.** Normal video mode only, camera fixed. Never slow motion, time-lapse, or a
clip edited or sent through a messaging app: the stored times may not be real time, and
CaseLens cannot tell.

## Scene record

The **Scene** step records what was done at a **made-up, simulated** scene. It can be
started under a new case id before anything is imported. The evidence can then be imported
into the same id, so there is one custody log. Until then the screen and the report say "no
evidence imported". Own experiments have no scene record.

1. Enter your name, the case type and how many of each device there are, and confirm that
   the scene is simulated. Two phones become "mobile phone 1" and "mobile phone 2".
2. Only **verified** checklist items for that case type and those devices are listed, and
   the list is recorded. If there are none it says "no verified checklist items", which does
   not mean that there is nothing to do.
3. Mark each item **collected**, **not found** or **not applicable**. The last two need a
   reason. Every item starts as **NOT MARKED** and nothing is chosen for you.

- **Corrections are new entries** and say why. The earlier mark stays in the record. A mark
  can also be set back to NOT MARKED this way.
- If the checklist changes, items no longer verified as listed cannot be marked until you
  update the list. Earlier items and marks stay. Devices can be added but not removed: mark
  their items not applicable.
- Each step is an entry in the case's custody log: `SCENE_LIST`, `SCENE_MARK`,
  `SCENE_PHOTO STAGED` or `SCENE_PHOTO_WITHDRAW`. The details are in `data/scenes`, which
  Git ignores. **If you lose or change that folder, the checks fail.**
- The time is when the entry was made, not when anything was found. Names are typed, not
  checked.

**Photos** must be staged: no real people, number plates, documents or personal data.
CaseLens cannot check that, so it asks you to confirm it and labels them `STAGED`. JPEG and
PNG up to 20 MB are accepted; for an iPhone choose Settings > Camera > Formats > Most
Compatible. Copy photos over by cable, since phones cannot open CaseLens.

- The exact bytes are kept and their SHA-256 is recorded. The picture is never opened, so
  it is not shown on the screen or in the report.
- **Location, time and phone details inside a photo stay inside the kept original.** Taking
  them out would change the evidence. CaseLens does not read them or copy them anywhere.
- A photo recorded by mistake can be withdrawn. The file and its entry stay.

## Exhibits

An exhibit can be a phone, a blood swab, a tool mark or anything else. Open a case, or start a new
case id, and choose **Exhibits**. **Load exhibits demo**, under **Advanced** on the home screen, makes a simulated case
with eight exhibits. Four have a custody history: a phone with a complete record, a blood swab and a tool mark with gaps, and a blood
swab marked for DNA examination that reached the FSL late and was opened again while held. The demo
has 10 flags, of which 9 need explanation, and 5 of its 9 handovers have no receiver confirmation. It
also has a made-up lab record: one exhibit has no question, one was returned to the sender, and the
phone has a released result that reads "Example text for the demo, not a real result". The other four
exhibits are made in the lab for the examples: a DNA form whose control failed and its released rerun, a
fingerprint comparison in which the two examiners disagree, and a face comparison that waits for the
second examiner. All prints and faces are labelled placeholders.

- **On the screen:** one card per exhibit shows its type, number, who has it now and how many flags it
  has. **Open** shows its custody chain: a line from holder to holder with each seal number. A named
  carrier is a double line. Time the record does not account for is a break, with its length.
- **Flags** say what is missing, why it matters and what to do. Amber, with a filled triangle and the
  words "Needs explanation", means only that. It is not a judgement.
- **Forms** mark needed fields with \*. An error is shown beside its field, and each saved entry is
  confirmed with its number. The hashes are under **Details**.
- **Registered people and places:** collected by, from, to and carrier are picked from a list you
  register in each case, so one holder is always written the same way. Made-up names only. Your own
  name, recorded with each entry, is typed.
- **Mistyped names:** **Retire or replace a name** adds an entry with the right name. It is then used
  everywhere for the same holder, and the history shows both, such as "Oficer A (now Officer A)".
  Flags and their explanations stay as they are. A name that no entry uses can be retired without a
  new one. Two names that are both registered cannot be made one, because that could remove a flag:
  correct the entries that use the wrong one instead, then retire it.
- **Simulated exhibits only**, confirmed each time one is added.
- **An exhibit** has a number, type, description, where, when and by whom it was collected,
  packaging and seal number. Adding it is also its "collected" event.
- **Events:** sealed, handed over, received, seal checked, opened, resealed, returned, disposed.
  Each has a time, from, to, seal number and reason. The reason is needed for opened, returned and
  disposed. A time can be recorded as not known. A seal number can be left empty, and is flagged.
- **Carrier:** a handover can name a registered person who takes the exhibit from one holder to the
  other. If one hands it to the other directly, leave it empty.
- **Receiver confirmation:** **Confirm a handover** records who confirmed that it arrived, and when. If
  the receiver is a person, only that person is offered. For a place, pick the person who confirmed
  for it. It is a typed name and not proof of who confirmed. Without one, the screen and the report
  say "not recorded". That is not a flag, and a confirmation never clears one or stands in for a
  receipt. The report summary counts the handovers without one, beside the flags.
- **DNA examination:** you mark an exhibit for it, with a reason. Nothing is marked by default, and an
  unmarked blood swab says that the check is not run. A marked exhibit is flagged if it reached the
  FSL (forensic science laboratory) more than 48 hours after collection. Exactly 48 hours is not
  flagged. This comes from 2025 INSC 845, paragraph 44, direction 2.
  - The flag asks for the **case diary reference**, which is kept with your explanation. A typed
    explanation is not the case diary, and CaseLens cannot look in it. The flag stays either way.
  - A sample collected before 15 July 2025, the date of the judgment, is not flagged, and the screen
    says why. If a time is not known, it says that this cannot be checked.
  - It can then be marked **held pending trial or appeal**, as an event with its own time. Other
    exhibits are not offered this. Opening or resealing after it is flagged unless the entry has a
    **court permission reference** (direction 3). Lab work before the mark is never flagged. CaseLens
    keeps the reference and does not check the permission itself. A sample collected before 15 July
    2025 is not flagged under this rule either.
  - Your own lab limit stays a separate check. None of this is a check of legal compliance.
- **Every entry is in the case's custody log**, with its details in `data/exhibits`, which Git
  ignores. If one of those files is changed or lost, the case's checks fail, so back it up.
- **Corrections are new entries** that name the one they replace. The history shows both.
- **Explanations:** one can be recorded against a flag, as a new entry with your name and the time.
  The flag stays, still counts, and is marked "explanation recorded". An explanation is somebody's
  own words and is not checked. If a later entry changes what the flag says, the explanation no
  longer marks it, but stays in the history.

### Lab workflow

The **Lab** step holds what was asked, what was submitted, what the receiving desk decided, and the
examination, review and release of results.

- **Nothing here blocks a custody event.** Steps can be entered in any order. What is missing shows
  "not recorded". A case without a lab record is not held up: its Lab step reads "Not used".
- **Request:** numbered questions and the exhibits each is about. A question can come before any
  exhibit. An exhibit with none shows "no question recorded".
- **Submission:** which exhibits, when, and the fields for the letter. The handover itself is recorded
  under Exhibits.
- **Seal check:** the desk accepts or returns each exhibit. A return needs a reason and stays in the
  history. Decisions are ordered by their own times. Accepting never clears a flag, and the trip back
  is a normal handover.
- **Examination:** who is assigned, notes, and results. Notes and results are kept exactly as typed, up
  to 4,000 characters, and marked "Typed by the examiner. Not checked by CaseLens."
- **Procedure help:** under a form, pick a field to see what the approved documents say about it: the page and,
  if the local model is asked, quotes checked against that page. Otherwise "not found in the sources". Nothing
  typed in the case is searched for or sent.
- **AI draft (optional):** the local model can draft a short description of how an examination was done. It is
  given only the names of the form's fields and writes gaps, which CaseLens fills from the record. A draft with
  a number, an unknown gap, a name, a sentence without a gap or a word that states a result is refused. Controls and
  results are not offered to it. It is marked "AI draft, not
  checked" and never reaches the report. The examiner edits and approves the text, and the reviewer sees it
  before the release. A draft that was not approved does not stop a release, and the release form says that it
  will not be included. The model and its digest are recorded. Everything else works with Ollama off.
- **Examination forms:** a result can have the form of a discipline. DNA, fingerprint
  and digital are ready; post-mortem, toxicology and ballistics read "not yet supported". Every field names its published
  source, listed on the screen under "every field and its source". An empty field reads "not recorded"
  and never stops a result from being recorded.
- **DNA controls:** an extraction blank, positive control or negative control that failed or is not
  recorded stops the release, and the screen names it. "Not applicable" needs a reason. A rerun is a
  correction, so it is a new version with its own review, and the failed run stays in view. A result
  with no form cannot be released for an exhibit marked for DNA examination. With another form it can be
  released only if the examiner ticks "This is not a DNA result". The statement holds for that version
  only, and is shown with the examiner's name to the reviewer, beside the released result and in the
  report. CaseLens cannot check whether it is true. This is a rule of this
  project, not of the source.
- **Fingerprint form:** surface, development method, prints recovered, suitability and limitations. The
  surface is shown as based on a draft standard. The form has no comparison outcome.
- **Digital form:** make, model, serial number, tool and version, write blocker, source hash, image hash,
  and match or mismatch. Two more fields are for phones: IMEI and network isolation. The hashes are
  typed. CaseLens computes hashes only for files it is given, so it has not checked them.
- **Hash mismatch:** flagged if it is recorded as a mismatch, or if the two typed hashes are not the same.
  It does not stop a release, but the reviewer cannot approve the result without a written reason.
- **Flags on a form:** a failed control, an overdue calibration and a hash mismatch need an explanation. The explanation is
  a new entry and never clears the flag. Overdue calibration does not stop a release.
- **Comparison register:** for questioned fingerprints and faces. CaseLens compares nothing itself: no matching, no
  scores and no ranking. Persons are case codes, never names. The screen shows codes only; the role
  is in the report. A reference sample is an exhibit of its own, with an authority reference.
  - The questioned print is described before any reference is shown. Showing one is an entry. A later
    change is a new entry marked "after the reference was shown", and the first description stays.
  - A candidate list from an outside system has its source and where it is held. Only codes are
    accepted. Ranks and scores are refused, and the order is shuffled.
  - Outcomes are identification, exclusion, inconclusive with a reason, and not compared. The examiner
    and the second examiner have different names. Neither outcome is shown until both are saved. If they
    differ, both stay, it is flagged, and the reviewer must give a written reason to approve.
  - A result lists the exact entries it covers. On an exhibit with a questioned print, a release needs both
    outcomes for every candidate and every reference that was shown. Neither examiner can review.
  - For faces, "possible lead" takes the place of identification, and every outcome and result is labelled
    "Investigative lead, not an identification".
  - Labelled placeholders only: no real prints or faces. Without a login this hides things on the screens only.
- **Review:** a second person approves one exact version of a result, or sends it back with a reason. The
  reviewer's name, and the name typed with the entry, must differ from everyone who was assigned to
  the exhibit, or who gave or typed its notes or results. Corrected entries count too, and a replaced
  name is the same person. CaseLens compares names only.
- **Release:** needs an accepted exhibit, an approval of that exact version by a second person, and
  passing checks, and for DNA the controls above. The screen says what is missing. Open flags do not block it; their number is beside
  the result.
- **After a release** the released version stays in view. A correction is a new version with its own
  review and release. Until then the released one reads "superseded, new version not yet released".
- **Withdrawal:** a reviewer can withdraw a released result, with a reason. It is a new entry: the
  version stays in view, marked "withdrawn", with who, when and why. It can be released again only
  after a new review. A withdrawal cannot be undone, and the second-person rule holds for it too.
- **Corrections are new entries.** Both stay in the history, and a number is never used twice.
- **Roles are labels.** There is no login, so identity is not verified.
- **Draft forwarding letter:** a PDF from the recorded fields, shown before it can be downloaded.
  Anything missing reads "not recorded". Seal numbers are those recorded at the time of submission.
  Its SHA-256 goes into the custody log as a `LETTER` entry. It needs Edge or Chrome, like the report.
  The format is based on *Guidelines for Forwarding Crime Exhibits*, Forensic Science Laboratory,
  Government of NCT of Delhi, pages 13 and 45. It is not an official form, and no compliance is
  claimed.
- **In the report:** the questions, submissions, desk decisions and examiners, and only the results and
  notes that were released. Otherwise it says "results not released". A superseded or withdrawn
  version is shown and marked as such. A newer version that is not released is left out. Beside each
  released result are the open flags on its exhibit and "Identity is not verified".
- **Comparisons** are shown only with a released result that covers them: the description of the print, the
  source of a candidate list, and both examiners' outcomes. Others are only counted.
- **Notes** have no release of their own. A release takes the notes on that exhibit with it, as they
  stood then. A later note waits for the next release.
- **Examination forms** of released versions are shown in full, with the source of each field, the flags
  and what was said about them before the release. An explanation entered later is only counted. If a
  released version replaced one with a control that failed or was not recorded, or with a hash mismatch, one
  line names that version and what was wrong, without its results. A released result with no form says "No examination form
  was used", here and on the screen.

### File checks: videos

**File checks** holds files that are added for analysis. A video can be MP4, MOV or AVI, up to
100 MB, 4096 x 2304 and 9000 frames. The exact bytes are kept under `data/files`, their hash goes in the
custody log, and they are checked again every time the case is shown.

- You say what the file is: made up and simulated, or your own clip with no people, number plates,
  documents or screens. One case holds one kind only. A case with only your own clip is labelled
  OWN EXPERIMENT DATA and takes no exhibits, scene or lab entries.
- **Read the facts of this video** shows what the file says about itself (times, codec, size, frame
  count, tracks, writing software), frames that are exactly the same as an earlier one, and gaps or jumps
  in the time stored with each frame. AVI has no such times, so there it says "cannot be checked". Each
  run is an entry in the custody log.
- You can look at one frame, bookmark it with a note, and extract it as a PNG with its own hash.
- **Limits.** A still scene has repeated frames too, a copy that was encoded again may hide them, and a
  phone's uneven rate gives gaps. What a file says about itself can be wrong or changed. None of this is a
  flag, a score or a finding. It was tested on generated videos only.
- **In the report**, the section "Videos" shows the latest facts of each video, its bookmarks with the ones
  that were taken back, and the number, time and hash of each extracted frame. It does not show the
  pictures. What was checked in images and documents is not in the report.
- A location inside a file is not read or shown, but it stays inside the kept original.

**Frame scores are switched off.** The code that scores up to 12 frames with the ForensiX image model is
kept, but no screen shows it and no score can be recorded. The model was made for photographs, and nobody
has measured how often it is wrong on video frames. It stays off until that is measured on the project's
own clips. A score recorded before stays in the custody log and is not shown.

### File checks: images

A JPEG or PNG up to 25 MB can be added to **File checks**, as a file of an exhibit that is already in the
case, so it is always simulated. **Score this image** runs the ForensiX model on this computer, without
network access. It needs the setup in [forensix/README.md](forensix/README.md); without it, the step says
so and everything else works.

- The score is shown with two settings, strict and loose, and how often each was wrong when ForensiX
  measured it on 400 unchanged and 400 changed public photographs (CASIA v2):

  | Setting | Unchanged above it | Changed above it |
  |---|---|---|
  | Strict: score above 0.8 and model confidence above 0.85 | 2 of 400 (0.5%) | 43 of 400 (10.8%) |
  | Loose: score above 0.6 | 63 of 400 (15.8%) | 326 of 400 (81.5%) |

- **Limits.** The model was trained on pictures from the same set, so real error rates may be higher.
  They are for photographs: for a drawing, a screenshot or a very small image the page says that they do
  not apply. A score is not the chance that an image was changed.
- It is never a pass or a fail, never a flag, and not in the report.
- Camera, software and dates are shown as the file states them. A location is not shown or recorded, and the
  image itself is not shown, because the kept original can hold one.

### File checks: documents

A PDF, Word, Excel or PowerPoint document up to 25 MB can be added too, always simulated. **Look for
indicators** runs the ForensiX document code on this computer. It lists what is unusual in how the file is
built, for example a PDF with more than one end mark, a page count that does not fit, or a part that nothing
refers to. Each indicator stands beside an ordinary cause for it, or says that none is known.

- **Limits.** An indicator does not show that anyone changed the document, and no indicator does not show
  that it is unchanged. How often they are wrong was not measured for CaseLens. ForensiX's strengths and
  verdict are not shown.
- A part of the check that could not be completed is named, because that is not the same as finding
  nothing. Signatures are not verified, and pictures inside a document are not checked.
- The author and other personal details stored in a document are not shown. Nothing here is a flag, and
  nothing is in the report.

### Backing up the files

`data/exhibits`, `data/scenes`, `data/lab` and `data/files` are not in Git, and a case fails its checks if a file there is lost.
Choose a folder outside the project, best on another drive:

```powershell
.\.venv\Scripts\python -m caselens.backup make E:\caselens-backups
.\.venv\Scripts\python -m caselens.backup check E:\caselens-backups\caselens-backup-<time>
```

- **make** copies the three folders into a new folder with a list of every file's SHA-256. It never
  changes, removes or overwrites anything. One that was cut off ends in `-UNFINISHED`.
- **check** compares the copy with its list, and then with the custody log of every case. The list
  shows that the copy is as it was made. Only the log shows that the files were right when they were
  copied, and that none was already missing. `--files-only` leaves the log out, and says so.
- Entries made after the backup are counted, not called a fault.
- **A backup does not hold the database, `data/anchors` or the imported case folders.** A case needs
  those too. To put files back, copy them into `data` by hand. CaseLens never does that itself.

### Custody checks

Fixed rules, no AI. A flag names the log entries behind it and asks for an explanation. It means
that the record is incomplete or does not agree with itself. It does not say why.

| Flag | When |
|---|---|
| Time with no recorded holder | Time passes between a handover and its receipt with no carrier named, or somebody has the exhibit without a recorded handover to them |
| Transit not confirmed, or over the limit | A carrier is named, but somebody other than the named recipient gives the receipt, a seal number is missing or does not match, or it took longer than the transit limit you set |
| Seal number missing or different | An event on a sealed exhibit has no seal number or another one, or the exhibit changes hands unsealed |
| Handover and receipt do not match | A handover has no receipt, a receipt has no handover, or the names differ |
| Events out of order | A receipt before its handover, anything before collection or after return or disposal, opened when not sealed, sealed again without being opened |
| Late arrival at the lab | More time from collection to "arrival at the FSL" than the limit you set. Without a limit this is not checked, and the screen says so |
| More than 48 hours from collection to the FSL | Only for an exhibit marked for DNA examination and collected on or after 15 July 2025 |
| Opened or resealed while held, with no court permission reference | Only for an exhibit marked for DNA examination, collected on or after 15 July 2025, after it was marked as held pending trial or appeal |
| Time not recorded | The time was recorded as not known, so gaps and order around it cannot be fully checked |

Transit with a named carrier is not flagged if the named recipient gives the receipt, the seal
matches the record, and it is within your transit limit. The screen shows how long each trip took.
Without a transit limit, the time is shown and not checked. CaseLens never suggests a limit. The 48 hours above are the one exception.

Limits:

- No flags means that the entries agree with each other, not that they are true or complete.
- Nobody's identity is checked. "Lab desk" and "Lab reception" are two holders if both are
  registered. Entries made before there was a register keep their typed names.
- Without a carrier, any time between a handover and its receipt is flagged, even one minute.
- If both have the same time, it does not matter which was typed in first, as long as the people and the
  recorded seal agree.

## Report

Press **Build report** on the screen, or run:

```powershell
.\.venv\Scripts\python -m caselens.report data/sample_case --case-id demo-1
```

The screen shows the PDF first. **Download this PDF** is directly above its pages, because
the viewer has no download button of its own, and it gives exactly the bytes you see. The
command saves the PDF in `data/reports`, which Git ignores.

The report starts with a summary. After it come the findings with their source file and line
and suggestions, every recorded speed result, the timeline, the exhibits, the scene record
with every item left unmarked, clock offsets, files and hashes, the custody log and the limits.
It is A4 and black and white. The data label and the software's commit id are at the top of each page, and
each page is numbered.

- **Microsoft Edge or Google Chrome must be installed.** CaseLens looks in their usual Windows
  folders and runs one without a window, with an empty profile and no network lookups. If
  neither is found, it says so, and no report is built or recorded.
- Every page of the PDF is read back before it is used. If one does not show the data label
  (and `CHECKS FAILED`, when a check failed), the PDF is refused.
- **If any check fails**, the report has no findings, suggestions, speed results, offsets,
  timeline, exhibits or scene record, and every custody log entry is marked `NOT VERIFIED`.
- **Exhibits:** each one is listed with every custody entry, corrections included, the time in
  transit, and every flag with its question. A flag reads `NEEDS EXPLANATION` or `EXPLANATION
  RECORDED`, and an explained flag stays. The flags are worked out again by the same checks as on
  the screen. A case with only exhibits can have a report too.
- Each recorded speed result is worked out again. If one does not match its log entry,
  that is a failed check. The file, the log or the software version may differ; the
  report does not say which.
- Building a report adds a `REPORT` entry with the PDF's SHA-256 to the custody log. The
  latest hash shown in the report is from before that entry. **The recorded hash covers
  the PDF exactly as downloaded, not a printed or re-saved copy.**
- A damaged log accepts no entries, so that report is marked `NOT RECORDED`.

To check a saved report, compare `Get-FileHash <file>` with the `REPORT` entry.

## Knowledge base

Open **Knowledge base** from a case, or under **Advanced** on the home screen. It searches reference PDFs that you
have approved. It is not case evidence, and a match does not mean that anything complies
with a law or a standard.

1. Put a PDF in `docs/sources`. Git ignores that folder and every PDF.
2. Under **Sources**, check its page count and SHA-256, fill in a short name, title,
   source, version, date and licence, and press **Approve this PDF**. Nothing is searched
   before that.
3. Under **Search**, type a question. Each result shows the document, version, page and
   passage.

- **New versions:** approve the new PDF under the same short name with another version. It
  replaces the old one in search. The old PDF and its record stay in
  `docs/sources/approved` for audit.
- **Checks:** approvals are entries in a hash-chained log of their own (`knowledge-base`,
  an id no case can use). The entry covers the details, the PDF and the text taken from
  it. A document that fails its check is not searched, the screen says so, and an older
  version does not take its place. A damaged log stops all searching.
- **Pages** are counted from the start of the PDF. The number printed on the page is
  added when the PDF's own numbering gives a different one.
- **Pages without text**, such as scans, cannot be searched. They are listed before you
  approve. A PDF with no text at all is refused.
- **Case evidence** is never indexed: only `docs/sources` is read, and a file whose hash is
  recorded as evidence in any case in the database is refused. CaseLens cannot recognise
  evidence that was never imported, so do not put any there.
- PDFs are read by pypdf in a separate process. As with videos, this protects against
  crashes, not against a file built to take control.

**How search works.** The question is split into plain words, so quotes and operators in
it do nothing. Very common words are dropped. Pages with any of the other words are
ranked by SQLite's full-text search, which also matches simple English word forms
(photograph, photographs). It matches words, not meaning, so a page that uses other words
is missed, and a page that shares only one word is still shown.

**How text is normalised.** Text is compared in one form, for search and later for
checking quotes. The passage on screen is always the text as extracted.

1. Joined letters (ligatures such as the single character for "fi") become separate
   letters. Nothing else is converted: a raised 2 does not become a 2.
2. A word split by a hyphen at a line end is joined, but only between letters, so a range
   such as 5-10 never becomes 510. Search also finds the two parts, because the hyphen may
   belong to the word.
3. Soft hyphens and zero-width characters are removed.
4. Any run of spaces, tabs and line breaks becomes one space.

Capitals and punctuation stay; only search ignores them.

### Answers

Press **Answer with quotes** under a search. A model on this computer (`mistral:7b`,
through [Ollama](https://ollama.com)) gets your question and the passages found, nothing
else, and must copy quotes from them. The first answer after a while can take minutes,
because the model has to load.

- **Quotes come first.** Each was checked by CaseLens: at least 8 words, and word for word
  in the passage it cites, after the normalisation above. Capitals and punctuation must
  match too. It must start and end at whole words. Quotes are shown in the normalised form,
  with the original passage below.
- **No checked quote means "Not found in the sources."** Quotes that failed are counted
  but not shown. The model sometimes changes a word while claiming to quote, so a right
  answer can be lost this way.
- **"model's summary, not checked"** marks anything in the model's own words. It is shown
  only beside a checked quote, and withheld if it speaks of guilt or innocence.
- A checked quote is really on that page. That does not show that it answers the question
  or is all the page says, so read the page.
- Every answer is saved in `data/knowledge` with the question, the passages, the model's
  name and digest, its options and the commit id. Its hash goes into the knowledge base
  log, and it is shown only after that.
- Only `127.0.0.1` is called, at temperature 0, and a model that runs elsewhere is refused.
  Text in a PDF is passed as data, but a model can still be misled by it. The quote check
  does not depend on the model.

### Checklist

Under **Checklist** you write items for a scene in your own words, each with a document,
page, quote (8 words or more), case type and device type.

- An item is **unverified** until a person confirms it. The screen shows the item's words
  beside the quote and page, with the whole page below. The button to confirm appears only
  when the quote is really on that page.
- CaseLens checks the quote. **Whether the item says the same as the page is your
  judgement.** The log records the name given and the time. Names are typed, not checked:
  CaseLens has no accounts.
- Approving a new version of a document makes its items unverified again. If the text has
  moved, change the page or the quote while confirming.
- Only verified items are listed as the checklist. If there are none it says "no verified
  checklist items. This does not mean that there is nothing to do." Every list says that it
  may be incomplete.
- Case type is one of: road incident, theft or burglary, assault, online fraud, unauthorised
  access, data theft or leak, other. Device type is one of: mobile phone, computer, storage
  device, camera or video recorder, vehicle unit or dashcam, network device, online or cloud
  account, other. `any` is for items that always apply.
- An older item whose type is not on these lists keeps its words and records but becomes
  unverified. CaseLens does not guess that "mobile" means "mobile phone": withdraw the item,
  add it again and confirm it.
- A wrong item can be withdrawn. Its records stay in the log.

### Testing on questions

```powershell
.\.venv\Scripts\python -m caselens.evaluate_answers docs/questions.csv
```

The file has three columns. `page` counts from the start of the PDF, and several right
pages are written `3;4`:

```
question,document,page
How is a wet item packaged?,guide,12
Who won the match?,unanswerable,
```

The report counts how often search found the right page, how often a checked quote came
from it, and how often an unanswerable question got "not found". It lists every miss by
line number and never repeats a question. It records the commit id, the model's digest,
its options, the prompt's hash, the document versions and the SHA-256 of the questions
file. It is saved in `data/knowledge`, and each completed run is an entry in the knowledge
base log, so repeated runs on held-out questions would show.

## Limits

- For own clips, the frame times are the phone's own and are not checked against another
  clock.
- For simulated video, the speed check's one frame per mark has to cover both the frame sampling and
  your picking. Picks one frame off in opposite directions can put the true speed
  just outside the range (1 of 100 simulated videos).
- The speed check assumes marks placed the stated distance apart (within the stated
  error) and, for simulated video, a steady frame rate. It says nothing about peak speed.
- **Videos OpenCV cannot read safely.** An uncompressed AVI stored bottom-up crashes
  OpenCV 5.1, the version used here, so it is refused from its header before OpenCV
  sees it. OpenCV also runs in a separate process, so another crash or a hang (over
  120 s) refuses the video instead of stopping CaseLens. That process is not a sandbox:
  it protects against crashes, not against a file built to take control through a flaw
  in the decoder.

- Statement times are treated as **exact**. People remember times less precisely
  than that, so a `HARD` involving a statement may be a memory error.
- A device record places the **device**, not necessarily the person.
- Pairs are judged one at a time. Three records can each fit in pairs and still
  be impossible together; this is not detected.
- Travel times are minimums from the case's table and are not checked.

## Evaluation

```powershell
.\.venv\Scripts\python -m caselens.evaluate
.\.venv\Scripts\python -m caselens.evaluate_rules   # custody flags, court rules, release gates, video facts
```

Uses 100 seeded cases, 100 separate near-boundary cases scored against their planted
true times, and 20 rounds of each tampering method against the test
database (`--tamper-seeds 0` skips those). The report is printed and saved to
`data/evaluation.txt`. See [EVALUATION.md](EVALUATION.md) for one run's results
and what they do and do not show.

### Measuring the picture checks on video

```powershell
.\.venv\Scripts\python -m caselens.measure_video plan CLIPS data\measure --my-own-clips --compressed
.\.venv\Scripts\python -m caselens.measure_video thresholds data\measure
.\.venv\Scripts\python -m caselens.measure_video test data\measure
```

CLIPS is a folder with your ten clips. Six set the threshold and four test it, chosen before any clip is scored.
Every step can be done once only. It needs the ForensiX environment. **It has been run on generated videos only,
to see that it works, and nothing has been measured yet.** With `--compressed`, OpenCV writes every copy as MPEG-4,
the untouched controls too. Without it the copies are not compressed, which is easier than real edited footage. Choose
before the first step, because the plan keeps it. Your clips are only read, and the copies are deleted after use.

## Proposed only, not built

Paused: similar simulated past cases.

Planned, not built: forms for post-mortem, toxicology and ballistics, and measuring the picture checks on own
video clips.

LLM answers about case evidence, 3D scene, guide agent, roles, phase gates, automatic
tracking, CARLA, optional modules.
