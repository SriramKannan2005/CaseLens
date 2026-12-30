"""
biff_extractor.py — Phase 22, module 2. BIFF8 records inside an .xls Workbook stream.
======================================================================================
A .xls is a CFBF container whose `Workbook` stream is a flat sequence of BIFF8
records: a 2-byte type, a 2-byte length, then that many bytes. Substreams are
delimited by BOF (0x0809) and EOF (0x000A) — one for the workbook globals and one
per worksheet.

TWO SIGNALS THAT DO NOT TRANSFER, MEASURED RATHER THAN ASSUMED
===============================================================
Task 2c asked for the structural analogues of the existing PDF checks. Both
candidates were probed against real writer output before any of this was
written, and both turned out NOT to transfer. Recording why, because the
temptation to ship them anyway is the whole risk in porting a signal across
formats.

1. THERE IS NO APPEND-ONLY REVISION STRUCTURE IN BIFF8.
   PDF's incremental update chain works because a PDF is APPEND-ONLY: an edit
   writes a new xref section after the old bytes, and the old revision is still
   there to be read. Phase 20 module 1 reads real history out of that.
   BIFF8 has nothing of the kind. A save REWRITES the Workbook stream in place.
   MEASURED on real Excel 2016 output: 2 BOF records — workbook globals plus one
   worksheet — and no second copy of anything. The RRTABID (0x013D) and PROT4REV
   (0x01AF) records present in every file relate to SHARED-WORKBOOK change
   tracking, which is an opt-in collaboration feature with its own revision-log
   stream; neither fixture has that stream and an ordinary .xls never does.
   So `incremental_update_chain` has NO equivalent here and none is invented.
   `substreams` is reported as structure, and it is explicitly NOT a history.

2. THE TWO-METADATA-STORE CROSS-CHECK FIRES ON EVERY GENUINE FILE.
   A .xls really does carry "who wrote this" in two independent places — the
   BIFF WRITEACCESS record (0x005C) and the OLE \\x05SummaryInformation property
   set — which looks exactly like PDF's /Info-vs-XMP and OOXML's
   core.xml-vs-app.xml. It is not the same thing.
   MEASURED, on ONE clean Excel 2016 save, three different names:
       BIFF WRITEACCESS          'Sriram Kannan'   the Excel installation's user
       OLE  author               'Fixture Author'  a document property
       OLE  last_saved_by        'SRIRAM K'        the Windows account
   These are three different FACTS, not three copies of one fact. A check that
   flagged them for disagreeing would fire on every genuine Excel workbook in
   existence. So no such flag exists here. All three values are EXTRACTED and
   REPORTED — an analyst comparing them has real evidence — and the comparison
   is left to a human, which is the honest place for it given n=1 clean sample.
   This is the same call Phase 21 module 2 made when it rebuilt the OOXML
   metadata crosscheck around what actually overlaps instead of assuming the
   PDF shape carried over.

WHAT DOES TRANSFER, AND ITS CONTROL
====================================
NONZERO_DATA_AFTER_FINAL_EOF. Bytes after the last EOF record that are not zero
padding are content that ships inside the workbook and that Excel's record
reader will never reach — the BIFF analogue of OOXML's central-directory ghost.

The control is what makes it usable, and it very nearly killed the signal:
  MEASURED  xlwt pads the Workbook stream to a sector boundary and leaves 2381
            trailing bytes in one fixture and 813 in another — ALL ZERO.
  MEASURED  Excel 2016 sizes the stream exactly: 0 trailing bytes.
A naive "trailing data after final EOF" check would therefore fire on every
single file xlwt writes, which is a legitimate writer. Only NON-ZERO trailing
bytes are a finding, and the zero-padding count is reported separately as
`trailing_zero_padding` so the distinction is visible rather than buried.

THE BOF SUBSTREAM TYPE, AND THE TWO RULES THE CORPUS ACTUALLY SUPPORTS
========================================================================
Every BOF carries a `dt` field naming what the substream is. Until Phase 25 this
module EXTRACTED it, named it, reported it — and never checked it. MEASURED: a
BOF re-declared with dt=0x0099, a value the format has no name for, produced
`substream_type='unknown'` in the report and no finding at all; the workbook
classified CLEAN.

Two rules ship, and only two. Both are measured on this project's own corpus
rather than read off a specification:

  UNDEFINED_SUBSTREAM_TYPE     dt is not one of the six defined codes. The set is
                               closed — 0x0005 globals, 0x0006 VB module, 0x0010
                               worksheet, 0x0020 chart, 0x0040 macro sheet,
                               0x0100 workspace — and a value outside it is not a
                               substream this or any reader can name.
  WORKBOOK_GLOBALS_NOT_FIRST   substream 0 of a .xls is the workbook globals.
                               MEASURED 5/5 across both writers and 1, 4, 8 and
                               12 sheets: every file opens with dt=0x0005 and
                               nothing else ever appears at index 0.

WHAT IS DELIBERATELY NOT SHIPPED, AND WHY THIS IS THE SAME CALL PHASE 16 MADE
------------------------------------------------------------------------------
A position-to-type table for substreams 1..n is NOT shipped, even though this
corpus would appear to support one — every non-first substream in all five clean
files is a worksheet (0x0010). That apparent regularity is a CORPUS ARTIFACT: no
fixture here contains a chart sheet, a macro sheet or a VBA module, all of which
are legitimate substream types with their own defined codes. A table built from
this draw would encode "this project never made a chart", and it would fire on
the first real workbook that has one.

This is exactly the failure Phase 16 found at the specialist layer, where every
numeric threshold the prompts quoted turned out to be a literature value never
checked against this pipeline's distributions and fired on 0/128 real images.
The lesson transfers: a rule is shippable when the corpus can show it FAILING on
tampered input and HOLDING on clean input, and this corpus can do neither for
substream positions past the first.

CONSEQUENCE, stated so it is not later mistaken for an oversight: a globals BOF
re-declared as a worksheet or a chart at position 0 IS caught, by rule 2, because
position 0 is the one position the corpus pins. A worksheet BOF at position 1
re-declared as globals is NOT caught, and that is in scope of this decision
rather than outside it — catching it needs the position table this deliberately
does not ship. A chart-bearing .xls fixture is what would change that.

BOTH ARE `medium`. Neither is writer-producible, but both are a two-byte edit
inside a stream that ordinary truncation and repair tooling also disturbs, and
neither on its own says content was altered — the same reasoning that keeps
RECORD_LENGTH_EXCEEDS_STREAM and UNTERMINATED_SUBSTREAM off `high` in this
module. NONZERO_DATA_AFTER_FINAL_EOF stays the only `high` here because it is
the only one that puts unreachable CONTENT inside the file.

SIGNAL STRENGTH is per-flag, strings only, same contract as the OOXML modules:
a later severity layer must weigh these itself and must not find arithmetic
already done here.
"""

