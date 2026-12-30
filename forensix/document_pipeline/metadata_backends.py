"""
metadata_backends.py — one metadata vocabulary over three document formats.
============================================================================
Normalises what a PDF, an OOXML package or a legacy binary container says about
itself into ONE shape, so `metadata_analyst` can read all three through the same
prompt. Three backends, one output:

  pdf            the /Info dictionary and the XMP packet. WIRED IN, not
                 reimplemented: this reads Phase 20's
                 document_pipeline/pdf/metadata_crosscheck.py output.
  ooxml          docProps/core.xml and docProps/app.xml, via Phase 21's
                 document_pipeline/ooxml/metadata_crosscheck.py.
  legacy_binary  the \\x05SummaryInformation and
                 \\x05DocumentSummaryInformation property sets, via Phase 22's
                 document_pipeline/legacy/ole_property_set.py — which gets its
                 bytes from cfbf_parser. A REAL implementation, not a stub.

NO PER-FORMAT PROMPT FORKING. That decision is upstream of this module and this
module is what makes it affordable: one prompt reading one vocabulary, with the
format named as a fact rather than as a branch. Three prompts would be three
surfaces to keep in step, and the metadata specialist is the only one in the
panel with a validated accuracy figure (.883 [.816, .928], n=128) — it is the
last thing that should be forked.

EVERY COMPARISON IS RESOLVED HERE, IN PYTHON. THIS IS THE WHOLE DESIGN.
-----------------------------------------------------------------------
Phase 16 measured why two of the three specialists were constant classifiers:
llava:7b and gemma:7b cannot map a float onto a described polarity. Asked
"a classifier outputs 1.000 where 0=authentic and 1=forged", both answer
AUTHENTIC for 1.000, 0.870 and 0.000 alike. metadata_analyst is the only
specialist that ever worked, and the recorded reason is that it has ALWAYS been
handed categorical statements with a stated weight —
"YES — ... [PRESENCE evidence — STRONG]" — rather than numbers to compare.

So this module hands over WORDS. It never emits a raw timestamp pair and asks
the model whether one precedes the other; it resolves that in Python and emits
MODIFIED_BEFORE_CREATED. `observations` is a list of resolved, weighted
statements in exactly the vocabulary the existing prompt already speaks.
Handing the model two ISO strings would reproduce, on the one specialist that
works, the precise failure that broke the other two.

ABSENCE IS NOT A FINDING, and the backends disagree about what absence means:
  MEASURED  xlwt writes NO property-set stream at all, so a legacy .xls with no
            author is the ordinary output of a legitimate writer.
  MEASURED  a PDF need not carry XMP; most do not.
  MEASURED  python-docx always writes core.xml, so a missing one there is
            unusual in a way the other two are not.
`store_presence` records which stores exist so the prompt can say what was
looked at, and no observation is emitted merely because a field is empty.
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

FORMAT_FAMILIES = ("pdf", "ooxml", "legacy_binary")

# What each resolved observation is worth, in the vocabulary the metadata prompt
# already uses. PRESENCE evidence means something wrote a value that should not
# be there; ABSENCE evidence means a field is missing, which is weak almost
# everywhere. Strings, never numbers — a later layer must weigh these itself.
OBSERVATION_WEIGHT: Dict[str, str] = {
    # Arithmetically impossible. A document cannot be modified before it exists.
    "MODIFIED_BEFORE_CREATED": "PRESENCE evidence — STRONG",
    "EDITING_TIME_EXCEEDS_DOCUMENT_LIFETIME": "PRESENCE evidence — STRONG",
    # Two stores that are written by one save and disagree.
    "PRODUCER_FAMILY_MISMATCH": "PRESENCE evidence — STRONG",
    "CREATOR_TOOL_MISMATCH": "PRESENCE evidence — MODERATE",
    "CREATION_DATE_MISMATCH": "PRESENCE evidence — MODERATE",
    "MOD_DATE_MISMATCH": "PRESENCE evidence — MODERATE",
    # Timestamps outside the document's own store.
    "ZIP_ENTRY_TIMESTAMPS_INCONSISTENT": "PRESENCE evidence — MODERATE",
    "ZIP_ENTRY_PREDATES_DOCUMENT_CREATION": "PRESENCE evidence — MODERATE",
    # A corrupt field is a fact about the file, not about its history.
    "MALFORMED_DATE_FIELD": "PRESENCE evidence — WEAK",
    # Absence. Recorded so the prompt can say what was looked at, and weighted
    # so the model is told plainly that it proves very little.
    "NO_SECOND_METADATA_STORE": "ABSENCE evidence — WEAK",
    "NO_METADATA_AT_ALL": "ABSENCE evidence — WEAK",
    "NO_AUTHOR_RECORDED": "ABSENCE evidence — VERY WEAK",
}


@dataclass
class DocumentMetadata:
    """One document's metadata, in one vocabulary, whatever wrote it."""
    format_family: Optional[str] = None
    backend: Optional[str] = None
    file_format: Optional[str] = None
    path: Optional[str] = None

    # Which metadata stores this format has, and which are actually present.
    # A prompt has to be able to say what was LOOKED AT, not only what was found.
    store_presence: Dict[str, bool] = field(default_factory=dict)

    author: Optional[str] = None
    last_modified_by: Optional[str] = None
    created: Optional[str] = None
    modified: Optional[str] = None
    application: Optional[str] = None
    producer: Optional[str] = None
    title: Optional[str] = None
    company: Optional[str] = None
    revision: Optional[str] = None

    # Resolved, weighted statements. The prompt renders these verbatim.
    observations: List[str] = field(default_factory=list)
    # The raw flag names the source module raised, kept so a report can be
    # cross-checked against the module that produced it.
    source_flags: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    extraction_error: Optional[str] = None

    @property
    def has_any_metadata(self) -> bool:
        return any(self.store_presence.values())

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["has_any_metadata"] = self.has_any_metadata
        return d


