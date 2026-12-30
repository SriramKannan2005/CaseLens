"""
relationship_graph_audit.py — Phase 21, module 1. An OOXML package's wiring.
=============================================================================
An OOXML document is a ZIP of XML parts held together by an explicit graph:
every part that references another does so through a `_rels/*.rels` file, by
relationship Id, never by filename in the content. Nothing is reachable except
through that graph. This module reads the graph and reports where it disagrees
with what the ZIP actually contains — a relationship whose target is gone, a part
no relationship reaches, a part the archive's own index has forgotten.

The Phase 20 analogue is module 1's revision chain: both read the STRUCTURE a
reader resolves away rather than the content it resolves to.

WHY zipfile + xml.etree, AND WHERE THAT IS NOT ENOUGH
-----------------------------------------------------
An OOXML package is ZIP + XML, so the stdlib covers it and lxml buys nothing here
— this module needs no recover-mode and no comment preservation. But the Phase 20
lesson does transfer, in a different costume: the convenience layer of a format
library hides exactly what a forensic reader wants. TWO measured cases, both of
which this module therefore reads around:

  `ZipFile.read(name)` COLLAPSES DUPLICATES. A package can carry two entries with
  one name. MEASURED on tests/ooxml_fixtures.duplicate_part_name(): `infolist()`
  returns both, `read("word/document.xml")` returns only the second, silently.
  The first payload ships inside the document and is invisible to any code that
  reads parts by name. This module therefore enumerates through `infolist()` and
  opens through `open(zinfo)`, never `namelist()` / `read(name)`.

  THE CENTRAL DIRECTORY CAN LIE. A ZIP reader trusts the index at the end of the
  file, not the payload area. Delete one central directory record and the local
  file header and payload stay behind, unreachable and unreported. MEASURED:
  `zipfile` lists 17 entries for a file holding 18 `PK\\x03\\x04` local headers;
  Word reads the same index and is equally blind. No zipfile API exposes this, so
  `_scan_local_headers()` walks the payload area in raw bytes and the two
  enumerations are compared.

STDLIB XML AGAINST HOSTILE INPUT — MEASURED, NOT ASSUMED
--------------------------------------------------------
The standing advice is to reach for `defusedxml` whenever XML arrives from
outside, and a forensic tool's input is hostile by definition. MEASURED on
CPython 3.9.13 before deciding: an external-entity payload
(`<!ENTITY x SYSTEM "file:///C:/Windows/win.ini">`) raises `ParseError: undefined
entity` — ElementTree never resolves external entities — and a nine-level
billion-laughs payload raises `ParseError: limit on input amplification factor
(from DTD and entities) breached` from expat's own protection. Both are refused
before this module sees a tree, and a refused `.rels` file lands in
`unreadable_rels_parts` like any other unparseable one rather than taking the
audit down.

So `defusedxml` is not added: it would be a dependency that changes no measured
behaviour here. Neither protection is this module's doing, though, so
`TestHostileXmlIsNotAParserProblem` pins both as a CANARY — if a future
interpreter or expat build drops either, that test fails and this reasoning gets
revisited rather than quietly ageing.

xml.etree normalises namespaces to `{uri}local` — deterministic, and the OPC
relationship namespace is fixed, so nothing is lost. It DOES discard comments and
the XML declaration. That is acceptable here and stated rather than assumed: this
module reads `Id`, `Type`, `Target` and `TargetMode` attributes, and a comment in
a `.rels` file is not a signal it claims to read. A later module that wants to
compare a part's raw serialisation must not reuse this parse.

WHAT IT REPORTS, AND WHAT IT REFUSES TO
---------------------------------------
Findings, not a verdict. `SIGNAL_STRENGTH` declares what each finding is worth as
a STRING, so a later severity layer cannot find arithmetic already done here and
cannot sum these by accident. `TestNoVerdictLeaks` fails if a verdict-shaped key
appears anywhere in the output.

  PART_ABSENT_FROM_CENTRAL_DIRECTORY  high   Payload and local header present,
                                             index record gone. Unreachable by
                                             every reader including Word, and not
                                             a state any writer can produce — the
                                             index is built from the payload area.
  DUPLICATE_PART_NAME                 high   Two entries, one name. Readers take
                                             one; the other is carried content.
                                             Also not something a writer emits.
  ORPHANED_RELATIONSHIP_TARGET        medium A relationship outlived its target.
                                             Strong, but LOUD: python-docx refuses
                                             to open such a file at all
                                             (MEASURED, see ooxml_fixtures
                                             .assert_does_not_open). A tamper that
                                             breaks the document announces itself.
  UNREFERENCED_PART                   medium Content no relationship reaches.
                                             Quieter than the above: the document
                                             opens and renders normally.
  RID_NUMBERING_GAP                   low    A hole in one .rels file's Id
                                             sequence. See below.
  PACKAGE_RELATIONSHIPS_MISSING       high   No `_rels/.rels`. Reachability has no
                                             root, so unreferenced-part detection
                                             is SUPPRESSED rather than reported
                                             against an empty reachable set.
  MAIN_PART_UNREADABLE                medium The part the package names as its
                                             main document is present in the
                                             index and holds no parseable XML.
                                             XLSX AND PPTX ONLY — see below.
  CONTENT_TYPES_PART_MISSING          high   No `[Content_Types].xml`. Not an OPC
                                             package. Content-type checking is
                                             SUPPRESSED, same as reachability is
                                             without `_rels/.rels`.
  CONTENT_TYPES_PART_UNREADABLE       high   Present, holds no parseable XML.
                                             Same suppression, different cause,
                                             kept separate because "absent" and
                                             "corrupt" are different events.
  CONTENT_TYPE_WITHOUT_PART           medium `[Content_Types].xml` declares an
                                             Override for a part the package does
                                             not contain. See below.
  UNDECLARED_PART_CONTENT_TYPE        medium A part with neither an Override nor
                                             a Default covering its extension.
                                             See below.

THE SECOND OPC CLAIM: CONTENT TYPES
------------------------------------
`[Content_Types].xml` is the package's other index. Every part must be typed,
either by an `<Override PartName=.../>` naming it or by a `<Default
Extension=.../>` covering its extension, and a reader that cannot type a part
refuses it. That is a claim over the SAME part list the relationship graph is
checked against, which is why it lives here rather than in a new module — it is
the same question (does this package's structure match its own claims) asked of a
sibling mechanism.

Both directions were found real, and MEASURED they are not the same kind of
finding at all:

  UNDECLARED_PART_CONTENT_TYPE is LOUD. MEASURED, python-docx on a package
  carrying a referenced part with no declared type: `KeyError: no content type
  for partname '/word/embeddings/payload.dat' in [Content_Types].xml`. The
  document does not open. Same class as ORPHANED_RELATIONSHIP_TARGET, and
  declared medium for the same reason.

  CONTENT_TYPE_WITHOUT_PART is QUIET. MEASURED, python-docx opens a package whose
  `[Content_Types].xml` declares `/word/glossary/document.xml` when no such part
  exists, without complaint. It is the content-type analogue of
  UNREFERENCED_PART: the document renders normally and its own index is wrong.
  Declared medium to match, and because the benign cause is common — an editor
  that removed a part without tidying the declaration produces it, and MEASURED,
  removing `word/numbering.xml` from real python-docx output leaves exactly this
  behind.

IT IS NOT THE SAME FINDING AS UNREFERENCED_PART, and that was checked rather than
assumed. The two are orthogonal: a part can be typed and unreachable (the
`unreferenced_part` fixture, which declares `<Default Extension="bin"/>` on
purpose) or reachable and untyped (the `part_without_content_type` fixture, which
adds a real relationship to it). MEASURED, the untyped-but-referenced fixture
raises UNDECLARED_PART_CONTENT_TYPE and NOT UNREFERENCED_PART. Reusing the
existing flag would have said "no relationship reaches this" about a part a
relationship reaches.

THE EXTENSION TRAP — MEASURED ON CLEAN FILES, NOT DISCOVERED AFTER
--------------------------------------------------------------------
`os.path.splitext("_rels/.rels")` returns `("_rels/.rels", "")`. A part whose
basename begins with a dot has NO extension by that function, so a Default-based
check written with `splitext` reports every `.rels` file in every package as
untyped — 15 of them in a clean pptx, i.e. the check fires on every OOXML
document ever written. `_extension_of()` takes the basename and splits on the
LAST dot instead. `TestContentTypeValidation` pins it against all three writers'
real output, which MEASURED is fully consistent in both directions: zero
undeclared parts and zero declarations without a part, across docx, xlsx and
pptx.

Matching is CASE-INSENSITIVE on both PartName and Extension, per OPC. All three
writers emit lowercase, so nothing here depends on it — it is there so a
repackaged file that changed case does not produce two false findings at once
(an undeclared part and a declaration with no part, from one name).

Parts absent from the central directory are EXCLUDED from the undeclared check.
No writer declared them, by construction, and PART_ABSENT_FROM_CENTRAL_DIRECTORY
is already the stronger and more specific finding — the same rule ghosts are
excluded from `_find_unreferenced` under.

WHY MAIN_PART_UNREADABLE EXISTS, AND WHY IT IS NOT A CONTENT CHECK
-------------------------------------------------------------------
This module otherwise says nothing about part CONTENT, and that boundary is kept:
what is read here is whether the bytes have an XML root element AT ALL, never
what is in it. The claim being checked is structural and is the package's own —
`_rels/.rels` names one part as the officeDocument, and a package whose named
main part holds zero bytes is a package contradicting itself in the same way a
relationship pointing at a deleted part does.

The gap it closes was real and MEASURED: before this, a zero-byte or truncated
`xl/workbook.xml` or `ppt/presentation.xml` inside an otherwise valid ZIP raised
NOTHING from any of the three OOXML modules, and the package classified CLEAN.
MEASURED with the real readers on all three formats, zero-byte and truncated:
openpyxl, python-pptx and python-docx all refuse the file (`XMLSyntaxError:
Document is empty` / a mid-attribute syntax error). A document that no reader can
open was being reported as clean.

DECLARED medium, NOT high, ON THIS MODULE'S OWN PRECEDENT. The finding is in the
same class as ORPHANED_RELATIONSHIP_TARGET, which is medium for a stated reason —
it is LOUD. A truncated main part breaks the document for every reader, so it
announces itself, and it has a common benign cause that tampering does not: an
interrupted copy, a full disk, a failed transfer. Escalating it would put
TAMPER_SUSPECTED on ordinary corruption. FLAGGED_FOR_REVIEW is the honest answer
and it is the whole fix — the defect was CLEAN, not an under-weighted flag.

XLSX AND PPTX ONLY, DELIBERATELY. For .docx/.docm the same condition is already
detected by module 3 (`rsid_discontinuity.DOCUMENT_PART_UNREADABLE`), which must
parse `word/document.xml` to do its own job and therefore sees an unparseable one
first. Raising it here as well would report one defect twice from two modules.
The division is: this module owns whether the named main part is PRESENT (absence
is ORPHANED_RELATIONSHIP_TARGET), module 3 owns whether the docx one is READABLE,
and this check fills the two formats that have no module 3. `_MAIN_PART_BY_FORMAT`
omits docx for that reason and `TestMainPartReachability` pins the docx path
reaching a verdict through module 3, so the coverage cannot go quiet if module 3
changes.

The main part name is taken from the package's own officeDocument relationship,
not from the extension, because that is what a real reader resolves — python-pptx
fails with `no relationship of type '.../officeDocument'`, not with a filename.
`_MAIN_PART_BY_FORMAT` is the fallback for a package with no such relationship,
and MEASURED, its two entries are exactly what openpyxl and python-pptx emit
(`xl/workbook.xml`, `ppt/presentation.xml`; python-docx emits
`word/document.xml`). `TestMainPartReachability` re-measures that against live
writer output rather than trusting the constant.

WHY RID_NUMBERING_GAP IS DECLARED LOW, AND WHAT WOULD RAISE IT
---------------------------------------------------------------
A gap is not evidence of tampering on its own. Deleting an image in Word removes
a relationship and does not re-pack the numbering, so ordinary editing produces
gaps. What is measured here is only the other half: MEASURED, all three writers
emit contiguous Id sequences on a freshly written file (docx 1-4 and 1-8, xlsx
1-3 and 1-3, pptx 1-4, 1-7, 1-12, 1). So a gap means the file is not as-written —
which is true of every edited document in existence. The natural gap rate across
real, edited Office documents has NOT been measured, and until it is, this
finding is context for the others rather than a finding in its own right. That
measurement is what would justify raising it.

KNOWN LIMITS, stated rather than discovered later:
  - The local-header scan walks the payload area sequentially using each header's
    declared compressed size. An entry written with a streaming data descriptor
    (general-purpose flag bit 3, sizes deferred to after the payload) cannot be
    stepped over that way. The scan then STOPS and `local_header_scan_complete`
    is False, rather than guessing an offset and reporting invented parts. None of
    the three writers produces one.
  - An unreadable `.rels` file makes reachability incomplete downstream of it.
    Those parts are named in `unreadable_rels_parts`, and unreferenced findings on
    a package with a non-empty one should be read with that in mind.
  - ZIP64 is not handled in the local-header scan. A single OOXML part above 4 GiB
    is not a case this has met; it would end the scan, not corrupt it.
  - This module says nothing about part CONTENT. A relationship pointing at a real
    part whose bytes were replaced is invisible here, by design — that is module
    2's and module 3's territory.
"""