import os
import struct
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from document_pipeline.legacy.cfbf_parser import (
    CfbfContainer,
    parse_cfbf,
    read_stream,
)
from document_pipeline.legacy.ole_property_set import (
    PropertySetReport,
    read_property_sets,
)

# BIFF8 record types this module names. Everything else is counted by number —
# a record it cannot name is still a record, and dropping it would misreport the
# stream's shape.
REC_BOF = 0x0809
REC_EOF = 0x000A
REC_WRITEACCESS = 0x005C
REC_CODEPAGE = 0x0042
REC_FILEPASS = 0x002F
REC_BOUNDSHEET = 0x0085
REC_CONTINUE = 0x003C
REC_RRTABID = 0x013D
REC_PROT4REV = 0x01AF

_NAMED_RECORDS = {
    REC_BOF: "BOF", REC_EOF: "EOF", REC_WRITEACCESS: "WRITEACCESS",
    REC_CODEPAGE: "CODEPAGE", REC_FILEPASS: "FILEPASS",
    REC_BOUNDSHEET: "BOUNDSHEET", REC_CONTINUE: "CONTINUE",
    REC_RRTABID: "RRTABID", REC_PROT4REV: "PROT4REV",
}

# BOF substream types, from the record's dt field. A CLOSED SET: these six are
# the whole vocabulary, which is what makes "not in here" a finding rather than
# "a type this module has not been taught".
_SUBSTREAM_TYPES = {0x0005: "workbook_globals", 0x0006: "visual_basic_module",
                    0x0010: "worksheet", 0x0020: "chart",
                    0x0040: "macro_sheet", 0x0100: "workspace"}

# The one position this corpus pins. MEASURED 5/5 across xlwt and Excel 2016 at
# 1, 4, 8 and 12 sheets. Deliberately a single value and NOT a position-to-type
# table — see the module docstring for why the rest of the sequence is not
# shippable from this draw.
SUBSTREAM_GLOBALS = 0x0005