def _observe(meta: DocumentMetadata, name: str, detail: str = "") -> None:
    """Record one resolved observation with its declared weight.

    A name with no declared weight is a programming error rather than a finding,
    and is recorded as a note instead of being emitted unweighted — an
    unweighted statement in this prompt is exactly the shape that broke the
    other two specialists.
    """
    weight = OBSERVATION_WEIGHT.get(name)
    if weight is None:
        meta.notes.append("undeclared observation %s was not emitted" % name)
        return
    line = "%s: %s [%s]" % (name, detail or "observed", weight)
    if line not in meta.observations:
        meta.observations.append(line)


# ─────────────────────────────────────────────────────────────────────────────
# PDF — wires in Phase 20's crosscheck, does not reimplement extraction
# ─────────────────────────────────────────────────────────────────────────────

def from_pdf_report(report: Any) -> DocumentMetadata:
    """Normalise a Phase 20 MetadataCrosscheckReport.

    Reads the existing module's OUTPUT. Re-extracting /Info and XMP here would
    create a second reader that can disagree with the one the PDF forensic
    report already uses, and then a single document would have two metadata
    answers depending on which surface asked.
    """
    meta = DocumentMetadata(format_family="pdf", backend="info_dict+xmp",
                            file_format="PDF", path=getattr(report, "path", None))
    if report is None:
        meta.extraction_error = "no PDF metadata report was supplied"
        return meta

    meta.store_presence = {
        "info_dict": bool(getattr(report, "has_info_dict", False)),
        "xmp": bool(getattr(report, "has_xmp", False)),
    }
    info = getattr(report, "info", {}) or {}
    xmp = getattr(report, "xmp", {}) or {}

    meta.author = info.get("author") or xmp.get("author")
    meta.created = info.get("creation_date") or xmp.get("creation_date")
    meta.modified = info.get("mod_date") or xmp.get("mod_date")
    meta.application = info.get("creator") or xmp.get("creator_tool")
    meta.producer = info.get("producer") or xmp.get("producer")
    meta.title = info.get("title") or xmp.get("title")
    meta.source_flags = list(getattr(report, "metadata_flags", []) or [])

    _from_flags(meta, meta.source_flags)
    _note_store_absence(meta, "xmp", "the PDF carries no XMP packet; most do not")
    if getattr(report, "metadata_error", None):
        meta.extraction_error = report.metadata_error
    return meta


# ─────────────────────────────────────────────────────────────────────────────
# OOXML — core.xml and app.xml
# ─────────────────────────────────────────────────────────────────────────────

