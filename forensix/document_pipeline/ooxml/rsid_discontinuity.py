"""
rsid_discontinuity.py — Phase 21, module 3. Word editing sessions. DOCX ONLY.
==============================================================================
Word stamps content with a Revision Save ID. Each editing session gets one random
32-bit value, registered in `word/settings.xml` under `<w:rsids>`, and every
paragraph and run written during that session carries it as `w:rsidR`. Content
inserted into a finished document therefore carries a different rsid from the
text around it, and that discontinuity is what this module reads.

SCOPE: DOCX, AND NOT BY OMISSION
---------------------------------
rsid is a WordprocessingML mechanism. XLSX and PPTX do not have it — not a
different spelling of it, not a partial version of it, none. This module reports
`applicable=False` and `FORMAT_HAS_NO_RSID_MECHANISM` for those formats rather
than returning an empty report, because an empty report is indistinguishable from
having looked and found nothing.

No analogous signal is invented for the other two formats here, and as of
2026-08-25 that is a MEASURED finding rather than an assumption. Excel 2016 and
PowerPoint 2016 COM were driven through three separate editing sessions each,
over both a python-written base (openpyxl / python-pptx) and a natively authored
one, and the raw package diffed part-by-part after every save. What the two
formats carry, and why none of it is rsid:

  xr:uid            One GUID per WORKSHEET, on `<worksheet>` in each sheet part.
                    It is OBJECT IDENTITY, not session attribution: four sheets
                    created inside ONE session got four distinct GUIDs, and the
                    GUID follows its sheet across part renumbering when a new
                    sheet is inserted ahead of it. There is no session table to
                    check it against and no two objects ever share a value, so
                    neither RSID_NOT_IN_SESSION_TABLE nor
                    ISOLATED_PARAGRAPH_SESSION has an analogue — under these
                    semantics every object is "isolated". Excel also assigns the
                    DEGENERATE `{00000000-0001-0000-0000-000000000000}` to a
                    sheet it adopts from openpyxl, so the value is not even
                    reliably unique, let alone meaningful.
  xr:revisionPtr    One `documentId` GUID in `xl/workbook.xml`, REPLACED on every
                    save. A single mutable slot keeps no history: the previous
                    save's value is destroyed, so it cannot describe more than
                    the last save and cannot be discontinuous with anything.
  a16:creationId    One GUID per SHAPE, in `p:cNvPr/a:extLst`. Same result: six
                    shapes created in one session got six distinct GUIDs, and
                    editing an existing shape's text in a later session left its
                    GUID untouched. It is stamped ONLY on shapes PowerPoint
                    itself created — python-pptx's original title shapes carried
                    none after three PowerPoint saves — so coverage tracks the
                    writer, not the edit.

Two prior speculations in this docstring are RETRACTED by the same measurement.
`xl/calcChain.xml` does NOT record edit provenance: it was byte-identical across
all three Excel sessions. Shared-string table growth is monotone append of new
unique strings only, with no grouping by session and no shrink on delete, so it
gives a count and nothing more.

WHAT COULD NOT BE MEASURED, STATED RATHER THAN SKIPPED: SpreadsheetML does define
an opt-in revision store (`xl/revisions/`) behind the legacy shared-workbook
feature — the OOXML sibling of the BIFF revision-log stream the legacy audit
found on neither fixture. Excel 2016 on this machine REFUSES to enable it:
`KeepChangeHistory = True` is accepted but `SaveAs(AccessMode=xlShared)` leaves
`MultiUserEditing` False, and no revision part appears in the saved package. The
feature is superseded by co-authoring. So it is opt-in, deprecated, absent from
every file either writer produces, and unverifiable here — not something to build
a module against.

CONCLUSION: neither format has per-session edit attribution, populated or
schema-defined. Forcing rsid logic onto object-identity GUIDs would produce a
module that reports confidently about a mechanism the file does not have.

THE REFUSAL THAT MATTERS MOST: RSIDS DO NOT ORDER
--------------------------------------------------
An rsid is RANDOM, not a counter. `00A11111` is not earlier than `00C33333` — it
is a different session, and the value carries no information about when. Sorting
sessions by value and presenting the result as an edit history is the standard
mistake in rsid forensics writeups, and it manufactures a confident, entirely
invented chronology.

This module therefore reports two things that ARE real — which sessions exist,
and where in the body each one's content sits — and nothing about when they
happened. `sessions_used` is sorted for DETERMINISM ONLY, so two runs over one
file produce identical bytes; the sort order means nothing else, which is worth
saying because a sorted list of hex values looks exactly like a chronology.
`TestRsidsDoNotOrder` fails if a chronology-shaped key ever appears in the output.

`w:rsidR`, NOT `w:rsidRPr`
--------------------------
A paragraph carries several rsid attributes and they mean different things:
  w:rsidR         the session that INSERTED this paragraph or run  <- what is read
  w:rsidRDefault  the default session for runs inside the paragraph <- also read
  w:rsidRPr       the session that last changed RUN PROPERTIES (a font, a bold)
  w:rsidP         the session that last changed PARAGRAPH PROPERTIES
  w:rsidDel       the session that deleted content (tracked changes)
Only the first two answer "who put this here". Reading `w:rsidRPr` as insertion
would report re-formatting an existing paragraph as inserted content, which is a
different event with a completely different meaning.

WHAT IS NORMAL, MEASURED, AND WHY TWO FINDINGS ARE NOT AVAILABLE
------------------------------------------------------------------
  NO RSIDS AT ALL IS NORMAL. MEASURED: every paragraph python-docx writes carries
  no rsid, while the settings.xml it inherits from its template holds a real
  nine-entry Word session table with `<w:rsidRoot w:val="00B47730"/>`. Any
  non-Word writer produces this. `NO_PARAGRAPH_RSID_ATTRIBUTION` is therefore
  informational — as a finding it would fire on every document this project can
  currently produce.

  MORE THAN ONE SESSION IS NORMAL. Two contiguous blocks of different rsids is a
  second sitting appending to a document. If "more than one rsid" were a finding,
  every edited document in the world would be tampered.

FINDINGS
--------
  RSID_NOT_IN_SESSION_TABLE   high  An rsid used in document.xml that
                                    settings.xml never declared. Word registers a
                                    session before stamping content with it, so
                                    this is two stores written together
                                    disagreeing — the rsid equivalent of module
                                    1's central directory forgetting a part that
                                    is still in the file. Hand-editing the XML
                                    produces it; Word does not.
  ISOLATED_PARAGRAPH_SESSION  low   A paragraph whose session differs from every
                                    neighbour it has. This is what inserting a
                                    sentence into finished text looks like — and
                                    equally what fixing a typo looks like.
  DOCUMENT_PART_UNREADABLE  medium  `word/document.xml` is in the package and
                                    holds no parseable XML.

DOCUMENT_PART_UNREADABLE WAS INFORMATIONAL AND IS NOW A FINDING
-----------------------------------------------------------------
It was filed beside SETTINGS_PART_ABSENT and DOCUMENT_BODY_ABSENT as one of the
reasons this module has nothing to say about a file. That reading was wrong in
one direction: the OTHER entries there describe documents that a reader opens
perfectly well and that simply carry no rsid signal, while an unparseable
`word/document.xml` is a .docx no reader can open at all. MEASURED, python-docx
on a zero-byte and on a truncated `word/document.xml`: `XMLSyntaxError: Document
is empty` and `XMLSyntaxError: AttValue: ' expected`. An informational entry
structurally cannot reach a verdict (verdict_classifier
.INFORMATIONAL_CONTRIBUTES_TO_VERDICT is False and asserted at runtime), so a
document that does not functionally exist was classifying CLEAN.

Declared MEDIUM, matching relationship_graph_audit.MAIN_PART_UNREADABLE, which is
the same condition for the two formats this module does not cover. Not high, for
that module's stated reason: the damage is LOUD — every reader refuses the file —
and an interrupted copy or a failed transfer produces it as readily as tampering.
FLAGGED_FOR_REVIEW is the honest answer, and it is the whole fix; the defect was
CLEAN, not an under-weighted flag.

DOCUMENT_PART_ABSENT stays informational, deliberately. A .docx with no
`word/document.xml` at all is already reported by module 1 as
ORPHANED_RELATIONSHIP_TARGET — the relationship naming it outlived it — and that
is the more specific statement. Promoting this one too would report one deletion
twice from two modules.

WHY THE DISCONTINUITY FINDING IS DECLARED LOW, AND WHAT WOULD RAISE IT
------------------------------------------------------------------------
No library available to this project writes per-paragraph rsids; only Word does.
Every rsid fixture in tests/ooxml_fixtures.py is stamped onto real python-docx
output, so the STRUCTURE under test is schema-correct and the mechanics are
genuinely exercised — but the DISTRIBUTION is invented. How many sessions a real
edited Word document carries, how large its clusters run, and how often an
ordinary edit leaves a single-paragraph session are all UNMEASURED. Until a
corpus of real Word documents settles that base rate, an isolated paragraph is
context, not evidence, and this module offers no threshold to tune.

KNOWN LIMITS, stated rather than discovered later:
  - Only body-level `<w:p>` elements are walked. Paragraphs inside tables,
    headers, footers, footnotes and text boxes carry rsids too and are not read
    here. A finding is about the body; the absence of one is not about the file.
  - Run-level (`<w:r>`) rsids are not analysed. A paragraph edited mid-sentence
    carries the intruding session on the run, not the paragraph, so this module
    sees insertion at paragraph granularity only.
  - `w:rsidDel` and tracked-change history are not read. That is revision markup,
    a separate mechanism, and conflating it with session identity would report a
    rejected edit as an insertion.
  - rsid recording can be turned off in Word entirely, and some pipelines strip
    it. Absence proves nothing at all.
"""

