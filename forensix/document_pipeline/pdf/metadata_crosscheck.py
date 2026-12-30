"""
metadata_crosscheck.py — Phase 20, module 2. Two metadata stores, one document.
===============================================================================
A PDF can describe itself twice. The classic `/Info` dictionary in the trailer
holds Producer/Creator/CreationDate/ModDate; an XMP packet (`/Type /Metadata`,
RDF/XML, usually uncompressed) holds the same facts in Adobe's namespaces.
Nothing in ISO 32000 keeps them synchronised, and no reader complains when they
disagree. That gap is the signal: a tool that edits one store and not the other
leaves the document making two different claims about its own history.

WHY THIS MODULE USES pypdf AND MODULE 1 DOES NOT
------------------------------------------------
Module 1 reads a file's revision HISTORY, which only survives in raw bytes.
This module wants the document's RESOLVED FINAL STATE — what the PDF says about
itself right now — which is exactly what a high-level reader is for, and on
PDF 1.5+ files those dictionaries live inside compressed `/ObjStm` object
streams that would otherwise have to be decompressed by hand. Same phase,
opposite requirement, so the library split is deliberate.

Useful side effect for the open fixture gap: pypdf resolves hybrid-reference
files (`/XRefStm` in a classic trailer, Acrobat's compatibility layout) natively.
Module 1's raw walk reads only the classic table on those files and so
under-reports object attribution; module 2 is not exposed to that. When a real
Acrobat fixture arrives, module 1 is the one to re-verify, not this.

THE TIMEZONE TRAP, MEASURED
---------------------------
pypdf 6.16.1 returns `/Info` dates timezone-AWARE and XMP dates NAIVE, already
converted to UTC. An XMP date written `2026-08-01T10:00:00+05:30` comes back as
a bare `datetime(2026, 8, 1, 4, 30)`. Comparing the two as they arrive reports a
four-and-a-half-hour discrepancy on a document whose two stores are IDENTICAL —
a false positive on essentially every correctly-authored PDF written outside
UTC. Everything here is normalised to UTC-aware before any comparison, and
tests/test_metadata_crosscheck.py::TestTimezoneNormalisation pins pypdf's
behaviour so an upgrade that changes it fails loudly rather than silently
double-shifting every timestamp.

FINDINGS VS INFORMATIONAL — TWO LISTS ON PURPOSE
------------------------------------------------
`metadata_flags` holds findings. `informational` holds observations that are
true, worth recording, and NOT evidence of anything: chiefly the absence of XMP,
which is the normal shape of a large fraction of the PDFs in existence. Putting
XMP_ABSENT in the findings list would make the findings list fire on half of all
input, and a signal that fires on half of all input teaches its reader to skip
it. Module 4 is entirely informational for the same reason.

OUTPUT SHAPE
------------
Mirrors image_pipeline/metadata_extractor.py where the mapping is honest: a flat
dict with every key always present, missing values None/False, an UPPER_SNAKE
`metadata_flags` list, a `metadata_error`, and `file_format` / `file_size_bytes`
/ `software_tag` carrying the same meanings. `software_tag` is the Producer,
which is genuinely the same fact the EXIF Software tag records — the tool that
wrote the file — so the metadata specialist prompt's existing key works unchanged.

What is deliberately NOT mirrored: `has_exif`, `camera_make`, `camera_model`,
`date_time_original`, `date_time_digitized`. A PDF has no camera, and emitting
`camera_make: None` invites a reader to conclude camera data was STRIPPED, which
is a real finding about an image and a category error about a document.
`date_time_digitized` has no PDF equivalent at all — mapping it onto ModDate
would make "digitised" mean "edited", and the EXIF TIMESTAMP_MISMATCH rule built
on that pair would then mean something different here while looking identical.

The AI/editing keyword vocabularies in image_pipeline are NOT imported. PDF
producers are a different population (Distiller, pdfTeX, Ghostscript, Skia,
iText, LibreOffice) and importing across sibling pipelines would couple two
packages that the reorg deliberately separated. See PRODUCER_FAMILIES below.
"""

import datetime
import os
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

_UTC = datetime.timezone.utc