def from_ooxml_report(report: Any) -> DocumentMetadata:
    """Normalise a Phase 21 OoxmlMetadataReport."""
    meta = DocumentMetadata(format_family="ooxml", backend="core.xml+app.xml",
                            path=getattr(report, "path", None))
    if report is None:
        meta.extraction_error = "no OOXML metadata report was supplied"
        return meta

    meta.file_format = (getattr(report, "format", None) or "OOXML").upper()
    meta.store_presence = {
        "core_xml": bool(getattr(report, "has_core_properties", False)),
        "app_xml": bool(getattr(report, "has_app_properties", False)),
    }
    meta.author = getattr(report, "creator", None)
    meta.last_modified_by = getattr(report, "last_modified_by", None)
    meta.created = getattr(report, "created", None)
    meta.modified = getattr(report, "modified", None)
    meta.application = getattr(report, "application", None)
    meta.title = getattr(report, "title", None)
    meta.company = getattr(report, "company", None)
    meta.revision = getattr(report, "revision", None)
    meta.source_flags = list(getattr(report, "metadata_flags", []) or [])

    _from_flags(meta, meta.source_flags)
    _note_store_absence(meta, "app_xml",
                        "the package carries no docProps/app.xml")
    if getattr(report, "metadata_error", None):
        meta.extraction_error = report.metadata_error
    return meta


# ─────────────────────────────────────────────────────────────────────────────
# Legacy binary — the OLE property sets. Real, not a stub.
# ─────────────────────────────────────────────────────────────────────────────

def from_legacy_report(report: Any) -> DocumentMetadata:
    """Normalise a Phase 22 LegacyForensicReport's property sets.

    Sourced from cfbf_parser by way of ole_property_set: cfbf_parser resolves
    which sectors the \\x05SummaryInformation stream occupies, and the property
    set decoder turns those bytes into fields. Verified against real output from
    Word, Excel and PowerPoint 2016.
    """
    meta = DocumentMetadata(format_family="legacy_binary",
                            backend="SummaryInformation",
                            path=getattr(report, "path", None))
    if report is None:
        meta.extraction_error = "no legacy report was supplied"
        return meta

    meta.file_format = (getattr(report, "format", None) or "CFBF").upper()

    props = _property_sets_of(report)
    if props is None:
        meta.store_presence = {"summary_information": False,
                               "document_summary_information": False}
        meta.extraction_error = (getattr(report, "container_error", None)
                                 or "the container carried no property sets")
        _observe(meta, "NO_METADATA_AT_ALL",
                 "no OLE property-set stream is present in this container")
        return meta

    meta.store_presence = {
        "summary_information": bool(getattr(props, "summary_present", False)),
        "document_summary_information": bool(
            getattr(props, "doc_summary_present", False)),
    }
    meta.author = getattr(props, "author", None)
    meta.last_modified_by = getattr(props, "last_saved_by", None)
    meta.created = getattr(props, "created", None)
    meta.modified = getattr(props, "last_saved", None)
    meta.application = getattr(props, "creating_application", None)
    meta.title = getattr(props, "title", None)
    meta.company = getattr(props, "company", None)
    meta.revision = getattr(props, "revision_number", None)

    if not meta.has_any_metadata:
        # MEASURED: xlwt writes no property-set stream at all, so this is the
        # ordinary output of a legitimate writer and must not read as stripped.
        _observe(meta, "NO_METADATA_AT_ALL",
                 "this container has no property-set stream. MEASURED: the xlwt "
                 "library writes none, so a legitimate writer produces exactly "
                 "this")
    elif not meta.author:
        _observe(meta, "NO_AUTHOR_RECORDED", "no author is recorded")

    # The three-names problem, stated rather than resolved. MEASURED on one clean
    # Excel save: WRITEACCESS 'Sriram Kannan', author 'Fixture Author',
    # last_saved_by 'SRIRAM K'. These are three different facts, and comparing
    # them automatically would fire on every genuine workbook — see
    # biff_extractor's docstring. The values are surfaced; no observation is
    # emitted for their disagreeing.
    biff = getattr(report, "biff", None)
    write_access = getattr(biff, "write_access_user", None) if biff else None
    if write_access:
        meta.notes.append(
            "BIFF WRITEACCESS names %r. This is the installed application's user "
            "name and is a DIFFERENT fact from author and last-saved-by; on "
            "genuine Excel output all three routinely differ, so a disagreement "
            "between them is not evidence." % write_access)

    _resolve_dates(meta)
    if getattr(props, "error", None):
        meta.extraction_error = props.error
    meta.notes.extend(getattr(props, "notes", []) or [])
    return meta


