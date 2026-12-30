"""
metadata_crosscheck.py — Phase 21, module 2. What a document says about itself.
===============================================================================
An OOXML package describes itself in `docProps/core.xml` (Dublin Core: creator,
created, modified, revision, lastModifiedBy) and `docProps/app.xml` (extended
properties: Application, AppVersion, TotalTime, Words, Pages, Template). This
module reads both, plus a third store nobody thinks of as metadata, and reports
where they contradict each other.

WHY THIS IS NOT A FIELD-BY-FIELD MIRROR OF THE PDF MODULE
----------------------------------------------------------
Phase 20's metadata_crosscheck compares a PDF's `/Info` dictionary against its
XMP packet, and that works because the two stores hold THE SAME FACTS — Producer
in both, CreationDate in both, ModDate in both — with nothing keeping them
synchronised. OOXML's two stores are not two copies of one thing. They hold
DIFFERENT facts and barely overlap: there is no Application in core.xml and no
created date in app.xml. Mirroring Phase 20's `comparisons: List[FieldComparison]`
shape here would produce a list that is empty by construction, which is why that
shape is deliberately NOT carried over. What IS carried over is the discipline:
the flags/informational split, the presentable-strings output, the never-raises
contract, and the refusal to emit a verdict.

The honest overlap is a single pair, and it is a good one:

  app.xml's `TotalTime` (minutes of editing) against the window between
  core.xml's `dcterms:created` and `dcterms:modified`.

Neither part knows the other exists, and editing for longer than the document
has existed is impossible rather than merely odd. That is this module's
equivalent of the PDF two-store disagreement, arrived at by looking for what
actually overlaps rather than by mapping field names across formats.

THE THIRD STORE: ZIP ENTRY TIMESTAMPS
--------------------------------------
Every ZIP entry carries a DOS date_time written by the ARCHIVER, not by the
application. No document-metadata editor touches it, and no OOXML writer exposes
it. MEASURED across all three writers: a single save produces exactly ONE
distinct timestamp for the whole package — 17 parts for a .docx, 38 for a .pptx,
one date_time. So a part carrying a timestamp hours away from the rest was
written by something that rewrote that part alone, which is what a ZIP tool does
and what an application save does not. This has no PDF analogue; nothing about it
is inherited from Phase 20.

DECLARED "medium", AND EXACTLY WHICH HALF IS MEASURED
------------------------------------------------------
  MEASURED: python-docx, openpyxl and python-pptx each emit one uniform
  timestamp per package.
  NOT MEASURED: what Microsoft Word does across a real multi-save, and how often
  Office's known 1980-01-01 normalisation appears in the wild. No real Office
  document was available. Until one is, this finding is worth less than the two
  arithmetically impossible ones and is declared accordingly.

THE TIMEZONE TRAP, MEASURED — THE SAME CLASS OF BUG AS PHASE 20'S
-------------------------------------------------------------------
`core.xml` writes W3CDTF, normally UTC (`2026-08-17T04:55:45Z`). A ZIP date_time
is LOCAL WALL TIME, zoneless, at 2-second resolution (`10:25:44` for that same
instant on a UTC+05:30 machine). Comparing them as they arrive reports a
five-and-a-half hour discrepancy on a package whose stores agree exactly — a
false positive on every document written outside UTC, which is most of them.
Phase 20 module 2 hit the identical class of bug with pypdf returning /Info dates
aware and XMP dates naive. Everything here is converted to aware UTC before any
comparison, and `TestTimezoneNormalisation` pins both directions.

WHAT IS RECORDED BUT NOT FLAGGED, AND WHY THAT LIST IS LONG HERE
-----------------------------------------------------------------
MEASURED, and the single most important fact for anyone extending this module:
TWO OF THE THREE WRITERS SHIP FOSSILISED TEMPLATE METADATA VERBATIM.

  python-docx   dcterms:created 2013-12-23T23:15:00Z, Application "Microsoft
                Macintosh Word", TotalTime 0, Words 0 — on a document written
                today, with three paragraphs of text in it
  python-pptx   dcterms:created 2013-01-27T09:14:16Z, cp:lastModifiedBy
                "Steve Canny"
  openpyxl      created == modified == now, Application names openpyxl honestly

So a 2026 .docx truthfully claims it was made in 2013 by Word on a Mac by nobody.
Two consequences, both of which shape this module:

  `TEMPLATE_FOSSIL_TIMESTAMP` (creation long before the archive was written) is
  INFORMATIONAL. It is a real provenance statement — this document inherited its
  creation date from a template — and it fires on clean output from two of three
  writers, so as a finding it would be noise.

  The Application string is NEVER checked against anything. There is nothing here
  it could honestly be checked against: it names what the template's author used,
  not what wrote the file. It is reported, with
  `APPLICATION_STRING_UNVERIFIABLE` recorded alongside so a reader is not invited
  to trust it.

app.xml's content statistics are WRITER-DECLARED, not counted: python-docx writes
`Words 0` for a document containing three paragraphs. They are reported as
declared and not corrected. Comparing declared against actual is a real signal
and a different module — it has to read word/document.xml.

KNOWN LIMITS, stated rather than discovered later:
  - `docProps/custom.xml` (user-defined properties) is not read. It carries no
    field that cross-checks against anything here.
  - A ZIP timestamp has 2-second resolution and no timezone. The comparisons use
    a 120-second tolerance, which means a same-minute discrepancy is invisible.
    That is the correct trade against the DOS format's own precision.
  - Clock skew is indistinguishable from tampering in every timestamp finding
    here. A machine with a wrong clock produces real findings.
"""