# Producer/Creator strings grouped by the ORGANISATION that ships the tool.
# Two strings differing inside one family is a version bump; two strings landing
# in different families is a claim that unrelated products both wrote the file.
# Keys are matched as lowercase substrings, longest-first, so "adobe acrobat"
# resolves before a bare "adobe" would matter.
PRODUCER_FAMILIES: Dict[str, Tuple[str, ...]] = {
    "adobe": ("adobe", "acrobat", "distiller", "indesign", "illustrator",
              "photoshop", "livecycle", "framemaker", "pagemaker"),
    "microsoft": ("microsoft", "word", "powerpoint", "excel", "publisher",
                  "visio", "windows print to pdf"),
    "libreoffice": ("libreoffice", "openoffice", "staroffice"),
    "tex": ("pdftex", "xetex", "luatex", "dvips", "latex", "miktex",
            "texlive"),
    "ghostscript": ("ghostscript", "gpl ghostscript", "artifex"),
    "chromium": ("skia", "chrome", "chromium", "edge"),
    "apple": ("quartz", "mac os x", "coregraphics", "pages", "preview.app"),
    "itext": ("itext", "itextsharp"),
    "foxit": ("foxit", "phantompdf"),
    "nitro": ("nitro",),
    "pdfsharp": ("pdfsharp", "migradoc"),
    "wkhtmltopdf": ("wkhtmltopdf", "qt "),
    "reportlab": ("reportlab", "forensix"),
    "google": ("google docs", "google slides", "google sheets"),
    "tcpdf": ("tcpdf", "fpdf", "mpdf", "dompdf"),
}

# Timestamps written by different tools for the same save can differ by a second
# or two through rounding. Below this they are treated as the same instant.
DATE_TOLERANCE_SECONDS = 2


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FieldComparison:
    """One field, as each store gives it, and whether they agree.

    `agree=None` means NOT COMPARED — one side was absent. Silence and agreement
    must never render the same way downstream, so the comparison is still listed
    rather than dropped.
    """
    field: str
    info_value: Optional[str]
    xmp_value: Optional[str]
    agree: Optional[bool]
    note: Optional[str] = None


@dataclass
class MetadataCrosscheckReport:
    """Findings from comparing a PDF's two metadata stores. No verdict."""
    path: str
    file_format: str = "PDF"
    file_size_bytes: Optional[int] = None
    file_size_kb: Optional[float] = None
    has_info_dict: bool = False
    has_xmp: bool = False
    software_tag: Optional[str] = None          # mirrors the EXIF extractor
    info: Dict[str, Optional[str]] = field(default_factory=dict)
    xmp: Dict[str, Optional[str]] = field(default_factory=dict)
    info_producer_family: Optional[str] = None
    xmp_producer_family: Optional[str] = None
    comparisons: List[FieldComparison] = field(default_factory=list)
    mod_date_gap_seconds: Optional[int] = None
    creation_date_gap_seconds: Optional[int] = None
    # "info.mod_date" / "xmp.creation_date" — which store, which field. The
    # flag says a date is corrupt; this says which one, so the finding can be
    # checked without re-running the tool.
    malformed_date_fields: List[str] = field(default_factory=list)
    metadata_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    metadata_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def _catalog_unreachable(reader: Any) -> Optional[str]:
    """None if the document catalog resolves; otherwise why it does not.

    Three distinct ways a rebuilt-onto-nothing file fails here, all observed
    against real fixtures and all of them arriving from a reader that opened
    without complaint:

        KeyError '/Root'    the trailer has no catalog reference at all
        AttributeError      /Root names an object that does not exist, which
                            pypdf resolves to None rather than raising
        None                the reference resolves to nothing

    Returning a STRING rather than a bool because "did not get to answer" is
    only useful with the reason attached — the same shape
    incremental_update_chain.unevaluable_reason uses, and it lands in the same
    place: metadata_error, which pdf_forensic_report._run already reads. No
    wiring changes.

    The message deliberately does NOT say "could not open as PDF". These files
    DO open, and that message is still emitted above for the files that do not.
    Reporting a catalog failure as an open failure would send an operator
    looking for a corrupt download instead of a document with no catalog.
    """
    try:
        root = reader.trailer["/Root"].get_object()
    except Exception as e:                                   # noqa: BLE001
        return ("the file opened but its document catalog could not be "
                "reached (%s: %s), so there is no document for this metadata "
                "to describe" % (type(e).__name__, e))
    if root is None:
        return ("the file opened but its document catalog resolved to nothing, "
                "so there is no document for this metadata to describe")
    return None