WORKBOOK_STREAM_NAMES = ("Workbook", "Book")

BIFF_SIGNAL_STRENGTH: Dict[str, str] = {
    # Content inside the file that the format's own reader cannot reach. The
    # same class of finding as OOXML's PART_ABSENT_FROM_CENTRAL_DIRECTORY.
    "NONZERO_DATA_AFTER_FINAL_EOF": "high",
    # A record whose declared length runs past the end of the stream. The stream
    # is internally inconsistent; benign truncation can also cause it, which is
    # why this is not `high`.
    "RECORD_LENGTH_EXCEEDS_STREAM": "medium",
    # A substream that opened and never closed.
    "UNTERMINATED_SUBSTREAM": "medium",
    # A BOF declaring a substream type outside the format's six defined codes.
    "UNDEFINED_SUBSTREAM_TYPE": "medium",
    # The first substream of a .xls is the workbook globals. The ONE position
    # this project's corpus pins; see the module docstring.
    "WORKBOOK_GLOBALS_NOT_FIRST": "medium",
}

_FLAG_ORDER = ("NONZERO_DATA_AFTER_FINAL_EOF", "RECORD_LENGTH_EXCEEDS_STREAM",
               "UNTERMINATED_SUBSTREAM", "UNDEFINED_SUBSTREAM_TYPE",
               "WORKBOOK_GLOBALS_NOT_FIRST")

_XLS_EXTENSIONS = (".xls", ".xlt", ".xla")
_MAX_RECORDS = 1 << 20


@dataclass(frozen=True)
class Substream:
    """One BOF..EOF region. STRUCTURE, EXPLICITLY NOT HISTORY.

    A .xls has one substream for the workbook globals and one per sheet. Two
    substreams mean two sheets' worth of structure, never two revisions — BIFF8
    rewrites in place and keeps no prior copy. Naming this `revisions` would
    manufacture an edit history out of a sheet count.
    """
    index: int
    substream_type: str
    type_code: int
    start_offset: int
    end_offset: Optional[int]
    record_count: int
    terminated: bool


@dataclass
class BiffReport:
    """What one .xls Workbook stream contains. Findings, never a verdict."""
    path: str
    applicable: bool = False
    has_workbook_stream: bool = False
    workbook_stream_name: Optional[str] = None
    workbook_stream_size: int = 0

    record_count: int = 0
    record_type_counts: Dict[str, int] = field(default_factory=dict)
    substreams: List[Substream] = field(default_factory=list)
    sheet_names: List[str] = field(default_factory=list)

    # "Who wrote this", from the BIFF stream itself. NOT the same fact as the
    # property set's author or last_saved_by — see the module docstring.
    write_access_user: Optional[str] = None
    code_page: Optional[int] = None
    is_encrypted: bool = False

    # The OLE property sets, reported alongside so an analyst can compare all
    # three names. No automatic comparison is made; the measurement in the
    # docstring is why.
    property_sets: Optional[PropertySetReport] = None

    trailing_bytes_after_final_eof: int = 0
    trailing_zero_padding: int = 0
    trailing_nonzero_bytes: int = 0

    biff_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    biff_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_biff(path: str, container: Optional[CfbfContainer] = None) -> BiffReport:
    """Read one .xls Workbook stream's BIFF8 records. Never raises.

    `container` lets a caller that has already parsed the CFBF pass it in rather
    than paying for a second full read — the aggregation layer does exactly that.
    """
    report = BiffReport(path=path)
    extension = os.path.splitext(path)[1].lower()

    if container is None:
        container = parse_cfbf(path)
    if not container.is_cfbf:
        report.biff_error = container.parse_error or "not a CFBF container"
        return report

    if extension not in _XLS_EXTENSIONS:
        # Checked AFTER the container opens, so a corrupt .doc is reported as
        # corrupt rather than as out of scope.
        report.informational.append("FORMAT_IS_NOT_BIFF")
        return report

    report.applicable = True
    # Property sets first: they are CFBF-level and are present (or absent)
    # regardless of whether the BIFF stream turns out to be readable.
    report.property_sets = read_property_sets(container)

    entry = None
    for name in WORKBOOK_STREAM_NAMES:
        entry = container.entry_by_name(name)
        if entry is not None:
            report.workbook_stream_name = name
            break
    if entry is None:
        report.biff_error = (
            "no Workbook stream; a .xls must carry one of %s"
            % (WORKBOOK_STREAM_NAMES,))
        return report

    report.has_workbook_stream = True
    raw = read_stream(container, entry)
    report.workbook_stream_size = len(raw)

    _walk_records(report, raw)
    _check_substream_types(report)
    _raise_flags(report)
    report.biff_flags = [f for f in _FLAG_ORDER if f in set(report.biff_flags)]
    return report


