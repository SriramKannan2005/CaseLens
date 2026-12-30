"""
ole_property_set.py — decode the \\x05SummaryInformation property sets. NO FLAGS.
=================================================================================
Every legacy Office container stores its document properties the same way, in two
OLE property-set streams that sit beside the format-specific payload:

  \\x05SummaryInformation          title, author, last author, timestamps,
                                  the creating application
  \\x05DocumentSummaryInformation  company, manager, category

This is CFBF-level, not format-level: a .doc, a .xls and a .ppt all carry the
same two streams with the same layout. That is exactly why this is its own module
rather than living in biff_extractor.py — an .xls-specific home would mean
reimplementing it for .doc and .ppt, and three copies of a binary decoder is
three chances to get the FILETIME epoch wrong in only two of them.

WHY NOT cfbf_parser.py: that module is the SECTOR-CHAIN reader. It answers
"which bytes belong to this stream". This module answers "what do those bytes
mean", which is a different layer, and it gets its bytes by calling
cfbf_parser.read_stream — so the CFBF reading still happens in exactly one place.

MEASURED, on real Excel 2016 output: author=b'Fixture Author',
last_saved_by=b'SRIRAM K', creating_application=b'Microsoft Excel', with real
create/last-save FILETIMEs. On xlwt output there is NO SummaryInformation stream
at all, so `present` is False and every field is None — which is a fact about the
writer, not about tampering, and is why `present` exists as a separate field
rather than being inferred from an empty author.

EMITS NO FLAGS. Like cfbf_parser this is a measurement layer. Whether two names
disagreeing means anything is a question for a forensic module, and the answer
turns out to be delicate — see biff_extractor's docstring for the measurement
that shows a naive cross-check firing on every genuine Excel file.
"""

import datetime
import struct
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from document_pipeline.legacy.cfbf_parser import CfbfContainer, read_stream

# Property-set format identifiers, as they appear in the section list.
FMTID_SUMMARY = "F29F85E0-4FF9-1068-AB91-08002B27B3D9"
FMTID_DOC_SUMMARY = "D5CDD502-2E9C-101B-9397-08002B2CF9AE"

# SummaryInformation property IDs.
PID_CODEPAGE = 1
_SUMMARY_PIDS = {
    2: "title", 3: "subject", 4: "author", 5: "keywords", 6: "comments",
    7: "template", 8: "last_saved_by", 9: "revision_number",
    10: "total_editing_time", 11: "last_printed", 12: "created",
    13: "last_saved", 14: "page_count", 15: "word_count", 16: "char_count",
    18: "creating_application", 19: "security",
}

# DocumentSummaryInformation property IDs.
_DOC_SUMMARY_PIDS = {
    2: "category", 14: "manager", 15: "company", 5: "line_count",
    6: "paragraph_count", 23: "app_version",
}

# Variant types this decoder understands. Anything else is recorded by number
# rather than guessed at — a misread variant produces a confident wrong value.
VT_EMPTY = 0
VT_NULL = 1
VT_I2 = 2
VT_I4 = 3
VT_BOOL = 11
VT_I8 = 20
VT_LPSTR = 30
VT_LPWSTR = 31
VT_FILETIME = 64

# FILETIME counts 100-nanosecond intervals since 1601-01-01 UTC. Getting this
# epoch wrong yields dates about 369 years out, which look plausible enough in a
# report to be believed.
_FILETIME_EPOCH = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
_HUNDRED_NS = 10_000_000


@dataclass
class PropertySetReport:
    """What one container's two property-set streams say. Measurements only."""
    present: bool = False
    summary_present: bool = False
    doc_summary_present: bool = False

    title: Optional[str] = None
    subject: Optional[str] = None
    author: Optional[str] = None
    last_saved_by: Optional[str] = None
    keywords: Optional[str] = None
    comments: Optional[str] = None
    template: Optional[str] = None
    revision_number: Optional[str] = None
    creating_application: Optional[str] = None
    company: Optional[str] = None
    manager: Optional[str] = None
    category: Optional[str] = None

    # Presentable ISO strings, not datetimes: a datetime is something
    # json.dumps refuses, and the reports this feeds must serialise.
    created: Optional[str] = None
    last_saved: Optional[str] = None
    last_printed: Optional[str] = None
    total_editing_time_seconds: Optional[int] = None

    code_page: Optional[int] = None
    # Variant types encountered that this decoder does not read. Recorded by
    # number so a future reader knows what it is missing, rather than silently
    # dropping them.
    unsupported_variants: List[int] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def read_property_sets(container: CfbfContainer,
                       data: Optional[bytes] = None) -> PropertySetReport:
    """Decode both property-set streams from an already-parsed container.

    Never raises. A stream that will not decode leaves `error` set and whatever
    was read before the failure in place.
    """
    report = PropertySetReport()
    summary = container.entry_by_name("SummaryInformation")
    doc_summary = container.entry_by_name("DocumentSummaryInformation")

    if summary is not None:
        report.summary_present = True
        _decode_into(report, read_stream(container, summary, data), _SUMMARY_PIDS)
    if doc_summary is not None:
        report.doc_summary_present = True
        _decode_into(report, read_stream(container, doc_summary, data),
                     _DOC_SUMMARY_PIDS)

    report.present = report.summary_present or report.doc_summary_present
    if not report.present:
        # MEASURED: xlwt writes no property-set stream at all. That is a fact
        # about the writer, not a finding about the document, so it is a note.
        report.notes.append("NO_PROPERTY_SET_STREAM")
    return report