def crosscheck_metadata(path: str) -> MetadataCrosscheckReport:
    """Read both metadata stores from a PDF's resolved final state.

    Never raises. A file that will not open is a finding about the file, and a
    forensic tool that dies on hostile input reports nothing about the input.
    """
    report = MetadataCrosscheckReport(path=path)

    try:
        report.file_size_bytes = os.path.getsize(path)
        report.file_size_kb = round(report.file_size_bytes / 1024.0, 1)
    except OSError:
        pass

    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
    except Exception as e:                                   # noqa: BLE001
        report.metadata_error = "could not open as PDF: %s" % e
        return report

    # OPENING IS NOT READING. pypdf's xref-rebuild recovery will OPEN a
    # structurally broken PDF without raising, and /Info and XMP both live in
    # the trailer — reachable with no catalog, no page tree and no objects at
    # all. Nothing above this line forces the document itself to be touched, so
    # without this check the module read metadata off files that contain no
    # document and reported metadata_error=None with metadata_flags=[]. MEASURED
    # on a 39-byte file whose only content is a startxref pointing past its own
    # end.
    #
    # WHY THIS MODULE NEEDED THE CHECK AND THE OTHER THREE DID NOT. An audit of
    # every PDF module found exactly one affected, and the difference is where
    # the document is touched relative to the guard:
    #     font_subset_anomaly    pages = list(reader.pages)          in the try
    #     embedded_action_scan   reader.trailer["/Root"].get_object() in the try
    # Both pull the body inside their guard, so a rebuild onto nothing has
    # something to fail against. This module guarded only the constructor.
    #
    # THE CATALOG, NOT THE PAGES. /Root resolving is the minimum that proves a
    # document exists, and it is exactly what embedded_action_scan already
    # requires. Requiring pages would reject a legitimate zero-page PDF, and
    # nothing this module reports depends on there being any.
    #
    # IT IS NOT "WAS THIS FILE REBUILT". pypdf recovering an intact PDF whose
    # xref keyword has been damaged rebuilds onto REAL objects and the catalog
    # resolves; those files read their metadata as before. The distinction is
    # rebuilding onto content versus rebuilding onto nothing.
    unreachable = _catalog_unreachable(reader)
    if unreachable:
        report.metadata_error = unreachable
        return report

    info_raw, info_text, info_err = _read_info(reader)
    xmp_raw, xmp_text, xmp_err = _read_xmp(reader)
    for err in (info_err, xmp_err):
        if err:
            report.informational.append(err)

    report.has_info_dict = any(v is not None for v in info_raw.values())
    report.has_xmp = (any(v is not None for v in xmp_raw.values())
                      or any(v is not None for v in xmp_text.values()))

    # A date that failed to parse falls back to the literal string the file
    # holds. Reporting None there would throw away the evidence — the reader
    # needs to see what the document actually contains.
    report.info = _presentable(info_raw, info_text)
    report.xmp = _presentable(xmp_raw, xmp_text)

    report.software_tag = report.info.get("producer") or report.xmp.get("producer")
    report.info_producer_family = _producer_family(report.info.get("producer"))
    report.xmp_producer_family = _producer_family(report.xmp.get("producer"))

    if not report.has_xmp:
        report.informational.append("XMP_ABSENT")
    if not report.has_info_dict:
        report.informational.append("INFO_ABSENT")
    if not report.has_xmp and not report.has_info_dict:
        report.informational.append("NO_METADATA_AT_ALL")

    _compare_strings(report, info_raw, xmp_raw)
    _compare_dates(report, info_raw, xmp_raw, info_text, xmp_text)
    _check_internal_ordering(report, info_raw)
    return report


def _presentable(parsed: Dict[str, Any],
                 literals: Dict[str, Optional[str]]) -> Dict[str, Optional[str]]:
    """Parsed values, with the file's literal text standing in where parsing
    failed. Only date fields have literals recorded, so everything else is
    unaffected."""
    out = {k: _as_text(v) for k, v in parsed.items()}
    for key, literal in literals.items():
        if out.get(key) is None and literal is not None:
            out[key] = literal
    return out