import os
import re
import zipfile
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_P_TAG = "{%s}p" % _W_NS
_BODY_TAG = "{%s}body" % _W_NS
_RSIDS_TAG = "{%s}rsids" % _W_NS
_RSID_TAG = "{%s}rsid" % _W_NS
_RSID_ROOT_TAG = "{%s}rsidRoot" % _W_NS
_VAL_ATTR = "{%s}val" % _W_NS

# The two attributes that answer "which session put this here". See the module
# docstring for why w:rsidRPr and w:rsidP are deliberately not among them.
_INSERTION_ATTRS = ("{%s}rsidR" % _W_NS, "{%s}rsidRDefault" % _W_NS)

DOCUMENT_PART = "word/document.xml"
SETTINGS_PART = "word/settings.xml"

# Findings, and what each is worth. Strings, so a later severity layer cannot
# find arithmetic already done here — same contract as modules 1 and 2.
RSID_SIGNAL_STRENGTH: Dict[str, str] = {
    "RSID_NOT_IN_SESSION_TABLE": "high",
    "DOCUMENT_PART_UNREADABLE": "medium",
    "ISOLATED_PARAGRAPH_SESSION": "low",
}

_FLAG_ORDER = ("RSID_NOT_IN_SESSION_TABLE", "DOCUMENT_PART_UNREADABLE",
               "ISOLATED_PARAGRAPH_SESSION")