def _walk_records(report: BiffReport, raw: bytes) -> None:
    """Enumerate every BIFF record, in order, bounded.

    A record's declared length is data in a file, so a damaged or hostile stream
    can declare a length that runs past the end. That is recorded as a finding
    and the walk stops — continuing past it would mean picking an arbitrary
    resynchronisation point and reporting whatever it happened to land on.
    """
    offset = 0
    last_eof_end = 0
    open_substream: Optional[Tuple[int, int, int, int]] = None
    substream_records = 0
    substream_index = 0

    while offset + 4 <= len(raw):
        record_type, length = struct.unpack_from("<HH", raw, offset)

        # THE END OF THE RECORD STREAM. At the top level — no substream open —
        # BIFF8 allows only a BOF. Anything else means the records have finished
        # and what follows is trailing bytes, whether that is zero padding or
        # smuggled content.
        #
        # MEASURED, and this is not a refinement but a correctness fix: without
        # it the walk marches straight into xlwt's zero padding and reads it as
        # records, because a run of zeros parses as record type 0x0000 with
        # length 0 and the walk steps 4 bytes at a time through all of it. The
        # small xlwt fixture reported 704 records that way, of which about 595
        # were padding. It also mis-attributed smuggled bytes after the final
        # EOF as a malformed RECORD_LENGTH_EXCEEDS_STREAM finding rather than
        # as the trailing content they are.
        if open_substream is None and record_type != REC_BOF:
            break

        body_start = offset + 4
        if body_start + length > len(raw):
            report.biff_flags.append("RECORD_LENGTH_EXCEEDS_STREAM")
            report.informational.append(
                "record 0x%04X at offset %d declares %d bytes but only %d remain"
                % (record_type, offset, length, len(raw) - body_start))
            break

        name = _NAMED_RECORDS.get(record_type, "0x%04X" % record_type)
        report.record_type_counts[name] = report.record_type_counts.get(name, 0) + 1
        report.record_count += 1
        substream_records += 1
        body = raw[body_start:body_start + length]

        if record_type == REC_BOF:
            if open_substream is not None:
                # A BOF inside an open substream. Close the previous one as
                # unterminated rather than nesting — BIFF8 substreams do not nest.
                start, type_code, index, records = open_substream
                report.substreams.append(_substream(
                    index, type_code, start, None, records, False))
                report.biff_flags.append("UNTERMINATED_SUBSTREAM")
            type_code = struct.unpack_from("<H", body, 2)[0] if len(body) >= 4 else 0
            open_substream = (offset, type_code, substream_index, 0)
            substream_index += 1
            substream_records = 0
        elif record_type == REC_EOF:
            last_eof_end = body_start + length
            if open_substream is not None:
                start, type_code, index, _records = open_substream
                report.substreams.append(_substream(
                    index, type_code, start, last_eof_end, substream_records, True))
                open_substream = None
        elif record_type == REC_WRITEACCESS:
            report.write_access_user = _biff8_string(body)
        elif record_type == REC_CODEPAGE and len(body) >= 2:
            report.code_page = struct.unpack_from("<H", body, 0)[0]
        elif record_type == REC_FILEPASS:
            # An encrypted workbook. Everything past this point is ciphertext, so
            # the record walk continues (record headers stay readable) but no
            # extracted value from beyond here would mean anything.
            report.is_encrypted = True
            report.informational.append("WORKBOOK_IS_ENCRYPTED")
        elif record_type == REC_BOUNDSHEET:
            name_text = _boundsheet_name(body)
            if name_text:
                report.sheet_names.append(name_text)

        offset = body_start + length
        if report.record_count > _MAX_RECORDS:
            report.informational.append(
                "record walk abandoned after %d records" % _MAX_RECORDS)
            break

    if open_substream is not None:
        start, type_code, index, _records = open_substream
        report.substreams.append(_substream(
            index, type_code, start, None, substream_records, False))
        report.biff_flags.append("UNTERMINATED_SUBSTREAM")

    _measure_trailing(report, raw, last_eof_end)


