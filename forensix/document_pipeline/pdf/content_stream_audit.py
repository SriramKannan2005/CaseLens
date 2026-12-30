"""
content_stream_audit.py — can the PDF produce the content it says a page has?
==============================================================================
The sixth PDF module, and the PDF member of a family the other two pipelines
already had: OOXML's MAIN_PART_UNREADABLE / DOCUMENT_PART_UNREADABLE and
legacy's CONTENT_STREAM_* flags. All three answer one question — the container
NAMES the content a reader is supposed to render; is that content actually
there and actually readable? PDF was the last format with no answer to it, and
it is the format that has had the most module-level attention across this audit
arc, which is exactly why nobody noticed.

THE MODULE INVENTORY THAT ESTABLISHED THE GAP
----------------------------------------------
All five pre-existing modules were read for any access to a page's `/Contents`.
The result is not "thin coverage", it is none:

  incremental_update_chain  the ONLY module that mentions /Contents at all, and
                            it uses it as a LABEL: `_content_stream_refs` regexes
                            object numbers out of the raw bytes so `_role_of` can
                            call object 4 "content" in its per-revision roles. It
                            never resolves the object, never fetches it, never
                            decodes it. A /Contents pointing at an object that
                            does not exist is still counted as a content ref.
  metadata_crosscheck       reads /Info and XMP.
  font_subset_anomaly       walks pages, but for /Resources /Font. It reaches
                            the page dictionary and does not look at /Contents.
  embedded_action_scan      reads /OpenAction, /AA, /Names /JavaScript, annots.
  page_tree_audit           walks the page TREE: /Kids, /Count, cycles. Its
                            question is whether the tree agrees with itself; it
                            reaches every leaf and never opens one.

MEASURED, five adversarial fixtures against all five modules in isolation: every
one classified CLEAN, and every one produced flags IDENTICAL to a control that
appended an ordinary revision with a good content stream (INCREMENTAL_UPDATES_
PRESENT and nothing else). The delta between a document whose page content is
destroyed and one whose page content is fine is exactly zero flags.

WHY A NEW MODULE RATHER THAN A CHECK ADDED TO page_tree_audit
--------------------------------------------------------------
page_tree_audit is the tempting host: it already walks to every page leaf and
holds the page dictionary that /Contents lives in, so the check looks like one
more read at a node already in hand. It is still the wrong host, on the criterion
this pipeline already wrote down when module 5 itself was added.

  THE CRITERION, from module 5's probe: if existing modules' JOBS REQUIRE the
  condition, the miss is a bug in them and a shared check duplicates work. If no
  module's job requires it, it is ONE MISSING CAPABILITY seen N times, and it
  gets a module. Here it is 0 of 5 — no module's job requires the content stream
  to be readable, page_tree_audit's least of all. Its question is about /Kids and
  /Count; /Contents is not part of a page TREE, it is the page's payload.

  AND THE CHECK CANNOT SHARE page_tree_audit's READER. This is the decisive one,
  and it was measured, not assumed. pypdf DOES NOT SURFACE these defects — it
  hides them, silently:
      a /Contents declaring /FlateDecode over bytes that are not zlib —
          page.get_contents().get_data() returns b'' and prints a warning.
          A destroyed stream is handed to the caller as an EMPTY one.
      a /Contents array with one entry pointing at a missing object —
          get_contents() returns b'\\n'. The SURVIVING stream's content is gone
          too, not just the missing entry's.
  A module built on the same resolved-object view the other five use would be
  reading pypdf's repair of the file rather than the file. So this module reads
  the RAW encoded stream bytes and runs the declared filter itself. That is the
  same lesson legacy learned about olefile — kept as a test oracle only, because
  MEASURED it cannot see an orphaned sector chain at all.

WHAT IS A FINDING, AND WHAT IS DELIBERATELY NOT
-------------------------------------------------
Three flags, all `medium`, all naming what was OBSERVED rather than what is
guessed to have caused it — the vocabulary doc_content_audit settled on:

  CONTENT_STREAM_MISSING_OBJECT      a /Contents entry does not resolve to a
                                     stream. The page declares content that the
                                     file does not contain. Declared-vs-actual,
                                     one level below page_tree_audit's
                                     PAGE_COUNT_MISMATCH.
  CONTENT_STREAM_UNDECODABLE         a declared filter positively fails on its
                                     own bytes. The stream contradicts itself.
  CONTENT_STREAM_NOT_RECOGNISABLE    it decodes, it is not empty, and it is not
                                     content-stream syntax.

`medium` MATCHES ALL FOUR PRIOR DECISIONS in this defect class across the other
two pipelines, and that consistency is the point: the same damage to the same
kind of document must not read as one severity in a .docx, another in a .doc and
a third in a PDF. It also passes this project's own test for what `high` means —
no writer produces it AND no benign cause exists. A destroyed content stream
fails the second half: an interrupted copy or a bad sector produces it as
readily as an edit does.

EMPTINESS IS NOT A FINDING, and this was checked rather than inherited. The OOXML
audit ruled a hollow document.xml legal because an empty document is a legal
document. That precedent TRANSFERS here, and ISO 32000-1 states it outright:
`/Contents` is OPTIONAL on a page, and "if this entry is absent, the page shall
be empty". A zero-length content stream, or one holding only whitespace and
comments, is a legal blank page and this module says nothing about it.

That is where PDF and legacy genuinely differ, and why this module has no
equivalent of doc_content_audit's CONTENT_STREAM_ABSENT_OR_EMPTY. A .doc has a
mandatory structural floor — the FIB alone is over a kilobyte, so a zero-byte
WordDocument stream is not an empty document, it is a destroyed one. PDF has no
such floor. MEASURED for the same reason doc_content_audit measured the real
WordDocument floor before deciding: reportlab's genuinely blank page (showPage()
with nothing drawn) still emits 42 decoded bytes — `1 0 0 1 0 0 cm BT /F1 12 Tf
14.4 TL ET` — so a real writer's empty page is graphics-state setup and IS
recognisable syntax. It is clean here on its content, not on an exemption.

NO TIMESTAMP, NO VERDICT, NO SCORE — the same contract the other five modules
and all three format reports hold to. Readability failures are ERRORS, not
findings: a file whose catalog cannot be reached did not fail a check, this
module did not get to run one, and that goes to `content_error`.
"""

