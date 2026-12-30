"""
doc_content_audit.py — Phase 26, module 4. Does the content stream hold a document?
====================================================================================
.doc and .ppt had NO content-level check of any kind. `cfbf_parser` reads sectors,
`ole_stream_audit` compares the FAT against the directory, and `biff_extractor` is
correctly .xls-only — so a .doc or .ppt whose main content stream was zeroed,
filled with garbage, or stripped of its identifying bytes passed through every
one of them and classified CLEAN. MEASURED in the Phase 25 audit, on real Word
2016 and PowerPoint 2016 output: an entirely destroyed `WordDocument` stream and
an entirely destroyed `PowerPoint Document` stream both produced zero findings.

The two behaviours behind that one verdict were different, and both are why this
module exists:
  .ppt   PowerPoint REFUSES to open it. The same shape as the OOXML pipeline's
         main-part-unreadable gap: a document that does not functionally exist.
  .doc   Word SILENTLY RECOVERS it into an empty document. Not "does not exist" —
         content substitution. The body of the document is gone, Word shows a
         blank page without complaint, and nothing in this pipeline said a word.

WHY A NEW MODULE RATHER THAN AN EXISTING ONE
---------------------------------------------
This is the `page_tree_audit` shape, not the `metadata_crosscheck` shape. The
other three modules were never scoped to read stream CONTENT: cfbf_parser is
infrastructure that emits no flags at all (`CONTRIBUTES_NO_FLAGS`, asserted at
runtime), ole_stream_audit's entire subject is the FAT-versus-directory
contradiction and it deliberately says nothing about what a sector contains, and
biff_extractor's .xls-only scope is a decision this project has now defended
twice. Folding a Word/PowerPoint reader into any of them would break a boundary
each of them is tested on.

WHAT IT READS, AND WHAT IT REFUSES TO
--------------------------------------
THIS IS NOT A DOCUMENT PARSER AND MUST NOT BECOME ONE. No text is extracted, no
piece table is walked, no record stream is enumerated. It reads FOUR fields
total, and every one of them is a claim the file makes about ITSELF:

  the main content stream exists and is not empty
  its identifying bytes say what format it is
  `.doc`  the FIB's own `fibRgLw97.cbMac` — how many bytes of the stream Word
          says are in use — must fit inside the stream
  `.ppt`  the `Current User` stream's `offsetToCurrentEdit` must land on a record
          inside `PowerPoint Document` whose type is RT_UserEditAtom

The last two are declared-versus-actual checks, the same class as the PDF
pipeline's /Count-versus-actual and the OOXML pipeline's content-type
validation. They are the reason this module is worth more than a magic-byte
sniffer, and Phase 26's probe is what settled that — see below.

WHAT THE PROBE MEASURED, AND THE TWO RULES IT REJECTED
--------------------------------------------------------
Sixteen adversarial variants against real Word and PowerPoint output, plus real
minimal documents (a single empty paragraph; a single blank slide) built through
COM specifically to establish the floor rather than guess it.

  presence alone                 caught  1/14
  presence + magic               caught 10/14
  presence + magic + SIZE FLOOR  caught 10/14   <- ADDS EXACTLY NOTHING
  presence + magic + cbMac/UserEditAtom   caught 15/16, 0 false positives

A SIZE FLOOR WAS REJECTED ON MEASUREMENT, not on taste. MEASURED: every real
`WordDocument` stream on record is EXACTLY 4096 bytes — a single empty paragraph
and a five-paragraph document produce byte-identical stream sizes, because the
allocation is sector-aligned and content-independent. Size therefore has no
discriminating power whatsoever for .doc. For .ppt the only floor derivable is
201891 bytes, taken from n=2 samples of one PowerPoint version; that number is
that version's template baggage, not a property of the format, and a leaner
writer would trip it immediately.

A NONZERO-BYTE FLOOR WAS ALSO REJECTED. It would catch the two hollowed-out
variants (13 and 5 nonzero bytes against a real minimum of 431 and 167323) but it
catches 4/6 where the structural checks catch 5/6, and it is a threshold read off
three samples of one Office version — the exact shape Phase 16 rejected when
every numeric threshold the specialists' prompts quoted turned out to fire on
0/128 real images, and the shape Phase 25's Class D refused when it declined to
ship a substream position table.

THE ONE CASE THAT STILL SLIPS THROUGH, stated rather than discovered later: a
.doc whose first 68 bytes are preserved byte-for-byte — so `cbMac` is the
writer's own value — and whose remaining 4028 bytes are zeroed. 27 nonzero bytes,
valid magic, self-consistent header, no finding. Catching it requires following
`cbMac` into the text and walking the piece table, which is document parsing and
is out of scope by the same restraint that keeps biff_extractor .xls-only. It is
recorded here so the boundary is a decision rather than an omission.

ONE FLAG SET, NOT ONE PER FORMAT
---------------------------------
The .doc and .ppt behaviours differ in what a READER does, and that difference is
deliberately NOT encoded here. This module cannot observe Word's recovery
behaviour, that behaviour varies by Word version, and putting it into a severity
scale would bake an unverifiable runtime claim into a static declaration. The
flags split on WHAT WAS OBSERVED instead — absent, unrecognisable, or
self-contradictory — and the format is named in the finding's detail, where it
belongs.

ALL THREE ARE `medium`, matching the OOXML pipeline's MAIN_PART_UNREADABLE and
DOCUMENT_PART_UNREADABLE for the identical defect class, which is deliberate:
the same damage to the same kind of document should not read as one severity in
a .docx and another in a .doc. `high` in this pipeline means no writer produces
it AND no benign cause exists — ORPHANED_SECTOR_CHAIN,
SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES. A destroyed content stream fails the second
test: an interrupted copy, a failed transfer or a bad sector produces it as
readily as an edit does.
"""