def _substream(index: int, type_code: int, start: int, end: Optional[int],
               records: int, terminated: bool) -> Substream:
    return Substream(
        index=index, substream_type=_SUBSTREAM_TYPES.get(type_code, "unknown"),
        type_code=type_code, start_offset=start, end_offset=end,
        record_count=records, terminated=terminated)


def _measure_trailing(report: BiffReport, raw: bytes, last_eof_end: int) -> None:
    """Split what is after the last EOF into padding and content.

    THE SPLIT IS THE WHOLE SIGNAL. Measured: xlwt pads the Workbook stream to a
    sector boundary and leaves 2381 zero bytes in one fixture and 813 in
    another, while Excel 2016 leaves none. Counting trailing bytes without
    separating out the zeros would flag every file xlwt has ever written.
    """
    if last_eof_end <= 0 or last_eof_end > len(raw):
        return
    tail = raw[last_eof_end:]
    report.trailing_bytes_after_final_eof = len(tail)
    report.trailing_nonzero_bytes = sum(1 for byte in tail if byte)
    report.trailing_zero_padding = len(tail) - report.trailing_nonzero_bytes


def _check_substream_types(report: BiffReport) -> None:
    """The two rules the corpus supports. Deliberately not a third.

    Runs after the record walk so it reads the substreams as they were actually
    found, rather than deciding anything mid-walk — a BOF's meaning depends on
    what came before it, and the walk is the only thing that knows that.

    An EMPTY substream list is not a finding here. A Workbook stream with no BOF
    at all is already described by the walk (no records, or a
    RECORD_LENGTH_EXCEEDS_STREAM break), and inventing a third statement about it
    would report one damaged stream twice.
    """
    if not report.substreams:
        return

    for substream in report.substreams:
        if substream.type_code not in _SUBSTREAM_TYPES:
            report.biff_flags.append("UNDEFINED_SUBSTREAM_TYPE")
            report.informational.append(
                "substream %d declares type 0x%04X, which is not one of the six "
                "the format defines" % (substream.index, substream.type_code))

    first = report.substreams[0]
    if first.type_code != SUBSTREAM_GLOBALS:
        report.biff_flags.append("WORKBOOK_GLOBALS_NOT_FIRST")
        report.informational.append(
            "the first substream declares type 0x%04X (%s); a .xls opens with "
            "the workbook globals" % (first.type_code, first.substream_type))


def _raise_flags(report: BiffReport) -> None:
    if report.trailing_nonzero_bytes > 0:
        report.biff_flags.append("NONZERO_DATA_AFTER_FINAL_EOF")


def _biff8_string(body: bytes) -> Optional[str]:
    """A BIFF8 unicode string: 2-byte char count, 1-byte flags, then the chars.

    MEASURED, and the reason the fallback below exists: Excel writes a proper
    BIFF8 string here (cch=13, grbit=0, 'Sriram Kannan' space-padded to 112
    bytes) but xlwt writes the bare text 'None' padded to 112 with no length
    prefix at all. Parsing xlwt's record as a BIFF8 string reads cch from the
    letters 'No' and produces garbage, so a record that does not look like a
    valid BIFF8 string is read as plain padded text instead.
    """
    if len(body) < 3:
        return None
    cch, grbit = struct.unpack_from("<HB", body, 0)
    if grbit in (0, 1) and 0 < cch <= 255:
        width = 2 if grbit & 0x01 else 1
        needed = 3 + cch * width
        if needed <= len(body):
            blob = body[3:needed]
            text = (blob.decode("utf-16-le", "replace") if width == 2
                    else blob.decode("latin-1", "replace"))
            return text.rstrip(" \x00") or None
    return body.decode("latin-1", "replace").rstrip(" \x00") or None


def _boundsheet_name(body: bytes) -> Optional[str]:
    """The sheet name from a BOUNDSHEET record (position 4, flags 2, then name)."""
    if len(body) < 8:
        return None
    cch = body[6]
    grbit = body[7]
    width = 2 if grbit & 0x01 else 1
    blob = body[8:8 + cch * width]
    if not blob:
        return None
    return (blob.decode("utf-16-le", "replace") if width == 2
            else blob.decode("latin-1", "replace"))
