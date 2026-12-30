"""
font_subset_anomaly.py — Phase 20, module 3. Whose typesetter wrote this line?
==============================================================================
When a writer embeds a font it usually embeds only the glyphs the document
actually uses, and marks the result by prefixing the PostScript name with six
uppercase letters and a '+': `AAAAAA+BitstreamVeraSans-Roman`. That prefix is a
SUBSET TAG. It identifies a font PROGRAM — one specific bundle of glyphs
produced by one specific embedding operation.

One generation pass produces one tag per program. So when the SAME PostScript
name appears under two different tags, the same typeface was embedded twice, by
two operations that did not know about each other. Text laid down in a later
pass carries its own subset, and that is the signal: the document was assembled
from more than one source, and the paragraph you are reading may not have been
written by whatever wrote the paragraph above it.

THIS IS A LOWER CONFIDENCE SIGNAL THAN incremental_update_chain
---------------------------------------------------------------
Stated plainly because severity weighting is not built this phase and whoever
builds it needs this written down rather than inferred. Module 1's
post-signature finding is close to unambiguous: bytes after a signature are
bytes the signature does not cover, and there is no innocent reading of that.
Conflicting subset tags have SEVERAL innocent readings, all common:

  - merging two PDFs (a cover sheet, an appendix, a scanned annexe)
  - a mail merge or template fill that composites pre-rendered fragments
  - a print pipeline that re-embeds fonts on some pages and not others
  - PDF/A conversion of a file that already had embedded subsets
  - any workflow that stitches output from two different tools

None of those is tampering, and this module cannot tell them apart from an
insertion. It reports the structural fact and leaves the reading to a layer
that has module 1's evidence alongside it. `SIGNAL_STRENGTH` is the constant a
future weighting layer should read; the tests pin it so it cannot quietly drift.

WHAT COUNTS AND WHAT DOES NOT
-----------------------------
Regular and Bold in one document get DIFFERENT subset tags, and that is
completely normal — they are two font programs. A rule keyed on "this document
contains more than one subset tag" would fire on every document that uses bold
text. The comparison is therefore per PostScript NAME, never across a family.

Being on one page matters. Two subsets of one face on separate pages is
ordinary document assembly; two subsets of one face rendering on the SAME page
means text was inserted into existing content, which is the case worth reading.
Both are reported, separately.

HYBRID /XRefStm NOTE, for the outstanding real-fixture gap: this module reads
through pypdf, which resolves hybrid-reference files natively, so it is not
exposed to the limitation recorded in module 1. Nothing here assumes a classic
xref table. Fonts inside object streams are reached normally.

WHAT THIS MODULE DOES NOT DO: it does not parse the embedded font programs. It
never opens a `glyf` table, never compares outlines, never checks whether two
subsets of one face actually contain conflicting glyph data. That would be a
stronger signal and a much larger module; the naming convention is what is
cheap and standard, and pretending otherwise in the output would misrepresent
the evidence.
"""

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Set

# How strongly this module's findings should count once severity weighting
# exists. See the docstring: legitimate document assembly produces these.
SIGNAL_STRENGTH = "low"

# ISO 32000-1 §9.6.4: exactly six uppercase letters, then '+', then the real
# PostScript name. Six EXACTLY and UPPERCASE only — a looser pattern turns
# ordinary PostScript names that happen to contain a '+' into phantom subsets.
SUBSET_TAG_RE = re.compile(r"^([A-Z]{6})\+(.+)$")

# Any of these in a /FontDescriptor means the font program travels with the file.
FONT_FILE_KEYS = ("/FontFile2", "/FontFile3", "/FontFile")

# Bound on how deep nested form XObjects are followed. Real documents nest one
# or two levels; a file that nests further is either generated or hostile, and
# either way the fonts have been found by then.
_MAX_XOBJECT_DEPTH = 4


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FontRecord:
    """One font as one page's resource dictionary names it."""
    resource_name: str
    base_font: str
    subset_tag: Optional[str]
    postscript_name: str
    subtype: Optional[str]
    embedded: bool
    font_file_key: Optional[str]
    pages: List[int]                      # 1-based page numbers