import os
import struct
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from document_pipeline.legacy.cfbf_parser import (
    CfbfContainer,
    parse_cfbf,
    read_stream,
)

# The main content stream of each format, and the extensions that carry it.
WORD_CONTENT_STREAM = "WordDocument"
POWERPOINT_CONTENT_STREAM = "PowerPoint Document"
POWERPOINT_USER_STREAM = "Current User"

_DOC_EXTENSIONS = (".doc", ".dot")
_PPT_EXTENSIONS = (".ppt", ".pot", ".pps")

# `wIdent`, the first two bytes of a Word FIB. MEASURED 0xA5EC on every Word 2016
# .doc on record; the other three are the older writers the format defines and
# are accepted so this does not refuse a genuine Word 6/95 document.
WORD_IDENTS = (0xA5EC, 0xA5DC, 0xA5DB, 0xA5FF)

# PowerPoint record types. A record header is recVer/recInstance (2 bytes),
# recType (2), recLen (4) — so recType lives at offset 2 of any record.
RT_DOCUMENT = 0x03E8            # opens the PowerPoint Document stream
RT_CURRENT_USER_ATOM = 0x0FF6   # opens the Current User stream
RT_USER_EDIT_ATOM = 0x0FF5      # what offsetToCurrentEdit must point at

_RECORD_HEADER_SIZE = 8
_RECTYPE_OFFSET = 2

# `fibRgLw97.cbMac` — the count of bytes of the WordDocument stream in use. It
# sits after the 32-byte FIB base, `csw` (2), `fibRgW97` (28) and `cslw` (2).
_FIB_CBMAC_OFFSET = 0x40

# `offsetToCurrentEdit` inside the CurrentUserAtom: an 8-byte record header, then
# size (4) and headerToken (4).
_CURRENT_EDIT_OFFSET = 16

DOC_CONTENT_SIGNAL_STRENGTH: Dict[str, str] = {
    # The stream a reader needs is not there, or holds nothing.
    "CONTENT_STREAM_ABSENT_OR_EMPTY": "medium",
    # Present and non-empty, but it does not identify as this format.
    "CONTENT_STREAM_NOT_RECOGNISABLE": "medium",
    # Right format, contradicting itself: the stream's own declared structure
    # does not fit the stream. The QUIET one — a reader may still open it.
    "CONTENT_STREAM_INTERNALLY_INCONSISTENT": "medium",
}

_FLAG_ORDER = ("CONTENT_STREAM_ABSENT_OR_EMPTY",
               "CONTENT_STREAM_NOT_RECOGNISABLE",
               "CONTENT_STREAM_INTERNALLY_INCONSISTENT")


