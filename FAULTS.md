# Faults found in the fault hunt, 31 December 2026

The whole app was compared with the rules in CLAUDE.md. For each fault a test was written first and seen to
fail, then the fault was fixed. The tests are in `tests/test_faults.py` and `tests/test_report_long.py`.

The same person wrote the rules, the code and these tests, so this list shows what was looked for and found.
It does not show that nothing is left.

## Found and fixed

| # | Fault | What could happen | Now |
|---|---|---|---|
| 1 | A result with a failed or missing control, or a hash mismatch, could be taken back as "entered by mistake" and typed again | The failed run disappeared from the results and the report | One line names it, beside every released result on that exhibit |
| 2 | The DNA mark could be taken back after a result was typed | A result that its controls had blocked could be released without a form or a statement | The DNA rules stay for an exhibit that was marked at any time since its first result |
| 3 | A name retired without a new one could be given to somebody else, and a name used only in the lab record could be retired without a new one | Two people could become one name | Both are refused |
| 4 | One name can be stored in several ways that look the same, for example an accent as its own character, or with a character that shows nothing | An examiner could approve their own result | Such names count as the same person |
| 5 | A long note, result or description without spaces ran off the edge of the PDF | In the test, 647 of 666 pieces of a note were missing | It wraps, and every piece is on the page |
| 6 | An examiner could take back the reviewer's "sent back to the examiner", or it could be moved to another result. One typed with an earlier time was ignored | An older approval counted again, so the result could be released | Only a second person can take it back, it stays with its result, and the latest one entered counts too |
| 7 | A document added to a case, a report or a draft letter could be approved into the knowledge base | Case data could be searched and sent to the local model | Any file that a case recorded is refused |
| 8 | If hashes did not match and outcomes differed, the reviewer was told only of the hashes | A reason could be written without knowing both | Both are named |

Faults 1, 2 and 6 opened or hid something about a release. Each needed someone to take an entry back, and
that entry and its reason always stayed in the history and the custody log.

## Looked at, and nothing found

- **Hidden or unescaped text:** a tag, a quote mark and a hidden direction character were put in most typed
  fields of the eight existing cases that pass their checks, in memory only. All 68 drawings of screens, letters
  and reports showed them as plain characters. Texts in `app.py` that read Markdown were listed and read one by one.
- **Old case files:** the ten existing cases were opened and drawn, read-only. Eight were drawn in full. Two
  old demos have lost their folders, and they are withheld with the reason, as they should be.
- **Wording:** a search for words such as guilt, tampering, forged, suspect and proof found only sentences that
  say what CaseLens does not claim, and "tamper-evident, not tamper-proof".
- **Damaged files:** covered by tests that were there before.

## Limits that stay

- Names are compared as text. "A. Rao" and "Anil Rao" still count as two people. Without a login this cannot
  be closed.
- A copy of a case document that was saved again has another hash, so fault 7 is closed for exact copies only.