_DOCX_EXTENSIONS = (".docx", ".docm")


@dataclass(frozen=True)
class IsolatedParagraph:
    """A paragraph whose editing session differs from every neighbour it has.

    `index` is its position among body paragraphs, zero-based. Position is the
    only ordering this module reports, and it is real — it comes from the
    document's own element order, not from the rsid value.
    """
    index: int
    rsid: str
    previous_rsid: Optional[str]
    next_rsid: Optional[str]


@dataclass(frozen=True)
class SessionRun:
    """A maximal stretch of consecutive paragraphs sharing one session."""
    rsid: Optional[str]
    start_index: int
    length: int


@dataclass
class RsidReport:
    """Word editing-session structure for one .docx. Findings, never a verdict."""
    path: str
    format: Optional[str] = None
    # False for any format without the mechanism. Distinguishes "no rsid signal
    # exists in this format" from "looked for rsid signal and found none".
    applicable: bool = False

    has_document_part: bool = False
    has_settings_part: bool = False
    has_session_table: bool = False
    # The sessions settings.xml declares. Sorted for DETERMINISM ONLY — the order
    # carries no chronology, because an rsid is a random value and not a counter.
    session_table: List[str] = field(default_factory=list)
    rsid_root: Optional[str] = None

    paragraphs_total: int = 0
    paragraphs_with_rsid: int = 0
    # Sessions actually used by body content. Sorted for determinism only; see
    # session_table above and the module docstring.
    sessions_used: List[str] = field(default_factory=list)
    rsids_not_in_session_table: List[str] = field(default_factory=list)

    session_runs: List[SessionRun] = field(default_factory=list)
    isolated_paragraphs: List[IsolatedParagraph] = field(default_factory=list)
    # Paragraphs holding no text. Reported because they are excluded from the
    # isolation test, and an exclusion nobody can see is one nobody can audit.
    empty_paragraphs: int = 0

    rsid_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    rsid_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_rsid_discontinuity(path: str) -> RsidReport:
    """Read one .docx's editing-session structure. Never raises."""
    report = RsidReport(path=path)
    extension = os.path.splitext(path)[1].lower()
    report.format = {".docx": "docx", ".docm": "docx", ".xlsx": "xlsx",
                     ".xlsm": "xlsx", ".pptx": "pptx", ".pptm": "pptx"}.get(extension)

    try:
        with zipfile.ZipFile(path) as archive:
            names = {info.filename for info in archive.infolist()}
            if extension not in _DOCX_EXTENSIONS:
                # Checked after the file opens so that a corrupt .xlsx is still
                # reported as corrupt rather than as out of scope.
                # "NO MECHANISM" is measured, not assumed: xlsx/pptx were driven
                # through three Office COM editing sessions each and carry only
                # per-object identity GUIDs (xr:uid, a16:creationId), never
                # per-session attribution. See the SCOPE section of the module
                # docstring for the full probe and what it retracts.
                report.informational.append("FORMAT_HAS_NO_RSID_MECHANISM")
                return report
            report.applicable = True
            report.has_document_part = DOCUMENT_PART in names
            report.has_settings_part = SETTINGS_PART in names
            document_xml = _read(archive, DOCUMENT_PART)
            settings_xml = _read(archive, SETTINGS_PART)
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:
        report.rsid_error = "could not open as an OOXML package: %s: %s" % (
            type(e).__name__, e)
        return report

    _read_session_table(report, settings_xml)
    paragraph_rsids, paragraph_has_text = _read_paragraph_rsids(
        report, document_xml)
    _build_runs(report, paragraph_rsids)
    _find_isolated(report, paragraph_rsids, paragraph_has_text)
    _check_registration(report)

    report.rsid_flags = [f for f in _FLAG_ORDER if f in set(report.rsid_flags)]
    return report