@dataclass(frozen=True)
class ContentFinding:
    """One observation about the main content stream, and what produced it."""
    stream: str
    reason: str
    declared: Optional[int] = None
    actual: Optional[int] = None


@dataclass
class DocContentReport:
    """What one .doc/.ppt's content stream says about itself. No verdict."""
    path: str
    # False for any format this module has no content check for. Distinguishes
    # "no content signal exists here" from "looked and found nothing wrong" —
    # the same distinction rsid_discontinuity.applicable draws.
    applicable: bool = False
    format: Optional[str] = None

    content_stream_name: Optional[str] = None
    content_stream_present: bool = False
    content_stream_size: int = 0
    identifier: Optional[int] = None
    identifier_recognised: bool = False

    findings: List[ContentFinding] = field(default_factory=list)
    content_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    content_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def audit_document_content(path: str,
                           container: Optional[CfbfContainer] = None
                           ) -> DocContentReport:
    """Read one .doc/.ppt's main content stream. Never raises.

    `container` lets a caller that has already parsed the CFBF pass it in rather
    than paying for a second full read; the aggregation layer does exactly that.
    """
    report = DocContentReport(path=path)
    extension = os.path.splitext(path)[1].lower()

    if container is None:
        container = parse_cfbf(path)
    if not container.is_cfbf:
        report.content_error = container.parse_error or "not a CFBF container"
        return report

    report.format = ("doc" if extension in _DOC_EXTENSIONS else
                     "ppt" if extension in _PPT_EXTENSIONS else None)
    if report.format is None:
        # Checked AFTER the container opens, so a corrupt .xls is reported as
        # corrupt rather than as out of scope. Same order, and the same shape of
        # informational marker, as biff_extractor.FORMAT_IS_NOT_BIFF.
        report.informational.append("FORMAT_IS_NOT_WORD_OR_POWERPOINT")
        return report

    report.applicable = True
    report.content_stream_name = (WORD_CONTENT_STREAM if report.format == "doc"
                                 else POWERPOINT_CONTENT_STREAM)

    entry = container.entry_by_name(report.content_stream_name)
    raw = read_stream(container, entry) if entry is not None else b""
    report.content_stream_present = entry is not None and entry.type_name == "stream"
    report.content_stream_size = len(raw)

    if not report.content_stream_present or not raw:
        # NOT the same statement as ole_stream_audit's ORPHANED_SECTOR_CHAIN, and
        # the two are not in correspondence: an editor that drops the entry AND
        # frees its chain leaves no orphan at all and only this finding. Where
        # both do fire they are different facts about one edit, and the verdict
        # is a max, so nothing is counted twice.
        report.findings.append(ContentFinding(
            stream=report.content_stream_name,
            reason=("the stream is absent from the directory"
                    if not report.content_stream_present
                    else "the stream is present but holds no bytes"),
            declared=entry.size if entry is not None else None,
            actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_ABSENT_OR_EMPTY")
        return _finish(report)

    if report.format == "doc":
        _audit_word(report, raw)
    else:
        _audit_powerpoint(report, container, raw)
    return _finish(report)


def _finish(report: DocContentReport) -> DocContentReport:
    report.content_flags = [f for f in _FLAG_ORDER if f in set(report.content_flags)]
    return report


def _audit_word(report: DocContentReport, raw: bytes) -> None:
    """`WordDocument`: does it identify as Word, and does its FIB fit?"""
    if len(raw) < 2:
        report.findings.append(ContentFinding(
            stream=WORD_CONTENT_STREAM,
            reason="too short to hold a FIB identifier", actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_NOT_RECOGNISABLE")
        return

    (report.identifier,) = struct.unpack_from("<H", raw, 0)
    report.identifier_recognised = report.identifier in WORD_IDENTS
    if not report.identifier_recognised:
        report.findings.append(ContentFinding(
            stream=WORD_CONTENT_STREAM,
            reason="FIB wIdent is 0x%04X, which is not a Word document identifier"
                   % report.identifier))
        report.content_flags.append("CONTENT_STREAM_NOT_RECOGNISABLE")
        return

    # DECLARED VERSUS ACTUAL. cbMac is Word's own count of the bytes of this
    # stream that are in use; a value of zero or one past the end of the stream
    # is the file contradicting itself. Read and compared — never followed.
    if len(raw) < _FIB_CBMAC_OFFSET + 4:
        report.findings.append(ContentFinding(
            stream=WORD_CONTENT_STREAM,
            reason="the stream is shorter than the FIB header it claims to carry",
            declared=_FIB_CBMAC_OFFSET + 4, actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_INTERNALLY_INCONSISTENT")
        return

    (cbmac,) = struct.unpack_from("<I", raw, _FIB_CBMAC_OFFSET)
    if cbmac == 0 or cbmac > len(raw):
        report.findings.append(ContentFinding(
            stream=WORD_CONTENT_STREAM,
            reason=("the FIB declares %d bytes in use; the stream holds %d"
                    % (cbmac, len(raw))),
            declared=cbmac, actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_INTERNALLY_INCONSISTENT")


def _audit_powerpoint(report: DocContentReport, container: CfbfContainer,
                      raw: bytes) -> None:
    """`PowerPoint Document`: does it open with a Document record, and does the
    Current User stream point at a real edit?"""
    if len(raw) < _RECORD_HEADER_SIZE:
        report.findings.append(ContentFinding(
            stream=POWERPOINT_CONTENT_STREAM,
            reason="too short to hold a record header", actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_NOT_RECOGNISABLE")
        return

    (report.identifier,) = struct.unpack_from("<H", raw, _RECTYPE_OFFSET)
    report.identifier_recognised = report.identifier == RT_DOCUMENT
    if not report.identifier_recognised:
        report.findings.append(ContentFinding(
            stream=POWERPOINT_CONTENT_STREAM,
            reason="the stream opens with record type 0x%04X, not a Document "
                   "record (0x%04X)" % (report.identifier, RT_DOCUMENT)))
        report.content_flags.append("CONTENT_STREAM_NOT_RECOGNISABLE")
        return

    user = container.entry_by_name(POWERPOINT_USER_STREAM)
    current = read_stream(container, user) if user is not None else b""
    if len(current) < _CURRENT_EDIT_OFFSET + 4:
        report.findings.append(ContentFinding(
            stream=POWERPOINT_USER_STREAM,
            reason=("the Current User stream is absent" if user is None
                    else "the Current User stream is too short to hold an edit "
                         "pointer"),
            actual=len(current)))
        report.content_flags.append("CONTENT_STREAM_INTERNALLY_INCONSISTENT")
        return

    (rectype,) = struct.unpack_from("<H", current, _RECTYPE_OFFSET)
    if rectype != RT_CURRENT_USER_ATOM:
        report.findings.append(ContentFinding(
            stream=POWERPOINT_USER_STREAM,
            reason="opens with record type 0x%04X, not a CurrentUserAtom (0x%04X)"
                   % (rectype, RT_CURRENT_USER_ATOM)))
        report.content_flags.append("CONTENT_STREAM_NOT_RECOGNISABLE")
        return

    # DECLARED VERSUS ACTUAL, ACROSS TWO STREAMS. The Current User stream says
    # where the most recent edit lives inside PowerPoint Document; a real deck
    # has a UserEditAtom sitting exactly there. Read one field, check one record
    # type — the record stream itself is never walked.
    (offset,) = struct.unpack_from("<I", current, _CURRENT_EDIT_OFFSET)
    if offset + _RECORD_HEADER_SIZE > len(raw):
        report.findings.append(ContentFinding(
            stream=POWERPOINT_USER_STREAM,
            reason=("the current-edit pointer is %d, past the end of the %d-byte "
                    "content stream" % (offset, len(raw))),
            declared=offset, actual=len(raw)))
        report.content_flags.append("CONTENT_STREAM_INTERNALLY_INCONSISTENT")
        return

    (pointed_at,) = struct.unpack_from("<H", raw, offset + _RECTYPE_OFFSET)
    if pointed_at != RT_USER_EDIT_ATOM:
        report.findings.append(ContentFinding(
            stream=POWERPOINT_CONTENT_STREAM,
            reason=("the current-edit pointer leads to record type 0x%04X, not a "
                    "UserEditAtom (0x%04X)" % (pointed_at, RT_USER_EDIT_ATOM)),
            declared=offset))
        report.content_flags.append("CONTENT_STREAM_INTERNALLY_INCONSISTENT")