import datetime
import os
import zipfile
from collections import Counter
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

from document_pipeline.ooxml.relationship_graph_audit import _EXT_TO_FORMAT

_UTC = datetime.timezone.utc

CORE_PART = "docProps/core.xml"
APP_PART = "docProps/app.xml"

_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_DCTERMS_NS = "http://purl.org/dc/terms/"
_APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"

# A ZIP date_time is 2-second resolution and zoneless. Comparing two of them, or
# one against a W3CDTF timestamp, inside a couple of minutes is comparing noise.
_TIME_TOLERANCE_SECONDS = 120

# `TotalTime` is whole MINUTES and rounds up, so a genuine 62-second edit is
# reported as 2. Without a minute of slack, python-pptx's real output (TotalTime
# 1, lifetime 102 seconds) reads as impossible.
_EDITING_ROUNDING_SECONDS = 60

# Creation this far before the archive was written is a template fossil, not an
# event. 30 days is comfortably past any plausible save-after-creation delay and
# far short of the 13-year gaps the two fossilised templates actually produce.
_FOSSIL_THRESHOLD_SECONDS = 30 * 24 * 3600

# ── THE MS-DOS ZERO DATE, AND WHY IT IS NOT A TIMESTAMP ──────────────────────
# A ZIP entry's date_time is an MS-DOS field whose epoch is 1980-01-01 00:00:00;
# a zeroed field decodes to exactly that tuple. Microsoft Office writes it
# DELIBERATELY into every part of every OOXML package it saves — normalising the
# archive so two saves of identical content produce identical bytes, and so the
# package does not leak a per-part edit history.
#
# MEASURED 2026-08-27, real Office documents built through COM, one save each:
#     Word    word_plain.docx   11/11 entries (1980, 1, 1, 0, 0, 0)
#     Excel   excel_plain.xlsx  10/10 entries (1980, 1, 1, 0, 0, 0)
#     PPT     ppt_plain.pptx    41/41 entries (1980, 1, 1, 0, 0, 0)
# ...against python-docx, which writes the real wall clock: 17/17 entries at
# (2026, 8, 27, 23, 18, 32).
#
# THAT ASYMMETRY IS WHY THIS SURVIVED THE SUITE. Every OOXML fixture in tests/
# comes from python-docx, openpyxl or python-pptx, all three of which write real
# timestamps. The check below therefore passed on 100% of the fixtures and fired
# on 100% of real Office output — six for six, all three applications, in the
# probe that found it. This module's own docstring predicted it and said so:
# "NOT MEASURED: ... how often Office's known 1980-01-01 normalisation appears
# in the wild. No real Office document was available." One is now.
#
# THE SENTINEL IS TESTED ON THE RAW DOS TUPLE, NEVER ON THE CONVERTED INSTANT.
# `zip_time_to_utc` reads a DOS stamp as local wall time, so the sentinel lands
# on a DIFFERENT UTC instant in every timezone — 1979-12-31T18:30Z on the
# UTC+05:30 machine this was measured on, 1980-01-01T05:00Z at UTC-05:00.
# Matching the converted value would mean writing a timezone into a constant.
_DOS_EPOCH_DATE_TIME = (1980, 1, 1, 0, 0, 0)