import base64
import binascii
import re
import zlib
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

SIGNAL_STRENGTH_BY_FLAG: Dict[str, str] = {
    "CONTENT_STREAM_MISSING_OBJECT": "medium",
    "CONTENT_STREAM_UNDECODABLE": "medium",
    "CONTENT_STREAM_NOT_RECOGNISABLE": "medium",
}

SIGNAL_STRENGTH = "medium"        # the module ceiling: what it CAN be worth

_FLAG_ORDER = ("CONTENT_STREAM_MISSING_OBJECT",
               "CONTENT_STREAM_UNDECODABLE",
               "CONTENT_STREAM_NOT_RECOGNISABLE")

# Filters this module can positively verify by running them. Anything else — LZW,
# RunLength, a /Crypt filter, an image codec somebody put on a content stream, a
# name this list has never heard of — is recorded as UNVERIFIED and produces NO
# finding. "I cannot check this" and "this is wrong" are different statements,
# and a forensic tool that conflates them manufactures evidence.
_VERIFIABLE_FILTERS = ("/FlateDecode", "/Fl",
                       "/ASCII85Decode", "/A85",
                       "/ASCIIHexDecode", "/AHx")

# Bytes that may appear in a decoded content stream: printable ASCII plus the
# six PDF whitespace characters (ISO 32000-1 Table 1, NUL among them).
_LEGAL = frozenset(b"\x00\t\n\x0c\r ") | frozenset(range(0x21, 0x7f))

# How much illegal byte content is tolerated before the stream is called
# unrecognisable. Deliberately generous: a stream that is genuinely PDF syntax
# has ~none, and the cost of a false positive here is a medium flag on a real
# document. Set from the measured variants, which are 60-80% illegal bytes.
_ILLEGAL_RATIO = 0.10

# Content-stream operators common enough that a stream drawing anything at all
# has one. Not an exhaustive operator table — this is a "does this identify as
# the format" test, the same shape as legacy's BOF/identifier check, not a
# parser.
_OPERATOR = re.compile(
    rb"(?<![A-Za-z0-9])"
    rb"(?:BT|ET|Tf|Td|TD|Tj|TJ|Tm|T\*|TL|Do|BI|ID|EI|cm|re|"
    rb"[qQWnSsfFbBhml]|c|v|y|gs|rg|RG|k|K|g|G|sh|BDC|EMC|BMC)"
    rb"(?![A-Za-z0-9])")