@dataclass
class FontSubsetReport:
    """Subset-tag findings for one PDF. No verdict."""
    path: str
    page_count: int = 0
    fonts: List[FontRecord] = field(default_factory=list)
    subset_font_count: int = 0
    non_subset_font_count: int = 0
    embedded_font_count: int = 0
    tags_by_postscript_name: Dict[str, List[str]] = field(default_factory=dict)
    # The grouping the CONFLICT is actually computed on: one entry per font
    # PROGRAM, which is a PostScript name AND a font subtype. See
    # `_flag_conflicts` for why the subtype belongs in the key. Keys are
    # "Name|Subtype" because this is serialised to JSON, which has no tuple.
    tags_by_font_program: Dict[str, List[str]] = field(default_factory=dict)
    conflicting_postscript_names: List[str] = field(default_factory=list)
    # One typeface embedded as BOTH a composite (Type0) and a simple program in
    # one pass. Recorded, never flagged — it is what Word's PDF export does to
    # every document it writes. Reported so the fact is visible rather than
    # merely absent from the findings.
    cross_subtype_duplicates: List[str] = field(default_factory=list)
    pages_with_conflicts: List[int] = field(default_factory=list)
    font_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    font_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def analyze_font_subsets(path: str) -> FontSubsetReport:
    """Collect every font in the document and compare their subset tags.

    Never raises; a file that will not open is recorded in `font_error`.
    """
    report = FontSubsetReport(path=path)

    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        pages = list(reader.pages)
    except Exception as e:                                   # noqa: BLE001
        report.font_error = "could not open as PDF: %s" % e
        return report

    report.page_count = len(pages)

    # base_font -> record under construction. Keyed by the FULL name including
    # the tag, so one face embedded twice stays two records rather than
    # collapsing into one with two page lists.
    collected: Dict[str, Dict[str, Any]] = {}
    for page_number, page in enumerate(pages, start=1):
        try:
            resources = _page_resources(page)
        except Exception as e:                               # noqa: BLE001
            report.informational.append(
                "PAGE_%d_RESOURCES_UNREADABLE: %s" % (page_number, e))
            continue
        _collect_fonts(resources, page_number, collected, report, depth=0,
                       seen=set())

    report.fonts = [FontRecord(pages=sorted(v.pop("pages")), **v)
                    for v in (dict(rec) for rec in collected.values())]
    report.fonts.sort(key=lambda f: (f.postscript_name, f.subset_tag or ""))

    _summarise(report)
    _flag_conflicts(report)
    return report


# ─────────────────────────────────────────────────────────────────────────────
# Walking the resource tree
# ─────────────────────────────────────────────────────────────────────────────

def _page_resources(page: Any) -> Any:
    """A page's /Resources, following inheritance up the page tree.

    /Resources is an inheritable attribute: a page may omit it entirely and rely
    on /Pages. Reading only the page dictionary finds no fonts at all on
    documents built that way — and finding no fonts looks exactly like finding
    nothing wrong.
    """
    resources = page.get("/Resources")
    if resources is not None:
        return resources.get_object()

    node = page
    for _ in range(_MAX_XOBJECT_DEPTH):
        parent = node.get("/Parent")
        if parent is None:
            break
        node = parent.get_object()
        resources = node.get("/Resources")
        if resources is not None:
            return resources.get_object()
    return {}


def _collect_fonts(resources: Any, page_number: int,
                   collected: Dict[str, Dict[str, Any]],
                   report: FontSubsetReport, depth: int,
                   seen: Set[int]) -> None:
    """Record every font in this resource dictionary, then recurse into any
    form XObjects it references — a stamp, a watermark or an imported page
    carries its own resources, and inserted content is exactly the thing this
    module is looking for, so skipping them would skip the interesting case."""
    if depth > _MAX_XOBJECT_DEPTH or not hasattr(resources, "get"):
        return

    fonts = resources.get("/Font")
    if fonts is not None:
        try:
            fonts = fonts.get_object()
            for resource_name, ref in fonts.items():
                _record_font(str(resource_name), ref, page_number, collected)
        except Exception as e:                               # noqa: BLE001
            report.informational.append(
                "PAGE_%d_FONT_DICT_UNREADABLE: %s" % (page_number, e))

    xobjects = resources.get("/XObject")
    if xobjects is None:
        return
    try:
        xobjects = xobjects.get_object()
    except Exception:                                        # noqa: BLE001
        return
    for ref in xobjects.values():
        try:
            xobj = ref.get_object()
        except Exception:                                    # noqa: BLE001
            continue
        marker = id(xobj)
        if marker in seen:
            continue
        seen.add(marker)
        nested = xobj.get("/Resources")
        if nested is not None:
            _collect_fonts(nested.get_object(), page_number, collected,
                           report, depth + 1, seen)