def is_normalised_zip_stamp(date_time: Sequence[int]) -> bool:
    """Is this the DOS zero date — a normalisation rather than a time?

    A part carrying it says nothing about when it was archived, so no check that
    reads a TIME from an entry may read this one. It is not evidence of tampering
    and it is not evidence of anything else.
    """
    return tuple(date_time)[:6] == _DOS_EPOCH_DATE_TIME


def _timed_entries(entries: Sequence[Tuple[str, Sequence[int]]]) -> List[Tuple]:
    """The entries that actually carry a time. Sentinels dropped."""
    return [(name, dt) for name, dt in entries
            if not is_normalised_zip_stamp(dt)]

# Findings, and what each is worth. Strings, so a later severity layer cannot
# find arithmetic already done here — same contract as module 1.
METADATA_SIGNAL_STRENGTH: Dict[str, str] = {
    # Arithmetically impossible. A document cannot be modified before it exists,
    # and cannot be edited for longer than it has existed.
    "MODIFIED_BEFORE_CREATED": "high",
    "EDITING_TIME_EXCEEDS_DOCUMENT_LIFETIME": "high",
    # Real, and half-measured. See the module docstring.
    "ZIP_ENTRY_TIMESTAMPS_INCONSISTENT": "medium",
    "ZIP_ENTRY_PREDATES_DOCUMENT_CREATION": "medium",
    # A corrupt field is a fact about the file, not about its history.
    "MALFORMED_DATE_FIELD": "low",
}

_FLAG_ORDER = ("MODIFIED_BEFORE_CREATED", "EDITING_TIME_EXCEEDS_DOCUMENT_LIFETIME",
               "ZIP_ENTRY_TIMESTAMPS_INCONSISTENT",
               "ZIP_ENTRY_PREDATES_DOCUMENT_CREATION", "MALFORMED_DATE_FIELD")

_CONTENT_FIELDS = ("Words", "Pages", "Slides", "Paragraphs", "Lines",
                   "Characters", "CharactersWithSpaces", "Notes", "HiddenSlides")


@dataclass
class OoxmlMetadataReport:
    """What one OOXML package's metadata stores say, and where they disagree."""
    path: str
    format: Optional[str] = None
    file_size_bytes: Optional[int] = None
    has_core_properties: bool = False
    has_app_properties: bool = False

    # core.xml, reported as the literals the document carries. Presentable
    # strings rather than datetimes: a datetime is something json.dumps refuses,
    # and a normalised string is no longer what the file says.
    created: Optional[str] = None
    modified: Optional[str] = None
    last_printed: Optional[str] = None
    creator: Optional[str] = None
    last_modified_by: Optional[str] = None
    revision: Optional[str] = None
    title: Optional[str] = None

    # app.xml
    application: Optional[str] = None
    app_version: Optional[str] = None
    company: Optional[str] = None
    template: Optional[str] = None
    editing_time_minutes: Optional[int] = None
    content_scope: Dict[str, int] = field(default_factory=dict)

    # Derived, and reported so a finding can be checked without re-running this.
    lifetime_seconds: Optional[int] = None      # signed: negative == impossible

    # The ZIP timestamp store
    distinct_zip_timestamps: int = 0
    zip_timestamp_earliest: Optional[str] = None
    zip_timestamp_latest: Optional[str] = None
    outlying_zip_entries: List[str] = field(default_factory=list)
    # How many entries carry the DOS zero date instead of a time. Reported
    # rather than silently dropped: a reader comparing `distinct_zip_timestamps`
    # against the checks that did not run needs to see where the difference
    # went, and "every entry is normalised" is a real fact about the package.
    normalised_zip_entries: int = 0

    malformed_date_fields: List[str] = field(default_factory=list)
    metadata_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    metadata_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Time normalisation — everything becomes aware UTC before anything is compared
# ─────────────────────────────────────────────────────────────────────────────