def _date_is_malformed(parsed: Any, literal: Optional[str]) -> bool:
    """Present in the file but not readable as a date.

    The distinction the module previously could not make. pypdf RAISES on an
    unparseable date rather than returning None, and a caught exception looks
    exactly like an absent field — so a corrupt timestamp was being reported as
    a missing one, which is the benign reading of the least benign case.
    """
    return parsed is None and literal is not None


# ─────────────────────────────────────────────────────────────────────────────
# Reading the two stores
# ─────────────────────────────────────────────────────────────────────────────

def _read_info(reader: Any):
    """The classic /Info dictionary, plus the literal text of its date fields.

    Each date is read through its own try: pypdf parses `/CreationDate` eagerly
    and a malformed one raises. Reading them together would let a single bad
    date discard every other field in the dictionary — the file would report as
    having no metadata rather than as having one broken timestamp.

    The `*_raw` attributes are read SEPARATELY and unconditionally, because they
    are the only way to tell a field that is absent from a field that is present
    and corrupt. pypdf keeps them intact when parsing fails.

    Returns (parsed, literal_date_text, error).
    """
    out: Dict[str, Any] = {"producer": None, "creator": None, "title": None,
                           "author": None, "creation_date": None,
                           "mod_date": None}
    literals: Dict[str, Optional[str]] = {"creation_date": None,
                                          "mod_date": None}
    try:
        meta = reader.metadata
    except Exception as e:                                   # noqa: BLE001
        return out, literals, "INFO_UNREADABLE: %s" % e
    if meta is None:
        return out, literals, None

    for key, attr in (("producer", "producer"), ("creator", "creator"),
                      ("title", "title"), ("author", "author"),
                      ("creation_date", "creation_date"),
                      ("mod_date", "modification_date")):
        try:
            out[key] = getattr(meta, attr)
        except Exception:                                    # noqa: BLE001
            out[key] = None

    for key, attr in (("creation_date", "creation_date_raw"),
                      ("mod_date", "modification_date_raw")):
        try:
            literals[key] = _as_text(getattr(meta, attr))
        except Exception:                                    # noqa: BLE001
            literals[key] = None
    return out, literals, None


def _read_xmp(reader: Any):
    """The XMP packet, if the catalog carries one, plus its literal date text.

    Returns (parsed, literal_date_text, error).
    """
    out: Dict[str, Any] = {"producer": None, "creator": None, "title": None,
                           "creation_date": None, "mod_date": None,
                           "metadata_date": None}
    literals: Dict[str, Optional[str]] = {"creation_date": None,
                                          "mod_date": None}
    try:
        xmp = reader.xmp_metadata
    except Exception as e:                                   # noqa: BLE001
        return out, literals, "XMP_UNREADABLE: %s" % e
    if xmp is None:
        return out, literals, None

    literals.update(_xmp_date_literals(xmp))

    # xmp:CreatorTool is the tool that made the ORIGINAL, which is the same
    # role /Info /Creator plays; dc:creator is the human author and is a
    # different fact, so it is not folded in here.
    for key, attr in (("producer", "pdf_producer"),
                      ("creator", "xmp_creator_tool"),
                      ("creation_date", "xmp_create_date"),
                      ("mod_date", "xmp_modify_date"),
                      ("metadata_date", "xmp_metadata_date")):
        try:
            out[key] = getattr(xmp, attr)
        except Exception:                                    # noqa: BLE001
            out[key] = None
    try:
        title = xmp.dc_title
        if isinstance(title, dict):
            out["title"] = title.get("x-default") or next(iter(title.values()),
                                                          None)
        else:
            out["title"] = title
    except Exception:                                        # noqa: BLE001
        out["title"] = None
    return out, literals, None


# xmp:CreateDate / xmp:ModifyDate as the packet literally spells them. pypdf
# exposes no raw accessor for XMP the way it does for /Info, so the packet is
# read back and the two elements are lifted out directly. Deliberately a narrow
# regex over two known element names rather than an XML parse: this is only ever
# reached to answer "was there text here that failed to parse", and a packet
# malformed enough to break an XML parser is itself the answer.
_XMP_DATE_ELEMENTS = {
    "creation_date": re.compile(rb"<xmp:CreateDate>(.*?)</xmp:CreateDate>",
                                re.DOTALL),
    "mod_date": re.compile(rb"<xmp:ModifyDate>(.*?)</xmp:ModifyDate>",
                           re.DOTALL),
}