def _read(archive: zipfile.ZipFile, name: str) -> Optional[bytes]:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    try:
        with archive.open(info) as handle:
            return handle.read()
    except (zipfile.BadZipFile, RuntimeError, OSError):
        return None


def _read_session_table(report: RsidReport, settings_xml: Optional[bytes]) -> None:
    """The `<w:rsids>` table: every session the document admits to having had."""
    if settings_xml is None:
        report.informational.append("SETTINGS_PART_ABSENT")
        return
    try:
        root = ET.fromstring(settings_xml)
    except ET.ParseError:
        report.informational.append("SETTINGS_PART_UNREADABLE")
        return

    table = root.find(_RSIDS_TAG)
    if table is None:
        report.informational.append("SESSION_TABLE_ABSENT")
        return

    report.has_session_table = True
    root_element = table.find(_RSID_ROOT_TAG)
    if root_element is not None:
        report.rsid_root = _normalise(root_element.get(_VAL_ATTR))
    values = {_normalise(e.get(_VAL_ATTR)) for e in table.findall(_RSID_TAG)}
    report.session_table = sorted(v for v in values if v)


def _read_paragraph_rsids(
        report: RsidReport, document_xml: Optional[bytes]
) -> Tuple[List[Optional[str]], List[bool]]:
    """Per body paragraph: its rsid, and whether it holds any text.

    One entry per paragraph in document order, None where unattributed.

    Body-level `<w:p>` only — `body.findall` rather than `iter`, so a paragraph
    inside a table cell is not silently folded into the top-level sequence, where
    it would break the neighbour relationships every finding here is derived from.

    THE SECOND LIST IS RETURNED RATHER THAN RECOMPUTED. Emptiness is read off the
    same elements, in the same pass, and `_find_isolated` needs it to exclude the
    trailing paragraph mark — see its docstring. A side table keyed on the rsid
    list's `id()` was tried first and rejected: ids are reused after collection,
    so a stale entry could attach one document's emptiness to another's rsids.
    """
    if document_xml is None:
        report.informational.append("DOCUMENT_PART_ABSENT")
        return [], []
    try:
        root = ET.fromstring(document_xml)
    except ET.ParseError:
        # A FINDING, not informational: a .docx whose document part holds no
        # parseable XML is one no reader can open. See the module docstring for
        # why this one entry moved and why DOCUMENT_PART_ABSENT did not.
        report.rsid_flags.append("DOCUMENT_PART_UNREADABLE")
        return [], []

    body = root.find(_BODY_TAG)
    if body is None:
        report.informational.append("DOCUMENT_BODY_ABSENT")
        return [], []

    rsids: List[Optional[str]] = []
    has_text: List[bool] = []
    for paragraph in body.findall(_P_TAG):
        value = None
        for attribute in _INSERTION_ATTRS:
            value = _normalise(paragraph.get(attribute))
            if value:
                break
        rsids.append(value or None)
        has_text.append(_has_text(paragraph))
    report.empty_paragraphs = sum(1 for t in has_text if not t)

    report.paragraphs_total = len(rsids)
    report.paragraphs_with_rsid = sum(1 for r in rsids if r)
    report.sessions_used = sorted({r for r in rsids if r})

    if rsids and report.paragraphs_with_rsid == 0:
        # The ordinary state of any document not written by Word.
        report.informational.append("NO_PARAGRAPH_RSID_ATTRIBUTION")
    elif len(report.sessions_used) == 1:
        report.informational.append("SINGLE_EDITING_SESSION")
    return rsids, has_text