def parse_w3cdtf(literal: str) -> Optional[datetime.datetime]:
    """Parse a W3CDTF timestamp to aware UTC. None if it is not one.

    `datetime.fromisoformat` on Python 3.9 rejects the trailing `Z` that OOXML
    writes on essentially every date, so the suffix is translated before parsing
    rather than the parse being abandoned.
    """
    text = (literal or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    # A zoneless date is assumed UTC. Unavoidable; the caller records it.
    return parsed.replace(tzinfo=_UTC) if parsed.tzinfo is None \
        else parsed.astimezone(_UTC)


def has_explicit_timezone(literal: str) -> bool:
    text = (literal or "").strip()
    return bool(text) and (text.endswith(("Z", "z")) or "+" in text[10:]
                           or text[10:].count("-") > 0)


def zip_time_to_utc(date_time: Sequence[int]) -> datetime.datetime:
    """A ZIP DOS date_time to aware UTC.

    A DOS timestamp is LOCAL WALL TIME with no zone recorded, so the only
    defensible reading is the reading a ZIP tool on this machine would give it:
    `astimezone()` on a naive datetime applies the local offset. On a UTC+05:30
    machine that is the difference between agreeing with core.xml and reporting a
    five-and-a-half-hour discrepancy on every clean file.
    """
    naive = datetime.datetime(*tuple(date_time)[:6])
    return naive.astimezone(_UTC)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def crosscheck_ooxml_metadata(path: str) -> OoxmlMetadataReport:
    """Read an OOXML package's metadata stores and cross-check them.

    Never raises. A file that will not open is a finding about the file, and a
    forensic tool that dies on hostile input reports nothing about the input.
    """
    report = OoxmlMetadataReport(path=path)
    report.format = _EXT_TO_FORMAT.get(os.path.splitext(path)[1].lower())

    try:
        report.file_size_bytes = os.path.getsize(path)
    except OSError:
        pass

    try:
        with zipfile.ZipFile(path) as z:
            entries = [(i.filename, i.date_time) for i in z.infolist()]
            core_xml = _read_optional(z, CORE_PART)
            app_xml = _read_optional(z, APP_PART)
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:
        report.metadata_error = "could not open as an OOXML package: %s: %s" % (
            type(e).__name__, e)
        return report

    _read_core(report, core_xml)
    _read_app(report, app_xml)
    _read_zip_timestamps(report, entries)

    created = _parse_field(report, "core.created", report.created)
    modified = _parse_field(report, "core.modified", report.modified)
    _check_ordering(report, created, modified)
    _check_editing_time(report, created, modified)
    _check_zip_against_creation(report, created, entries)
    _note_fossil_template(report, created, entries)

    report.metadata_flags = [f for f in _FLAG_ORDER if f in set(report.metadata_flags)]
    return report


def _read_optional(z: zipfile.ZipFile, name: str) -> Optional[bytes]:
    """Read a part if the package has it. Absence is normal, not an error.

    `getinfo` + `open` rather than `read(name)`: with two entries of one name
    `read` silently returns the last, and module 1's whole reason for existing is
    that a package can carry two. This module reports what a READER would see, so
    it takes the same entry a reader takes — but it takes it deliberately rather
    than by accident.
    """
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    try:
        with z.open(info) as fh:
            return fh.read()
    except (zipfile.BadZipFile, RuntimeError, OSError):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# The two docProps stores
# ─────────────────────────────────────────────────────────────────────────────

def _read_core(report: OoxmlMetadataReport, raw: Optional[bytes]) -> None:
    if raw is None:
        report.informational.append("CORE_PROPERTIES_ABSENT")
        return
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        report.informational.append("CORE_PROPERTIES_UNREADABLE")
        return

    report.has_core_properties = True
    report.created = _text(root, "{%s}created" % _DCTERMS_NS)
    report.modified = _text(root, "{%s}modified" % _DCTERMS_NS)
    report.last_printed = _text(root, "{%s}lastPrinted" % _CP_NS)
    report.creator = _text(root, "{%s}creator" % _DC_NS)
    report.title = _text(root, "{%s}title" % _DC_NS)
    report.last_modified_by = _text(root, "{%s}lastModifiedBy" % _CP_NS)
    report.revision = _text(root, "{%s}revision" % _CP_NS)


def _read_app(report: OoxmlMetadataReport, raw: Optional[bytes]) -> None:
    if raw is None:
        report.informational.append("APP_PROPERTIES_ABSENT")
        return
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        report.informational.append("APP_PROPERTIES_UNREADABLE")
        return

    report.has_app_properties = True
    report.application = _text(root, "{%s}Application" % _APP_NS)
    report.app_version = _text(root, "{%s}AppVersion" % _APP_NS)
    report.company = _text(root, "{%s}Company" % _APP_NS)
    report.template = _text(root, "{%s}Template" % _APP_NS)

    total_time = _text(root, "{%s}TotalTime" % _APP_NS)
    if total_time is not None:
        try:
            report.editing_time_minutes = int(total_time)
        except ValueError:
            report.malformed_date_fields.append("app.total_time")
            report.metadata_flags.append("MALFORMED_DATE_FIELD")

    for name in _CONTENT_FIELDS:
        value = _text(root, "{%s}%s" % (_APP_NS, name))
        if value is not None:
            try:
                report.content_scope[name] = int(value)
            except ValueError:
                pass

    if report.application:
        # Reported, never trusted. MEASURED: python-docx claims "Microsoft
        # Macintosh Word" on every file it writes.
        report.informational.append("APPLICATION_STRING_UNVERIFIABLE")

    words = report.content_scope.get("Words", 0)
    if words > 0 and report.editing_time_minutes == 0:
        # True, worth recording, and not evidence: template instantiation, format
        # converters and automated pipelines all produce it.
        report.informational.append("CONTENT_WITHOUT_EDITING_TIME")


def _text(root: ET.Element, tag: str) -> Optional[str]:
    """An element's text, or None. Two different kinds of empty, both absent.

    MEASURED: python-docx writes `<dc:title/>`, `<cp:keywords/>` and
    `<cp:category/>` on every document — self-closed, no text node at all, caught
    by the `element.text is None` check. A field holding only whitespace is a
    SEPARATE case, caught by the strip: it is a field a person typed into and
    cleared, and returning "   " would let a caller print a title that is not one.
    Both collapse to None so that "cleared" and "never set" cannot be told apart
    by accident downstream — a distinction this module has no evidence for.
    """
    element = root.find(tag)
    if element is None or element.text is None:
        return None
    text = element.text.strip()
    return text or None


# ─────────────────────────────────────────────────────────────────────────────
# The third store
# ─────────────────────────────────────────────────────────────────────────────

def _read_zip_timestamps(report: OoxmlMetadataReport,
                         entries: Sequence[Tuple[str, Sequence[int]]]) -> None:
    """Summarise the archive's own timestamps and name any outliers.

    The outlier test is against the MODAL timestamp, not the mean or the range: a
    package is written in one pass and then one part is replaced, so the honest
    question is "which entries disagree with the bulk", and a mean would be
    dragged toward a single distant outlier until nothing looked like an outlier.
    """
    if not entries:
        return

    report.normalised_zip_entries = sum(
        1 for _name, dt in entries if is_normalised_zip_stamp(dt))

    stamps = {name: zip_time_to_utc(dt) for name, dt in entries}
    report.distinct_zip_timestamps = len({tuple(dt) for _, dt in entries})
    report.zip_timestamp_earliest = min(stamps.values()).isoformat()
    report.zip_timestamp_latest = max(stamps.values()).isoformat()

    # THE OUTLIER TEST DELIBERATELY DOES *NOT* EXCLUDE NORMALISED ENTRIES, which
    # is the opposite of what the two time comparisons below do, so the reason is
    # worth stating. Those two read a TIME out of an entry, and a sentinel has
    # none. This one asks whether the entries AGREE WITH EACH OTHER, and there
    # the sentinel is data: an Office package is normalised uniformly, so a
    # package that is 1980 everywhere except one part is one where something
    # rewrote that part after Office was finished with it. Excluding sentinels
    # here would delete exactly that signal — it would leave one surviving
    # timestamp, unanimous with itself, and no finding.
    modal = Counter(tuple(dt) for _, dt in entries).most_common(1)[0][0]
    modal_utc = zip_time_to_utc(modal)
    outliers = sorted(
        name for name, when in stamps.items()
        if abs((when - modal_utc).total_seconds()) > _TIME_TOLERANCE_SECONDS)
    if outliers:
        report.outlying_zip_entries = outliers
        report.metadata_flags.append("ZIP_ENTRY_TIMESTAMPS_INCONSISTENT")


# ─────────────────────────────────────────────────────────────────────────────
# The cross-checks
# ─────────────────────────────────────────────────────────────────────────────

def _parse_field(report: OoxmlMetadataReport, label: str,
                 literal: Optional[str]) -> Optional[datetime.datetime]:
    """Parse one date literal, recording it by name if it will not parse.

    The zoneless-date observation is made HERE rather than at read time, and only
    for a literal that actually parsed. Reporting "assumed UTC" about
    "yesterday-ish" claims an interpretation of a value that was never
    interpreted — two true-sounding notes about one field that contradict each
    other.
    """
    if literal is None:
        return None
    parsed = parse_w3cdtf(literal)
    if parsed is None:
        report.malformed_date_fields.append(label)
        report.metadata_flags.append("MALFORMED_DATE_FIELD")
        return None
    if not has_explicit_timezone(literal) and \
            "DATE_TIMEZONE_ABSENT_ASSUMED_UTC" not in report.informational:
        report.informational.append("DATE_TIMEZONE_ABSENT_ASSUMED_UTC")
    return parsed


def _check_ordering(report: OoxmlMetadataReport,
                    created: Optional[datetime.datetime],
                    modified: Optional[datetime.datetime]) -> None:
    """`modified` before `created`, and the signed gap either way.

    Signed deliberately. An unsigned magnitude makes "modified four hours before
    it was created" read identically to "modified four hours after", and the
    whole finding is the direction.
    """
    if created is None or modified is None:
        return
    report.lifetime_seconds = int((modified - created).total_seconds())
    if report.lifetime_seconds < 0:
        report.metadata_flags.append("MODIFIED_BEFORE_CREATED")


def _check_editing_time(report: OoxmlMetadataReport,
                        created: Optional[datetime.datetime],
                        modified: Optional[datetime.datetime]) -> None:
    """app.xml's TotalTime against core.xml's window — the one honest overlap."""
    if report.editing_time_minutes is None or report.lifetime_seconds is None:
        return
    if report.lifetime_seconds < 0:
        return              # already reported as impossible; do not count it twice
    claimed = report.editing_time_minutes * 60
    if claimed > report.lifetime_seconds + _EDITING_ROUNDING_SECONDS:
        report.metadata_flags.append("EDITING_TIME_EXCEEDS_DOCUMENT_LIFETIME")


def _check_zip_against_creation(
        report: OoxmlMetadataReport, created: Optional[datetime.datetime],
        entries: Sequence[Tuple[str, Sequence[int]]]) -> None:
    """A part archived before the document claims to have been created.

    Only this direction. The opposite — creation long before the archive — is the
    ordinary case and the fossilised-template case both, and is recorded as an
    observation instead.

    NORMALISED ENTRIES ARE EXCLUDED BEFORE THE COMPARISON, and that is the whole
    correction of 2026-08-27. The DOS zero date is not an early archive time, it
    is the ABSENCE of an archive time — see `is_normalised_zip_stamp`. Reading it
    as a time made every real Office document report that it had been archived in
    1980 and created decades later, which is this finding's exact wording and was
    a false positive on six of six real files.

    WHY THE ENTRY IS DROPPED RATHER THAN THE FLAG DEMOTED. A demotion would have
    left the flag firing on 100% of real Office output at a lower strength: still
    wrong, still on screen, and now also quieter on the files where it is right.
    The check is not too aggressive — it is being fed a value that is not a
    timestamp, and the fix is to stop feeding it one. On a package whose entries
    DO carry times the behaviour here is byte-for-byte what it was.

    A package where every entry is normalised has NO archive-time store to
    compare against, so nothing is compared and nothing is claimed. That is
    recorded as an observation, because "this package does not timestamp its
    parts" is a true and occasionally useful statement about it — and because a
    check that silently does not run is one nobody can audit.
    """
    if created is None or not entries:
        return
    timed = _timed_entries(entries)
    if not timed:
        report.informational.append("ZIP_TIMESTAMPS_NORMALISED")
        return
    earliest = min(zip_time_to_utc(dt) for _, dt in timed)
    if (created - earliest).total_seconds() > _TIME_TOLERANCE_SECONDS:
        report.metadata_flags.append("ZIP_ENTRY_PREDATES_DOCUMENT_CREATION")


def _note_fossil_template(report: OoxmlMetadataReport,
                          created: Optional[datetime.datetime],
                          entries: Sequence[Tuple[str, Sequence[int]]]) -> None:
    """Creation long before the archive was written — a template's date, inherited.

    INFORMATIONAL, and the module docstring explains why at length: python-docx
    and python-pptx both ship 2013 creation dates on documents written today, so
    as a finding this fires on clean output from two of three writers.
    """
    if created is None or not entries:
        return
    # Same exclusion, same reason: this reads an archive TIME, and a normalised
    # entry has none. It cannot produce a false POSITIVE here (it is
    # informational, and the sentinel is early rather than late) but it would
    # produce a false NEGATIVE — a genuinely fossilised template inside a
    # normalised package would compare against 1980 and never be noticed.
    timed = _timed_entries(entries)
    if not timed:
        return
    latest = max(zip_time_to_utc(dt) for _, dt in timed)
    if (latest - created).total_seconds() > _FOSSIL_THRESHOLD_SECONDS:
        report.informational.append("TEMPLATE_FOSSIL_TIMESTAMP")