def _xmp_date_literals(xmp: Any) -> Dict[str, Optional[str]]:
    literals: Dict[str, Optional[str]] = {"creation_date": None,
                                          "mod_date": None}
    try:
        packet = xmp.stream.get_data()
    except Exception:                                        # noqa: BLE001
        return literals
    for key, pattern in _XMP_DATE_ELEMENTS.items():
        m = pattern.search(packet)
        if m:
            text = m.group(1).decode("utf-8", "replace").strip()
            literals[key] = text or None
    return literals


# ─────────────────────────────────────────────────────────────────────────────
# Normalisation
# ─────────────────────────────────────────────────────────────────────────────

def _to_utc(value: Any, assume_utc: bool) -> Optional[datetime.datetime]:
    """One instant, comparable.

    `assume_utc` is True for XMP because pypdf has ALREADY converted those to
    UTC and dropped the offset — attaching UTC restores the information rather
    than guessing it. For /Info a naive datetime really is unknown-offset, and
    is left naive so the caller can record that it compared wall-clock times.
    """
    if not isinstance(value, datetime.datetime):
        return None
    if value.tzinfo is not None:
        return value.astimezone(_UTC)
    return value.replace(tzinfo=_UTC) if assume_utc else value


def _gap_seconds(a: Optional[datetime.datetime],
                 b: Optional[datetime.datetime]) -> Optional[int]:
    """b - a in whole seconds, or None if either side is missing or the two are
    not comparable (one aware, one naive)."""
    if a is None or b is None:
        return None
    if (a.tzinfo is None) != (b.tzinfo is None):
        return None
    return int(round((b - a).total_seconds()))


def _as_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip() or None
    text = str(value).strip()
    return text or None


def _producer_family(producer: Optional[str]) -> Optional[str]:
    """Which organisation's tool this string names, or None if unrecognised.

    None is NOT a family. Two unknown producers must not "match" each other into
    a mismatch or into agreement — an unrecognised string supports no claim
    about who wrote the file, and the module says so by declining to name one.
    """
    if not producer:
        return None
    low = producer.lower()
    best: Optional[Tuple[int, str]] = None
    for family, keywords in PRODUCER_FAMILIES.items():
        for kw in keywords:
            if kw in low and (best is None or len(kw) > best[0]):
                best = (len(kw), family)
    return best[1] if best else None


# ─────────────────────────────────────────────────────────────────────────────
# Comparisons
# ─────────────────────────────────────────────────────────────────────────────

def _compare_strings(report: MetadataCrosscheckReport,
                     info_raw: Dict[str, Any],
                     xmp_raw: Dict[str, Any]) -> None:
    for fieldname, flag in (("producer", "PRODUCER_MISMATCH_INFO_XMP"),
                            ("creator", "CREATOR_MISMATCH_INFO_XMP"),
                            ("title", "TITLE_MISMATCH_INFO_XMP")):
        a = _as_text(info_raw.get(fieldname))
        b = _as_text(xmp_raw.get(fieldname))
        if a is None or b is None:
            report.comparisons.append(FieldComparison(
                fieldname, a, b, None, "one store did not supply this field"))
            continue
        agree = _normalise_tool_string(a) == _normalise_tool_string(b)
        report.comparisons.append(FieldComparison(fieldname, a, b, agree))
        if not agree:
            report.metadata_flags.append(flag)

    fam_a, fam_b = report.info_producer_family, report.xmp_producer_family
    if fam_a and fam_b and fam_a != fam_b:
        report.metadata_flags.append("PRODUCER_FAMILY_MISMATCH")


def _normalise_tool_string(value: str) -> str:
    """Case and punctuation noise only. Version numbers are left ALONE.

    "Word 2019" vs "Word 2016" genuinely is a discrepancy worth reporting — the
    file claims to have been written by two different builds. It is the weaker
    finding, which is why the family check exists alongside it, but stripping
    digits here would erase it entirely.
    """
    return " ".join(value.lower().replace(":", " ").replace("-", " ").split())