# An inline image's binary payload sits between ID and EI and IS legal binary, so
# the byte-legality test does not apply to a stream that contains one.
_INLINE_IMAGE = re.compile(rb"(?<![A-Za-z0-9])BI\b.*?(?<![A-Za-z0-9])ID",
                           re.DOTALL)


@dataclass(frozen=True)
class ContentStreamFinding:
    """One observation about one page's content, and what produced it."""
    page_number: int          # 1-based, as a reader displays it
    reason: str
    flag: str
    object_number: Optional[int] = None
    declared_filter: Optional[str] = None
    encoded_bytes: Optional[int] = None
    decoded_bytes: Optional[int] = None


@dataclass
class PageContentSummary:
    """What one page declares and what could be made of it. No verdict."""
    page_number: int
    # A page with no /Contents at all. LEGAL and empty, per ISO 32000-1 — kept
    # so a consumer can tell "declared nothing" from "declared and delivered".
    declares_content: bool = False
    stream_count: int = 0
    resolved_count: int = 0
    decoded_bytes: int = 0
    filters: List[str] = field(default_factory=list)
    unverified_filters: List[str] = field(default_factory=list)


@dataclass
class ContentStreamReport:
    """What one PDF's page content says about itself. No verdict, no timestamp."""
    path: str
    pages_examined: int = 0
    pages: List[PageContentSummary] = field(default_factory=list)
    findings: List[ContentStreamFinding] = field(default_factory=list)
    content_stream_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    content_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_content_streams(path: str) -> ContentStreamReport:
    """Read every page's declared content and report what could be made of it.

    Never raises. A file this module cannot open produces `content_error` and no
    flags, which is the contract every other PDF module holds to and the reason
    the all-modules-failed rule can still resolve such a file to UNDETERMINED.
    """
    report = ContentStreamReport(path=path)
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        pages = list(reader.pages)
    except Exception as e:                                   # noqa: BLE001
        report.content_error = "could not open as PDF: %s" % e
        return report

    for index, page in enumerate(pages, start=1):
        try:
            _examine_page(report, page, index)
        except Exception as e:                               # noqa: BLE001
            # Per page, so one unreadable page does not cost the report the
            # other pages' findings — the same isolation the aggregator gives
            # modules, applied one level down.
            report.informational.append(
                "PAGE_%d_NOT_EXAMINED: %s: %s" % (index, type(e).__name__, e))

    report.pages_examined = len(report.pages)
    seen = {f.flag for f in report.findings}
    report.content_stream_flags = [f for f in _FLAG_ORDER if f in seen]
    return report


def _examine_page(report: ContentStreamReport, page: Any, number: int) -> None:
    summary = PageContentSummary(page_number=number)
    report.pages.append(summary)

    contents = page.get("/Contents")
    if contents is None:
        # No /Contents. A legal empty page, said explicitly rather than by
        # silence, and NOT a finding — see the module docstring.
        return

    summary.declares_content = True
    entries = _content_entries(contents)
    summary.stream_count = len(entries)

    for entry in entries:
        obj_num = getattr(entry, "idnum", None)
        try:
            resolved = entry.get_object() if hasattr(entry, "get_object") else entry
        except Exception:                                    # noqa: BLE001
            resolved = None

        # The declared-vs-actual case. `None` is what pypdf resolves a reference
        # to a non-existent object to; a resolved object that is not a stream is
        # the same defect wearing a different hat, and both mean the page named
        # content the file does not contain.
        if resolved is None or not hasattr(resolved, "keys") or not _is_stream(resolved):
            report.findings.append(ContentStreamFinding(
                page_number=number,
                object_number=obj_num,
                flag="CONTENT_STREAM_MISSING_OBJECT",
                reason=("the page's /Contents names an object that does not "
                        "resolve to a stream")))
            continue

        summary.resolved_count += 1
        _examine_stream(report, summary, resolved, number, obj_num)