def _record_font(resource_name: str, ref: Any, page_number: int,
                 collected: Dict[str, Dict[str, Any]]) -> None:
    try:
        font = ref.get_object()
    except Exception:                                        # noqa: BLE001
        return
    base_font = font.get("/BaseFont")
    if base_font is None:
        return
    base_font = str(base_font).lstrip("/")

    if base_font in collected:
        collected[base_font]["pages"].add(page_number)
        return

    tag, postscript = _split_subset_tag(base_font)
    font_file_key, embedded = _embedding_of(font)
    collected[base_font] = {
        "resource_name": resource_name,
        "base_font": base_font,
        "subset_tag": tag,
        "postscript_name": postscript,
        "subtype": str(font.get("/Subtype")).lstrip("/")
                   if font.get("/Subtype") is not None else None,
        "embedded": embedded,
        "font_file_key": font_file_key,
        "pages": {page_number},
    }


def _split_subset_tag(base_font: str):
    m = SUBSET_TAG_RE.match(base_font)
    return (m.group(1), m.group(2)) if m else (None, base_font)


def _embedding_of(font: Any):
    """Find the /FontDescriptor and report which font-file key it carries.

    Type0 fonts keep the descriptor one level down in /DescendantFonts, so a
    lookup on the top-level dictionary alone reports every CID font in the world
    as not embedded — which on a CJK document is every font on the page.
    """
    descriptor = font.get("/FontDescriptor")
    if descriptor is None:
        descendants = font.get("/DescendantFonts")
        if descendants is not None:
            try:
                for child in descendants.get_object():
                    descriptor = child.get_object().get("/FontDescriptor")
                    if descriptor is not None:
                        break
            except Exception:                                # noqa: BLE001
                descriptor = None
    if descriptor is None:
        return None, False
    try:
        descriptor = descriptor.get_object()
    except Exception:                                        # noqa: BLE001
        return None, False
    for key in FONT_FILE_KEYS:
        if key in descriptor:
            return key, True
    return None, False


# ─────────────────────────────────────────────────────────────────────────────
# Findings
# ─────────────────────────────────────────────────────────────────────────────

def _summarise(report: FontSubsetReport) -> None:
    for font in report.fonts:
        if font.subset_tag:
            report.subset_font_count += 1
            report.tags_by_postscript_name.setdefault(
                font.postscript_name, []).append(font.subset_tag)
            report.tags_by_font_program.setdefault(
                _program_key(font), []).append(font.subset_tag)
        else:
            report.non_subset_font_count += 1
        if font.embedded:
            report.embedded_font_count += 1

    for tags in report.tags_by_postscript_name.values():
        tags.sort()
    for tags in report.tags_by_font_program.values():
        tags.sort()

    if report.embedded_font_count == 0:
        report.informational.append("NO_EMBEDDED_FONTS")
    if report.subset_font_count == 0:
        report.informational.append("NO_SUBSET_FONTS")


def _program_key(font: "FontRecord") -> str:
    """One font PROGRAM: a PostScript name AND a subtype.

    A "Name|Subtype" string rather than a tuple because the report is
    serialised to JSON, which has no tuple key.
    """
    return "%s|%s" % (font.postscript_name, font.subtype or "?")