_T_TAG = "{%s}t" % _W_NS


def _has_text(paragraph) -> bool:
    """Does this paragraph carry any visible text?

    `<w:t>` content only. A paragraph holding nothing but a paragraph mark — the
    trailing one every Word body ends with, and the blank lines people leave
    between sections — carries an rsid without carrying any content that could
    have been inserted.
    """
    for node in paragraph.iter(_T_TAG):
        if (node.text or "").strip():
            return True
    return False


def _build_runs(report: RsidReport, rsids: Sequence[Optional[str]]) -> None:
    """Collapse the paragraph sequence into maximal same-session stretches.

    Reported alongside any finding rather than instead of one: a reader needs the
    shape around an isolated paragraph to judge it, and the runs are how the
    isolation was derived.
    """
    for index, rsid in enumerate(rsids):
        if report.session_runs and report.session_runs[-1].rsid == rsid:
            previous = report.session_runs[-1]
            report.session_runs[-1] = SessionRun(previous.rsid,
                                                 previous.start_index,
                                                 previous.length + 1)
        else:
            report.session_runs.append(SessionRun(rsid, index, 1))


def _find_isolated(report: RsidReport, rsids: Sequence[Optional[str]],
                   has_text: Optional[Sequence[bool]] = None) -> None:
    """Paragraphs SURROUNDED by a different session — content put into finished text.

    TWO CORRECTIONS OF 2026-08-27, both forced by real Word output. Measured over
    eight ordinary editing histories driven through real Word COM, one Word
    session per sitting, this finding fired on FOUR of the eight — and every one
    of the four was an APPEND, the commonest edit anyone makes.

    (1) AN EMPTY PARAGRAPH ASSERTS NOTHING, in either role.
        A WordprocessingML body always ends with a final paragraph mark, and that
        mark keeps the rsid of the session that created it. MEASURED, byte level,
        on a document created in one sitting and appended to in a second:

            p0..p4  rsidR=008765B6   the original five paragraphs
            p5      rsidR=001244CD   "Appended in session 2."
            p6      rsidR=008765B6   EMPTY — the trailing paragraph mark

        Word appends BEFORE that mark, so an appended paragraph is sandwiched
        between two old-session paragraphs and is structurally indistinguishable
        from an insertion into finished text. The empty mark was also reported
        isolated in its own right, on the strength of carrying no content at all.

    (2) ISOLATED MEANS SURROUNDED, SO IT REQUIRES TWO NEIGHBOURS.
        The previous rule judged a paragraph "against every neighbour it has",
        which for the last content paragraph means one neighbour. That is the
        definition of an append, not of an insertion. The docstring above this
        rule already made exactly this argument for appended BLOCKS — a block of
        two or more is not flagged because its members neighbour each other — and
        a block of one at the end of the document is the same event. It escaped
        only because the trailing mark made it look interior.

    (3) IT MUST INTERRUPT A RUN — the two neighbours must share a session WITH
        EACH OTHER. Corrections (1) and (2) took the false positive rate on those
        eight histories from 4/8 to 1/8, and the survivor was `create -> append
        -> append`: three sittings, each adding a paragraph at the end, leaving

            [S1 x5][S2 x1][S3 x1][S1 empty]

        S2 sits between S1 and S3 and differs from both, so it read as isolated —
        but nothing was inserted into anything. Three sessions appended in
        sequence produce exactly this, and the middle one of any such sequence is
        a run of length one by construction.

        The finding's own subject is content put INTO FINISHED TEXT, and that
        means it SPLIT a stretch that used to be contiguous. So the test is
        whether the paragraph interrupts one session, not merely whether it
        differs from two:

            [A][A][B][A][A]   B split a run of A. An interruption. FLAGGED.
            [A][B][C]         three sittings in order. Nothing was split. Not.

        This is a narrowing, and it is definitional rather than tuned — there is
        no threshold in it to have been fitted. It preserves every case in the
        suite that this finding exists for: `isolated_paragraph_rsid` (A A A B
        A A) and `alternating_rsids` (A B A B A B) both still fire.

    WHAT THIS DELIBERATELY DOES NOT DO. It does not demote the finding. A
    demotion would have left it firing on half of all ordinary editing at a
    quieter strength — still wrong, still on screen — while also weakening it on
    the documents where it is right. The condition was wrong, not the weight, in
    the same way and for the same reason as the ZIP sentinel fixed the same day.

    THE LIMIT, STATED. This measures a FALSE POSITIVE RATE on ordinary editing
    and nothing else. No tampered comparison group is constructible here: the
    whole difficulty is that an insertion and a typo correction look alike to
    Word, so there is no way to make Word write a pattern a forger would and an
    editor would not. Sensitivity is UNMEASURED, and on that draw the one
    genuine mid-document insertion produced no flag at all because Word reused
    the existing rsid. Do not quote this finding as validated in either
    direction. See evaluation/rsid_multisession_probe.py.
    """
    if has_text is None:
        has_text = [True] * len(rsids)

    # Positions that can carry or witness an insertion. An empty paragraph is
    # neither a subject nor a neighbour: it holds no content to have been
    # inserted, and it cannot testify that the content beside it is out of place.
    carriers = [i for i, rsid in enumerate(rsids)
                if rsid and (i >= len(has_text) or has_text[i])]

    for position, index in enumerate(carriers):
        rsid = rsids[index]
        # STRICTLY INTERIOR among content-bearing paragraphs. First and last have
        # one side only, and a run at either end of a document is a sitting that
        # started or continued it.
        if position == 0 or position == len(carriers) - 1:
            continue
        previous = rsids[carriers[position - 1]]
        following = rsids[carriers[position + 1]]
        # `previous == following` is correction (3): the paragraph must have
        # SPLIT a run, not merely sit on a boundary between two sittings.
        if previous != rsid and previous == following:
            report.isolated_paragraphs.append(
                IsolatedParagraph(index=index, rsid=rsid,
                                  previous_rsid=previous, next_rsid=following))
    if report.isolated_paragraphs:
        report.rsid_flags.append("ISOLATED_PARAGRAPH_SESSION")


def _check_registration(report: RsidReport) -> None:
    """Sessions used by content that settings.xml never declared.

    Skipped entirely when there is no table: with nothing to be absent from,
    reporting every rsid as unregistered would turn one missing element into a
    finding per paragraph and describe a different defect than the one present.
    """
    if not report.has_session_table:
        return
    declared = set(report.session_table) | ({report.rsid_root}
                                            if report.rsid_root else set())
    missing = sorted(r for r in report.sessions_used if r not in declared)
    if missing:
        report.rsids_not_in_session_table = missing
        report.rsid_flags.append("RSID_NOT_IN_SESSION_TABLE")


def _normalise(value: Optional[str]) -> Optional[str]:
    """Upper-case an rsid hex string. Word writes them upper-case; nothing
    guarantees an editor that touched the file did."""
    return value.strip().upper() if value else None