def _decode_into(report: PropertySetReport, raw: bytes,
                 pid_names: Dict[int, str]) -> None:
    if len(raw) < 28:
        report.error = "property-set stream is %d bytes; the header alone is 28" % len(raw)
        return
    try:
        byte_order, _fmt = struct.unpack_from("<HH", raw, 0)
        if byte_order != 0xFFFE:
            report.notes.append(
                "property-set byte-order mark is 0x%04X, not 0xFFFE" % byte_order)
        (section_count,) = struct.unpack_from("<I", raw, 24)
        for index in range(min(section_count, 8)):
            at = 28 + index * 20
            if at + 20 > len(raw):
                report.notes.append("section %d runs past the stream" % index)
                break
            (offset,) = struct.unpack_from("<I", raw, at + 16)
            _decode_section(report, raw, offset, pid_names)
    except (struct.error, ValueError, UnicodeDecodeError) as e:
        report.error = "%s: %s" % (type(e).__name__, e)


def _decode_section(report: PropertySetReport, raw: bytes, section_offset: int,
                    pid_names: Dict[int, str]) -> None:
    if section_offset + 8 > len(raw):
        report.notes.append("section offset %d is past the stream" % section_offset)
        return
    _size, count = struct.unpack_from("<II", raw, section_offset)

    # The code page governs how every VT_LPSTR in the section decodes, and it is
    # itself a property in the section — so it is read in a first pass. Decoding
    # a cp1251 author as latin-1 produces a name that is wrong but printable,
    # which is worse than failing.
    code_page = report.code_page
    entries = []
    for i in range(min(count, 512)):
        at = section_offset + 8 + i * 8
        if at + 8 > len(raw):
            break
        pid, offset = struct.unpack_from("<II", raw, at)
        entries.append((pid, section_offset + offset))
        if pid == PID_CODEPAGE:
            value = _read_variant(report, raw, section_offset + offset, None)
            if isinstance(value, int):
                # Stored as a SIGNED 16-bit value, so code pages above 32767
                # (65001 == UTF-8) arrive negative.
                code_page = value if value >= 0 else value + 65536
                report.code_page = code_page

    for pid, offset in entries:
        name = pid_names.get(pid)
        if name is None:
            continue
        value = _read_variant(report, raw, offset, code_page)
        if value is None:
            continue
        _store(report, name, value)


def _store(report: PropertySetReport, name: str, value: Any) -> None:
    if name == "total_editing_time":
        # Stored as FILETIME-style 100ns units of DURATION, not a point in time.
        if isinstance(value, int):
            report.total_editing_time_seconds = value // _HUNDRED_NS
        return
    if name in ("created", "last_saved", "last_printed"):
        if isinstance(value, str):
            setattr(report, name, value)
        return
    if not hasattr(report, name):
        return
    if isinstance(value, bytes):
        value = value.decode("latin-1", "replace")
    setattr(report, name, value if isinstance(value, str) else str(value))


def _read_variant(report: PropertySetReport, raw: bytes, offset: int,
                  code_page: Optional[int]) -> Any:
    if offset + 4 > len(raw):
        return None
    (vt,) = struct.unpack_from("<I", raw, offset)
    body = offset + 4
    try:
        if vt in (VT_EMPTY, VT_NULL):
            return None
        if vt == VT_I2:
            return struct.unpack_from("<h", raw, body)[0]
        if vt == VT_I4:
            return struct.unpack_from("<i", raw, body)[0]
        if vt == VT_I8:
            return struct.unpack_from("<q", raw, body)[0]
        if vt == VT_BOOL:
            return bool(struct.unpack_from("<h", raw, body)[0])
        if vt == VT_LPSTR:
            (length,) = struct.unpack_from("<I", raw, body)
            blob = raw[body + 4:body + 4 + length]
            return _decode_lpstr(blob, code_page)
        if vt == VT_LPWSTR:
            (length,) = struct.unpack_from("<I", raw, body)
            blob = raw[body + 4:body + 4 + length * 2]
            return blob.decode("utf-16-le", "replace").rstrip("\x00")
        if vt == VT_FILETIME:
            (ticks,) = struct.unpack_from("<Q", raw, body)
            return _filetime(ticks)
    except (struct.error, ValueError):
        return None
    if vt not in report.unsupported_variants:
        report.unsupported_variants.append(vt)
    return None


def _decode_lpstr(blob: bytes, code_page: Optional[int]) -> str:
    """An 8-bit string, decoded through the section's declared code page.

    Falls back to latin-1, which cannot raise and therefore cannot lose a value
    to an exception — a mangled author is still evidence, a missing one is not.
    """
    blob = blob.split(b"\x00", 1)[0]
    if code_page == 65001:
        return blob.decode("utf-8", "replace")
    if code_page:
        try:
            return blob.decode("cp%d" % code_page, "replace")
        except LookupError:
            pass
    return blob.decode("latin-1", "replace")


def _filetime(ticks: int) -> Optional[str]:
    """A FILETIME as an ISO-8601 UTC string, or None if it is not a real time.

    Zero means "not set" and is extremely common — returning the 1601 epoch for
    it would put a date on every document that never had one.
    """
    if ticks <= 0:
        return None
    try:
        moment = _FILETIME_EPOCH + datetime.timedelta(microseconds=ticks // 10)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.isoformat()