def _flag_conflicts(report: FontSubsetReport) -> None:
    """Two subsets of one FONT PROGRAM. Not two subsets of one typeface.

    THE CORRECTION OF 2026-08-28, and it is one the module docstring's own
    argument already implies. That docstring says a subset tag "identifies a font
    PROGRAM — one specific bundle of glyphs produced by one specific embedding
    operation", and it excludes Regular vs Bold from the comparison on exactly
    that ground: "they are two font programs". A Type0 (composite, CID-keyed)
    font and a simple TrueType font of one typeface are two font programs by the
    same reasoning — different dictionaries, different encodings, different
    glyph-selection mechanisms — and Word emits BOTH from a single export
    whenever a document's text needs both encoding paths.

    The grouping was per PostScript NAME, so those two programs read as one
    typeface embedded twice, which is the module's tampering signal.

    MEASURED 2026-08-28, real Word File > Export PDFs, one session and one export
    each, eleven documents from a bare heading-plus-paragraph up to a report with
    a table, header, footer, footnote and second typeface:

        raised a font finding                                      11 / 11
        ...where EVERY clashing pair differed ONLY in subtype      11 / 11
        ...where any clashing pair SHARED a subtype                 0 / 11

    Across all twenty real clean PDFs available (Word Export, PowerPoint
    SaveAs, Microsoft Print to PDF): twelve fired, all twelve cross-subtype
    only, none with a same-subtype clash. Even the plainest export fires, so
    this is not about document complexity — Word simply writes both programs.

    THE SIGNAL IS UNTOUCHED, and that is checkable rather than asserted: both
    tampered fixtures clash WITHIN one subtype (BitstreamVeraSans-Roman TrueType
    AAAAAA against TrueType BCDEFG; BitstreamVeraSans-Bold TrueType AAAAAA
    against TrueType BBBBBB) and both still fire. Text inserted from another
    source arrives with its own program of the same kind; it does not arrive as
    a composite twin of an existing simple font.

    NOT A DEMOTION. `SIGNAL_STRENGTH` is unchanged at "low". Demoting further
    would have left a flag firing on essentially every Word-exported PDF in
    existence, and this module's whole subject is PDFs produced by office
    software.
    """
    conflicting_programs = sorted(key for key, tags
                                  in report.tags_by_font_program.items()
                                  if len(set(tags)) > 1)
    conflicting = sorted({key.rsplit("|", 1)[0] for key in conflicting_programs})
    report.conflicting_postscript_names = conflicting
    if conflicting:
        report.font_flags.append("MULTIPLE_SUBSET_TAGS_FOR_SAME_FONT")

    # The excluded case, RECORDED. A typeface embedded as two different kinds of
    # program in one pass is a real and slightly interesting fact about the
    # producer; it is simply not evidence of a second producer.
    report.cross_subtype_duplicates = sorted(
        name for name, tags in report.tags_by_postscript_name.items()
        if len(set(tags)) > 1 and name not in conflicting)
    if report.cross_subtype_duplicates:
        report.informational.append("TYPEFACE_EMBEDDED_AS_TWO_PROGRAM_KINDS")

    # Per page. Two subsets of one program on SEPARATE pages is ordinary
    # assembly; both rendering on ONE page means text was inserted into existing
    # content. Grouped by program for the same reason as above.
    pages: List[int] = []
    for key in conflicting_programs:
        by_page: Dict[int, Set[str]] = {}
        for font in report.fonts:
            if _program_key(font) != key or not font.subset_tag:
                continue
            for page in font.pages:
                by_page.setdefault(page, set()).add(font.subset_tag)
        pages.extend(page for page, tags in by_page.items() if len(tags) > 1)
    report.pages_with_conflicts = sorted(set(pages))
    if report.pages_with_conflicts:
        report.font_flags.append("MULTIPLE_SUBSET_TAGS_ON_ONE_PAGE")

    # One face both subsetted and embedded whole. A writer picks one strategy
    # per face; both present means two writers. Only counts when BOTH forms are
    # actually embedded — an unembedded standard-14 name colliding with an
    # embedded subset of the same face is a different and unremarkable thing.
    subsetted = {f.postscript_name for f in report.fonts
                 if f.subset_tag and f.embedded}
    whole = {f.postscript_name for f in report.fonts
             if not f.subset_tag and f.embedded}
    if subsetted & whole:
        report.font_flags.append("MIXED_SUBSET_AND_FULL_EMBEDDING")