def _property_sets_of(report: Any) -> Any:
    """The PropertySetReport hanging off a legacy report, however it arrived.

    A LegacyForensicReport reaches the property sets through its BIFF module for
    an .xls, but a .doc or .ppt has no BIFF module — so for those the container
    is decoded here. Without this branch, two of the three legacy formats would
    silently have no metadata backend at all.
    """
    biff = getattr(report, "biff", None)
    props = getattr(biff, "property_sets", None) if biff else None
    if props is not None and getattr(props, "present", False):
        return props

    container = getattr(report, "container", None)
    if container is not None and getattr(container, "is_cfbf", False):
        from document_pipeline.legacy.ole_property_set import read_property_sets

        return read_property_sets(container)
    return props


def _resolve_dates(meta: DocumentMetadata) -> None:
    """Compare the two timestamps IN PYTHON and emit a word.

    The prompt never sees two ISO strings and a question. Phase 16 measured that
    handing a model a comparison to perform is how the other two specialists
    became constant classifiers, and metadata_analyst is the one that works
    precisely because it has never been asked to do one.
    """
    created, modified = meta.created, meta.modified
    if not created or not modified:
        return
    parsed_created = _iso(created)
    parsed_modified = _iso(modified)
    if parsed_created is None or parsed_modified is None:
        _observe(meta, "MALFORMED_DATE_FIELD",
                 "a timestamp could not be parsed")
        return
    if parsed_modified < parsed_created:
        _observe(meta, "MODIFIED_BEFORE_CREATED",
                 "last-saved %s precedes created %s" % (modified, created))


def _iso(value: str):
    import datetime

    try:
        text = value.replace("Z", "+00:00") if value.endswith("Z") else value
        parsed = datetime.datetime.fromisoformat(text)
    except (ValueError, AttributeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _from_flags(meta: DocumentMetadata, flags: List[str]) -> None:
    """Translate a source module's flags into weighted observations.

    Only flags with a DECLARED weight cross over. A module flag with no entry in
    OBSERVATION_WEIGHT is recorded as a note rather than passed through
    unweighted — the prompt's whole interface is that every statement carries how
    much it counts.
    """
    for flag in flags:
        if flag in OBSERVATION_WEIGHT:
            _observe(meta, flag)
        else:
            meta.notes.append(
                "%s was raised by the source module and has no declared "
                "prompt weight, so it is not stated as evidence" % flag)


def _note_store_absence(meta: DocumentMetadata, store: str, why: str) -> None:
    if meta.store_presence.get(store) is False and any(meta.store_presence.values()):
        _observe(meta, "NO_SECOND_METADATA_STORE", why)


# ─────────────────────────────────────────────────────────────────────────────
# Dispatch
# ─────────────────────────────────────────────────────────────────────────────

def extract_document_metadata(report: Any) -> DocumentMetadata:
    """Normalise whichever of the three report types this is.

    Dispatch is BY THE REPORT'S OWN SHAPE, not by an extension: the report is
    already the product of content-based routing, and re-deriving the format
    from a filename here would let a renamed file take a different path through
    two layers of the same pipeline.
    """
    if report is None:
        meta = DocumentMetadata()
        meta.extraction_error = "no report was supplied"
        return meta

    name = type(report).__name__
    if name == "LegacyForensicReport":
        return from_legacy_report(report)
    if name == "OoxmlForensicReport":
        return from_ooxml_report(getattr(report, "metadata", None))
    if name == "PdfForensicReport":
        return from_pdf_report(getattr(report, "metadata", None))
    if name == "OoxmlMetadataReport":
        return from_ooxml_report(report)
    if name == "MetadataCrosscheckReport":
        return from_pdf_report(report)

    meta = DocumentMetadata()
    meta.extraction_error = "unrecognised report type %r" % name
    return meta