def _examine_stream(report: ContentStreamReport, summary: PageContentSummary,
                    stream: Any, number: int, obj_num: Optional[int]) -> None:
    filters = _declared_filters(stream)
    summary.filters.extend(filters)

    raw = getattr(stream, "_data", None)
    if raw is None:
        # The raw encoded bytes are what this module exists to read; without
        # them there is nothing to check that pypdf has not already resolved.
        # An ERROR, not a finding — see the docstring's last paragraph.
        report.informational.append(
            "PAGE_%d_RAW_STREAM_UNAVAILABLE" % number)
        return
    raw = bytes(raw)

    decoded, failure, unverified = _decode(raw, filters)
    if unverified:
        summary.unverified_filters.extend(unverified)

    if failure is not None:
        report.findings.append(ContentStreamFinding(
            page_number=number,
            object_number=obj_num,
            flag="CONTENT_STREAM_UNDECODABLE",
            declared_filter="".join(filters) or None,
            encoded_bytes=len(raw),
            reason=("the stream declares %s and its bytes are not that: %s"
                    % ("".join(filters) or "no filter", failure))))
        return

    if decoded is None:
        # A filter chain this module cannot run. Nothing is claimed either way.
        return

    summary.decoded_bytes += len(decoded)
    if not _recognisable(decoded):
        report.findings.append(ContentStreamFinding(
            page_number=number,
            object_number=obj_num,
            flag="CONTENT_STREAM_NOT_RECOGNISABLE",
            declared_filter="".join(filters) or None,
            encoded_bytes=len(raw),
            decoded_bytes=len(decoded),
            reason=("the stream decodes to %d bytes that are not content-stream "
                    "syntax" % len(decoded))))


def _content_entries(contents: Any) -> List[Any]:
    """/Contents as a list of entries, whether it is one reference or an array.

    Resolved WITHOUT `get_contents()`, which concatenates and — measured — drops
    the surviving streams' content entirely when one array entry is missing.
    """
    if isinstance(contents, (list, tuple)):
        return list(contents)
    # An indirect reference to an array, rather than to the stream itself.
    if hasattr(contents, "get_object"):
        try:
            inner = contents.get_object()
        except Exception:                                    # noqa: BLE001
            return [contents]
        if isinstance(inner, (list, tuple)):
            return list(inner)
    return [contents]


def _is_stream(obj: Any) -> bool:
    return hasattr(obj, "_data") or hasattr(obj, "get_data")


def _declared_filters(stream: Any) -> List[str]:
    try:
        declared = stream.get("/Filter")
    except Exception:                                        # noqa: BLE001
        return []
    if declared is None:
        return []
    if hasattr(declared, "get_object"):
        try:
            declared = declared.get_object()
        except Exception:                                    # noqa: BLE001
            return []
    if isinstance(declared, (list, tuple)):
        return [str(f) for f in declared]
    return [str(declared)]


def _decode(raw: bytes, filters: List[str]):
    """Run the declared filter chain. -> (decoded, failure_reason, unverified).

    `decoded is None` with no failure means the chain contained a filter this
    module cannot run, and nothing is claimed about the stream.
    """
    data = raw
    unverified: List[str] = []
    for name in filters:
        if name not in _VERIFIABLE_FILTERS:
            unverified.append(name)
            return None, None, unverified
        try:
            if name in ("/FlateDecode", "/Fl"):
                data = zlib.decompress(data)
            elif name in ("/ASCII85Decode", "/A85"):
                data = base64.a85decode(_a85_body(data), adobe=True)
            else:
                data = binascii.unhexlify(_hex_body(data))
        except Exception as e:                               # noqa: BLE001
            return None, "%s: %s" % (type(e).__name__, e), unverified
    return data, None, unverified


def _a85_body(data: bytes) -> bytes:
    """Trim to the <~ ... ~> payload if the delimiters are present.

    a85decode(adobe=True) wants them; real writers vary on whether the leading
    `<~` is emitted, and reportlab omits it.
    """
    body = data.strip()
    if not body.startswith(b"<~"):
        body = b"<~" + body
    if not body.endswith(b"~>"):
        body = body + b"~>"
    return body


def _hex_body(data: bytes) -> bytes:
    body = bytes(c for c in data.strip().rstrip(b">") if not chr(c).isspace())
    return body + b"0" if len(body) % 2 else body


def _recognisable(decoded: bytes) -> bool:
    """Does this decode to something that identifies as a content stream?

    Empty is RECOGNISABLE — a legal empty page, per the docstring. So is a
    stream of nothing but whitespace and comments: that is valid syntax that
    draws nothing, which is the same legal empty page said a longer way.
    """
    if not decoded:
        return True
    if _INLINE_IMAGE.search(decoded):
        # Binary payload between ID and EI is legal; the byte test cannot apply.
        return True
    illegal = sum(1 for b in decoded if b not in _LEGAL)
    if illegal / float(len(decoded)) > _ILLEGAL_RATIO:
        return False
    return True