def _compare_dates(report: MetadataCrosscheckReport,
                   info_raw: Dict[str, Any],
                   xmp_raw: Dict[str, Any],
                   info_text: Dict[str, Optional[str]],
                   xmp_text: Dict[str, Optional[str]]) -> None:
    naive_info = False

    for fieldname, flag, gap_attr in (
            ("creation_date", "CREATION_DATE_MISMATCH_INFO_XMP",
             "creation_date_gap_seconds"),
            ("mod_date", "MOD_DATE_MISMATCH_INFO_XMP",
             "mod_date_gap_seconds")):
        raw_a, raw_b = info_raw.get(fieldname), xmp_raw.get(fieldname)
        a = _to_utc(raw_a, assume_utc=False)
        b = _to_utc(raw_b, assume_utc=True)

        # Present but unreadable, per store. Recorded before the comparison
        # because a corrupt date is not evidence that the stores DISAGREE — it
        # is evidence that one of them cannot be read, and emitting a mismatch
        # here would invent a comparison that never happened.
        bad = []
        if _date_is_malformed(raw_a, info_text.get(fieldname)):
            bad.append("info.%s" % fieldname)
        if _date_is_malformed(raw_b, xmp_text.get(fieldname)):
            bad.append("xmp.%s" % fieldname)
        report.malformed_date_fields.extend(bad)

        if a is None or b is None:
            shown_a = _as_text(raw_a) or info_text.get(fieldname)
            shown_b = _as_text(raw_b) or xmp_text.get(fieldname)
            note = ("unparseable date in %s" % ", ".join(bad)) if bad \
                else "one store did not supply this date"
            report.comparisons.append(FieldComparison(
                fieldname, shown_a, shown_b, None, note))
            continue

        if a.tzinfo is None:
            # /Info gave a bare wall-clock time. Compare it as one and say so
            # rather than inventing an offset for it.
            naive_info = True
            a = a.replace(tzinfo=_UTC)

        gap = _gap_seconds(a, b)
        agree = gap is not None and abs(gap) <= DATE_TOLERANCE_SECONDS
        setattr(report, gap_attr, gap)
        report.comparisons.append(FieldComparison(
            fieldname, _as_text(raw_a), _as_text(raw_b), agree))
        if not agree:
            report.metadata_flags.append(flag)

    if naive_info:
        report.informational.append("INFO_DATE_TIMEZONE_ABSENT_ASSUMED_UTC")

    # One condition, one flag; which fields are corrupt lives in the list. A
    # file whose dates were edited outside authoring software is exactly the
    # file most likely to carry one of these, so this is a finding rather than
    # an informational note.
    if report.malformed_date_fields:
        report.metadata_flags.append("MALFORMED_DATE_FIELD")

    # The specific, named pattern: /Info says the document has not been touched
    # since it was made, XMP says it was modified later. Reported separately
    # from the generic mismatch because the DIRECTION carries the meaning —
    # the store that would be checked first is the one that was kept quiet.
    gap = report.mod_date_gap_seconds
    if gap is not None and gap > DATE_TOLERANCE_SECONDS:
        report.metadata_flags.append("XMP_MODIFIED_AFTER_INFO_MODDATE")
    elif gap is not None and gap < -DATE_TOLERANCE_SECONDS:
        report.metadata_flags.append("INFO_MODDATE_AFTER_XMP_MODIFIED")


def _check_internal_ordering(report: MetadataCrosscheckReport,
                             info_raw: Dict[str, Any]) -> None:
    """A single store contradicting itself needs no second store to be wrong.

    A document cannot be modified before it was created. Nothing in a normal
    save produces this; a hand-edited date does.
    """
    created = _to_utc(info_raw.get("creation_date"), assume_utc=False)
    modified = _to_utc(info_raw.get("mod_date"), assume_utc=False)
    gap = _gap_seconds(created, modified)
    if gap is not None and gap < -DATE_TOLERANCE_SECONDS:
        report.metadata_flags.append("MOD_DATE_BEFORE_CREATION_DATE")
    elif gap is not None and abs(gap) <= DATE_TOLERANCE_SECONDS:
        # Legitimately common — a document saved once and never reopened. Only
        # interesting when another store contradicts it, which is a separate
        # flag, so this stays informational.
        report.informational.append("INFO_CLAIMS_NEVER_MODIFIED")