import os
import posixpath
import re
import struct
import zipfile
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import unquote
import xml.etree.ElementTree as ET

RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_REL_TAG = "{%s}Relationship" % RELS_NS

CONTENT_TYPES_PART = "[Content_Types].xml"
ROOT_RELS_PART = "_rels/.rels"

# The relationship type that names a package's main document part. One value for
# all three formats — the TARGET differs, the type does not.
OFFICE_DOCUMENT_REL_TYPE = ("http://schemas.openxmlformats.org/officeDocument/"
                            "2006/relationships/officeDocument")

# Fallback main-part names, for a package whose `_rels/.rels` does not name one.
# MEASURED against live openpyxl and python-pptx output, not taken from the spec.
# DOCX IS DELIBERATELY ABSENT: `word/document.xml`'s readability is module 3's
# finding, and raising it here too would report one defect twice. See the module
# docstring.
_MAIN_PART_BY_FORMAT = {"xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}

# Parts addressed by OPC naming convention rather than by any relationship.
# Omitting this exemption would report `[Content_Types].xml` and all 15 `.rels`
# files of a clean PowerPoint deck as unreferenced content — i.e. would fire on
# every OOXML document ever written.
_RELS_DIR = "_rels"

_RID_RE = re.compile(r"^rId(\d+)$")

CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_DEFAULT_TAG = "{%s}Default" % CONTENT_TYPES_NS
_OVERRIDE_TAG = "{%s}Override" % CONTENT_TYPES_NS

# Findings, and what each is worth. Strings, deliberately: a later severity layer
# must weigh these itself and must not find a number here it can add up.
SIGNAL_STRENGTH: Dict[str, str] = {
    "PART_ABSENT_FROM_CENTRAL_DIRECTORY": "high",
    "DUPLICATE_PART_NAME": "high",
    "PACKAGE_RELATIONSHIPS_MISSING": "high",
    "ORPHANED_RELATIONSHIP_TARGET": "medium",
    "UNREFERENCED_PART": "medium",
    "MAIN_PART_UNREADABLE": "medium",
    "CONTENT_TYPES_PART_MISSING": "high",
    "CONTENT_TYPES_PART_UNREADABLE": "high",
    "CONTENT_TYPE_WITHOUT_PART": "medium",
    "UNDECLARED_PART_CONTENT_TYPE": "medium",
    "RID_NUMBERING_GAP": "low",
}

# The order findings appear in `flags`. Fixed rather than derived from a set, so
# two audits of one file produce identical output — see TestOutputContract.
_FLAG_ORDER = ("PART_ABSENT_FROM_CENTRAL_DIRECTORY", "DUPLICATE_PART_NAME",
               "PACKAGE_RELATIONSHIPS_MISSING", "CONTENT_TYPES_PART_MISSING",
               "CONTENT_TYPES_PART_UNREADABLE", "MAIN_PART_UNREADABLE",
               "ORPHANED_RELATIONSHIP_TARGET", "UNREFERENCED_PART",
               "CONTENT_TYPE_WITHOUT_PART", "UNDECLARED_PART_CONTENT_TYPE",
               "RID_NUMBERING_GAP")

_EXT_TO_FORMAT = {".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx",
                  ".docm": "docx", ".xlsm": "xlsx", ".pptm": "pptx"}

_MAX_LOCAL_HEADERS = 65535          # a package is hostile long before this


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RelationshipRecord:
    """One `<Relationship>` element, and where it came from.

    `source_part` is the part the relationship belongs TO — the empty string for
    the package-level `_rels/.rels`. `resolved_target` is meaningful only for
    internal relationships; for an external one it repeats the raw target,
    because a URL has no package part to resolve to.
    """
    rel_id: str
    rels_part: str
    source_part: str
    rel_type: str
    target: str
    resolved_target: str
    is_external: bool


@dataclass(frozen=True)
class RidGap:
    """A hole in one .rels file's `rId<N>` sequence."""
    rels_part: str
    missing_ids: List[int]
    highest_id: int


@dataclass
class RelationshipGraphReport:
    """What one OOXML package's relationship graph says about itself."""
    path: str
    format: Optional[str] = None
    parts: List[str] = field(default_factory=list)
    relationships: List[RelationshipRecord] = field(default_factory=list)
    orphaned_targets: List[RelationshipRecord] = field(default_factory=list)
    unreferenced_parts: List[str] = field(default_factory=list)
    duplicate_part_names: List[str] = field(default_factory=list)
    parts_absent_from_central_directory: List[str] = field(default_factory=list)
    rid_gaps: List[RidGap] = field(default_factory=list)
    unreadable_rels_parts: List[str] = field(default_factory=list)
    # The part the package names as its main document, and why it could not be
    # parsed. `main_part` is populated for xlsx/pptx only — see the docstring.
    main_part: Optional[str] = None
    main_part_unreadable_reason: Optional[str] = None
    # The package's other index. `content_types_status` is one of "ok",
    # "missing" or "unreadable"; the two finding lists stay empty unless it is
    # "ok", because a check against an index that could not be read is not a
    # finding about the document.
    content_types_status: str = "not_checked"
    declared_content_type_extensions: List[str] = field(default_factory=list)
    declared_content_type_parts: List[str] = field(default_factory=list)
    content_types_without_part: List[str] = field(default_factory=list)
    parts_without_content_type: List[str] = field(default_factory=list)
    external_relationship_count: int = 0
    local_header_scan_complete: bool = False
    parse_error: Optional[str] = None
    flags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# OPC part-name resolution
# ─────────────────────────────────────────────────────────────────────────────

def resolve_target(source_part: str, target: str) -> str:
    """Resolve a relationship `Target` to a package part name.

    `source_part` is the part that OWNS the relationship — `word/document.xml`
    for `word/_rels/document.xml.rels`, and the empty string for the package-level
    `_rels/.rels`. Resolution is relative to that part's DIRECTORY.

    Three real forms, all emitted by the three writers this is tested against:
      plain              `styles.xml`             -> `word/styles.xml`
      parent-relative    `../customXml/item1.xml` -> `customXml/item1.xml`
      package-absolute   `/xl/worksheets/s1.xml`  -> `xl/worksheets/s1.xml`

    Backslashes are folded to forward slashes and percent-escapes are decoded
    before comparison, because a target that names the same part in a different
    encoding would otherwise produce TWO false findings from one file: an orphan
    for the target that "does not exist", and an unreferenced part for the part
    nothing appears to reach.
    """
    cleaned = unquote(target.replace("\\", "/")).strip()
    if cleaned.startswith("/"):
        return posixpath.normpath(cleaned.lstrip("/"))
    base = posixpath.dirname(source_part)
    return posixpath.normpath(posixpath.join(base, cleaned)) if base else \
        posixpath.normpath(cleaned)


def rels_part_for(part: str) -> str:
    """The `.rels` part that describes `part`. Naming convention, not a lookup."""
    directory, name = posixpath.split(part)
    return posixpath.join(directory, _RELS_DIR, name + ".rels") if directory \
        else posixpath.join(_RELS_DIR, name + ".rels")


def owner_of_rels_part(rels_part: str) -> str:
    """The part a `.rels` file describes. `_rels/.rels` -> `""` (the package)."""
    directory, name = posixpath.split(rels_part)
    owner_dir = posixpath.dirname(directory)          # strip the `_rels` segment
    owner_name = name[:-len(".rels")] if name.endswith(".rels") else name
    return posixpath.join(owner_dir, owner_name) if owner_dir else owner_name


def _is_rels_part(part: str) -> bool:
    return _RELS_DIR in part.split("/")


# ─────────────────────────────────────────────────────────────────────────────
# The audit
# ─────────────────────────────────────────────────────────────────────────────

def audit_relationship_graph(path: str) -> RelationshipGraphReport:
    """Audit one OOXML package's relationship graph. Findings, never a verdict."""
    report = RelationshipGraphReport(path=path)
    report.format = _EXT_TO_FORMAT.get(os.path.splitext(path)[1].lower())

    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        report.parse_error = "%s: %s" % (type(e).__name__, e)
        return report

    try:
        with zipfile.ZipFile(path) as z:
            indexed = [info.filename for info in z.infolist()]
            rels_sources = {name: _read_entry(z, info)
                            for info, name in ((i, i.filename) for i in z.infolist())
                            if name.endswith(".rels")}
            # LAST entry of that name, matching what a reader resolves to if the
            # package carries two. The duplication is DUPLICATE_PART_NAME's
            # finding; this must not silently audit the shadowed copy instead.
            ct_infos = [i for i in z.infolist() if i.filename == CONTENT_TYPES_PART]
            content_types_source = _read_entry(z, ct_infos[-1]) if ct_infos else None
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:
        report.parse_error = "%s: %s" % (type(e).__name__, e)
        return report

    ghosts, report.local_header_scan_complete = _ghost_parts(raw, indexed)
    report.parts = indexed + ghosts
    report.parts_absent_from_central_directory = sorted(ghosts)
    report.duplicate_part_names = sorted(
        {n for n in indexed if indexed.count(n) > 1})

    _parse_relationships(report, rels_sources)
    _find_orphans(report, set(report.parts))
    _find_unreferenced(report, rels_sources)
    _find_rid_gaps(report, rels_sources)
    _check_main_part(report, path)
    _check_content_types(report, indexed, content_types_source)
    _raise_flags(report)
    return report


def main_part_name(report: "RelationshipGraphReport") -> Optional[str]:
    """The part this package names as its main document, or None.

    Read from the package's own officeDocument relationship first, because that
    is what a real reader resolves — python-pptx refuses a package missing it
    with `no relationship of type '.../officeDocument'`, naming the TYPE and not
    a filename. `_MAIN_PART_BY_FORMAT` is the fallback for a package that has no
    such relationship, and it is measured against live writer output rather than
    read off the spec (see the module docstring).
    """
    for rel in report.relationships:
        if (rel.rels_part == ROOT_RELS_PART and not rel.is_external
                and rel.rel_type == OFFICE_DOCUMENT_REL_TYPE):
            return rel.resolved_target
    return _MAIN_PART_BY_FORMAT.get(report.format or "")


def _check_main_part(report: RelationshipGraphReport, path: str) -> None:
    """Does the part the package names as its main document hold any XML?

    XLSX AND PPTX ONLY. `word/document.xml` is module 3's to read — it has to
    parse it for the rsid analysis anyway — and raising this here as well would
    report one defect twice from two modules. See the module docstring.

    A main part that is ABSENT is not this finding: it is already reported as
    ORPHANED_RELATIONSHIP_TARGET by the relationship half of this module, which
    is the more specific statement. Saying it twice would let a severity layer
    count one edit as two — the same rule ghosts are excluded under in
    `_find_unreferenced`.
    """
    if (report.format or "") not in _MAIN_PART_BY_FORMAT:
        return
    report.main_part = main_part_name(report)
    if not report.main_part or report.main_part not in set(report.parts):
        return

    try:
        with zipfile.ZipFile(path) as z:
            # LAST matching entry, not the first. With two entries of one name a
            # reader resolves to the second (MEASURED — the reason this module
            # exists), so checking the first would report on a part no reader
            # reads. The duplication itself is DUPLICATE_PART_NAME's finding.
            infos = [i for i in z.infolist() if i.filename == report.main_part]
            if not infos:
                return
            raw = _read_entry(z, infos[-1])
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:
        report.main_part_unreadable_reason = "%s: %s" % (type(e).__name__, e)
        return

    if not raw.strip():
        report.main_part_unreadable_reason = "part is empty (%d bytes)" % len(raw)
        return
    try:
        # Parsed and discarded. Only the ROOT ELEMENT's existence is read; what
        # the tree contains is deliberately not this module's business.
        ET.fromstring(raw)
    except ET.ParseError as e:
        report.main_part_unreadable_reason = "ParseError: %s" % e


def _read_entry(z: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """Read ONE entry by its ZipInfo.

    Not `z.read(name)`. With two same-named entries that returns the last one and
    the first becomes unreadable — the measured behaviour this module exists to
    see around. Reading a duplicated `.rels` file by name would parse one of them
    twice and never look at the other.
    """
    with z.open(info) as fh:
        return fh.read()


def _parse_relationships(report: RelationshipGraphReport,
                         rels_sources: Dict[str, bytes]) -> None:
    """Every `<Relationship>` in every `.rels` part, with its origin attached."""
    for rels_part in sorted(rels_sources):
        try:
            root = ET.fromstring(rels_sources[rels_part])
        except ET.ParseError:
            # One unreadable .rels must not cost the other .rels files' findings.
            report.unreadable_rels_parts.append(rels_part)
            continue

        source_part = owner_of_rels_part(rels_part)
        for element in root.findall(_REL_TAG):
            rel_id = element.get("Id") or ""
            target = element.get("Target") or ""
            external = (element.get("TargetMode") or "").lower() == "external"
            report.relationships.append(RelationshipRecord(
                rel_id=rel_id,
                rels_part=rels_part,
                source_part=source_part,
                rel_type=element.get("Type") or "",
                target=target,
                # An external target is a URL. Resolving it against a directory
                # would manufacture a part name that cannot exist, and then an
                # orphan finding for it.
                resolved_target=target if external
                else resolve_target(source_part, target),
                is_external=external,
            ))
            if external:
                report.external_relationship_count += 1


def _find_orphans(report: RelationshipGraphReport, present: Set[str]) -> None:
    """Internal relationships whose target is not in the package."""
    report.orphaned_targets = [
        rel for rel in report.relationships
        if not rel.is_external and rel.resolved_target not in present
    ]


def _find_unreferenced(report: RelationshipGraphReport,
                       rels_sources: Dict[str, bytes]) -> None:
    """Parts no relationship reaches, by WALKING the graph from the root.

    A set difference over "every target named anywhere" is the cheap version and
    it is wrong: a part referenced only by a part that is itself unreachable is
    unreachable, and the cheap version calls it referenced. The walk is
    breadth-first from `_rels/.rels` with a visited set, which is load-bearing
    rather than defensive — every .pptx python-pptx writes contains a real cycle
    (slideLayout -> slideMaster -> slideLayout).
    """
    if ROOT_RELS_PART not in rels_sources:
        return                          # reachability has no root; see _raise_flags

    by_source: Dict[str, List[RelationshipRecord]] = {}
    for rel in report.relationships:
        if not rel.is_external:
            by_source.setdefault(rel.source_part, []).append(rel)

    reachable: Set[str] = set()
    queue: List[str] = [""]             # the package itself
    seen: Set[str] = {""}
    while queue:
        part = queue.pop(0)
        for rel in by_source.get(part, ()):
            target = rel.resolved_target
            reachable.add(target)
            if target not in seen:
                seen.add(target)
                queue.append(target)

    ghosts = set(report.parts_absent_from_central_directory)
    report.unreferenced_parts = sorted({
        part for part in report.parts
        if part not in reachable
        and part != CONTENT_TYPES_PART      # reachable by OPC convention
        and not _is_rels_part(part)         # addressed by naming convention
        # A ghost is already reported as the stronger, more specific finding.
        # Saying it twice would let a severity layer count one edit as two.
        and part not in ghosts
    })


def _extension_of(part: str) -> str:
    """The part's extension, lowercased, for a `<Default Extension=...>` lookup.

    NOT `os.path.splitext`. MEASURED: `splitext("_rels/.rels")` returns an empty
    extension, because the basename begins with a dot — so a check built on it
    reports every `.rels` file in every package as untyped, which is 15 of the 38
    parts in a clean pptx. The basename's LAST dot is the OPC rule and is what is
    used here. See the module docstring.
    """
    base = part.rpartition("/")[2]
    return base.rpartition(".")[2].lower() if "." in base else ""


def _normalise_part_name(part_name: str) -> str:
    """An OPC PartName reduced to the form ZIP entry names are compared in.

    Leading slash stripped and lowercased: OPC part names are absolute and
    compare case-insensitively, ZIP entry names are relative. Comparing the two
    raw forms would report one part TWICE from a single naming difference — as
    undeclared, and as a declaration with no part.
    """
    return part_name.lstrip("/").lower()


def _check_content_types(report: RelationshipGraphReport,
                         indexed: Sequence[str],
                         source: Optional[bytes]) -> None:
    """Does `[Content_Types].xml` agree with the parts the package contains?

    Both directions. A missing or unparseable index SUPPRESSES both rather than
    reporting every part in the package as untyped — the same rule
    `_find_unreferenced` follows when `_rels/.rels` is absent, and for the same
    reason.
    """
    if source is None:
        if report.parts:
            report.content_types_status = "missing"
        return
    try:
        root = ET.fromstring(source)
    except ET.ParseError:
        report.content_types_status = "unreadable"
        return

    report.content_types_status = "ok"
    defaults = {(d.get("Extension") or "").lower()
                for d in root.findall(_DEFAULT_TAG)}
    defaults.discard("")
    overrides = {_normalise_part_name(o.get("PartName") or ""): (o.get("PartName") or "")
                 for o in root.findall(_OVERRIDE_TAG)}
    overrides.pop("", None)
    report.declared_content_type_extensions = sorted(defaults)
    report.declared_content_type_parts = sorted(overrides.values())

    present = {name.lower() for name in indexed}
    report.content_types_without_part = sorted(
        original for key, original in overrides.items() if key not in present)

    # Ghosts are excluded: no writer declared a part it does not index, and
    # PART_ABSENT_FROM_CENTRAL_DIRECTORY already says the stronger thing. Same
    # rule as `_find_unreferenced`.
    ghosts = {p.lower() for p in report.parts_absent_from_central_directory}
    report.parts_without_content_type = sorted({
        name for name in indexed
        # `[Content_Types].xml` types the package and is never typed itself.
        if name != CONTENT_TYPES_PART
        # A directory entry is not a part. None of the three writers emits one;
        # a repackaged file can.
        and not name.endswith("/")
        and name.lower() not in ghosts
        and name.lower() not in overrides
        and _extension_of(name) not in defaults
    })


def _find_rid_gaps(report: RelationshipGraphReport,
                   rels_sources: Dict[str, bytes]) -> None:
    """Holes in each .rels file's `rId<N>` sequence.

    Compared against the full range 1..max, NOT against the previous Id in
    document order: MEASURED, python-docx writes rId3..rId8 before rId1, so an
    order-sensitive check reports five gaps in a clean document.
    """
    ids_by_part: Dict[str, List[int]] = {}
    for rel in report.relationships:
        match = _RID_RE.match(rel.rel_id)
        if match:
            ids_by_part.setdefault(rel.rels_part, []).append(int(match.group(1)))

    for rels_part in sorted(ids_by_part):
        present = set(ids_by_part[rels_part])
        highest = max(present)
        missing = sorted(set(range(1, highest + 1)) - present)
        if missing:
            report.rid_gaps.append(RidGap(rels_part=rels_part,
                                          missing_ids=missing,
                                          highest_id=highest))


def _raise_flags(report: RelationshipGraphReport) -> None:
    """Translate findings into flag strings, in a fixed order."""
    raised = set()
    if report.parts_absent_from_central_directory:
        raised.add("PART_ABSENT_FROM_CENTRAL_DIRECTORY")
    if report.duplicate_part_names:
        raised.add("DUPLICATE_PART_NAME")
    if ROOT_RELS_PART not in {r.rels_part for r in report.relationships} \
            and ROOT_RELS_PART not in report.unreadable_rels_parts:
        if report.parts:
            raised.add("PACKAGE_RELATIONSHIPS_MISSING")
    if report.content_types_status == "missing":
        raised.add("CONTENT_TYPES_PART_MISSING")
    if report.content_types_status == "unreadable":
        raised.add("CONTENT_TYPES_PART_UNREADABLE")
    if report.content_types_without_part:
        raised.add("CONTENT_TYPE_WITHOUT_PART")
    if report.parts_without_content_type:
        raised.add("UNDECLARED_PART_CONTENT_TYPE")
    if report.main_part_unreadable_reason:
        raised.add("MAIN_PART_UNREADABLE")
    if report.orphaned_targets:
        raised.add("ORPHANED_RELATIONSHIP_TARGET")
    if report.unreferenced_parts:
        raised.add("UNREFERENCED_PART")
    if report.rid_gaps:
        raised.add("RID_NUMBERING_GAP")
    report.flags = [f for f in _FLAG_ORDER if f in raised]


# ─────────────────────────────────────────────────────────────────────────────
# The raw-bytes half: parts the central directory has forgotten
# ─────────────────────────────────────────────────────────────────────────────

def _ghost_parts(raw: bytes, indexed: Sequence[str]) -> Tuple[List[str], bool]:
    """Names in the payload area's local headers but not in the central directory.

    Returns (ghost names, scan_complete). Compared as a MULTISET so that a name
    with two local headers and one central directory record is caught, not
    cancelled out by the one record that exists.
    """
    local, complete = _scan_local_headers(raw)
    if not complete:
        return [], False

    remaining = list(indexed)
    ghosts: List[str] = []
    for name in local:
        if name in remaining:
            remaining.remove(name)
        else:
            ghosts.append(name)
    return ghosts, True


def _scan_local_headers(raw: bytes) -> Tuple[List[str], bool]:
    """Walk the payload area header by header, stepping over each payload.

    Sequential rather than a search for `PK\\x03\\x04`: those four bytes occur
    inside compressed data often enough that scanning for them invents parts. The
    walk starts at offset 0 — where the first local header must be — and advances
    by the size each header declares, so every header it reports is one the file's
    own structure led it to.

    Returns (names, complete). `complete` is False when the walk hits a header it
    cannot step over — a streaming data descriptor (flag bit 3 defers the sizes to
    after the payload) or ZIP64. In that case the caller reports NOTHING rather
    than a partial list, because a truncated scan would name real parts as ghosts.
    """
    names: List[str] = []
    offset = 0
    total = len(raw)

    for _ in range(_MAX_LOCAL_HEADERS):
        if raw[offset:offset + 4] != b"PK\x03\x04":
            # The payload area has ended. Reaching the central directory is the
            # normal, complete termination.
            return names, raw[offset:offset + 4] == b"PK\x01\x02"
        if offset + 30 > total:
            return names, False

        flags, _method = struct.unpack("<HH", raw[offset + 6:offset + 10])
        compressed_size, = struct.unpack("<I", raw[offset + 18:offset + 22])
        name_len, extra_len = struct.unpack("<HH", raw[offset + 26:offset + 30])

        if flags & 0x08 and compressed_size == 0:
            return names, False         # size deferred to a data descriptor
        if compressed_size == 0xFFFFFFFF:
            return names, False         # ZIP64; not met in an OOXML package yet

        name_at = offset + 30
        try:
            names.append(raw[name_at:name_at + name_len]
                         .decode("utf-8" if flags & 0x800 else "cp437"))
        except UnicodeDecodeError:
            return names, False

        offset = name_at + name_len + extra_len + compressed_size
        if offset > total:
            return names, False

    return names, False
