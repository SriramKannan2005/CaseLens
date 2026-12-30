"""
incremental_update_chain.py — Phase 20, module 1. A PDF's revision history.
===========================================================================
Reads what a PDF USED to say. Every other signal in document_pipeline reads the
file's current state; this one reads the states it passed through, because a
document's edit history is where tampering leaves its structural fingerprint.

WHY RAW BYTES AND NO PDF LIBRARY
--------------------------------
A PDF is append-only. Saving incrementally writes new object bodies at the end
of the file, then a new cross-reference section, then a trailer whose `/Prev`
holds the BYTE OFFSET of the previous cross-reference section. The history is a
linked list embedded in file offsets — it is not a structure any reader hands
back, it is the file's layout.

Every high-level reader resolves that chain into one flattened object map and
keeps only the newest generation of each object. MEASURED on the three-revision
fixture in tests/pdf_fixtures.py: the raw bytes contain three separate writes of
the page content stream, at offsets 780, 1401 and 1657; `pypdf`'s `reader.xref`
knows exactly one — 1657. Two thirds of the history is gone, and gone silently,
because the file still opens and still renders. That flattening IS the signal
this module exists to read, so this module reads bytes.

pypdf is a dependency of modules 2-4 of this phase, where the resolved final
view is the correct thing to want. It is deliberately not used here.
tests/test_incremental_update_chain.py::TestPypdfCannotAnswerThis pins the
differential as an executable claim, so if pypdf ever grows a revision API this
justification fails loudly rather than quietly ageing.

WHAT IT REPORTS, AND WHAT IT REFUSES TO
---------------------------------------
Findings, not a verdict. How much a post-signature revision is worth against a
metadata inconsistency is severity_max's arithmetic, in a later phase, and
`TestNoVerdictLeaks` fails if a verdict-shaped key appears anywhere in the
output. The three findings, strongest first:

  update_after_signature      Bytes were appended after a `/Type /Sig` object
                              existed. The single strongest structural tamper
                              indicator in the format: whatever the signature
                              attests to, it does not attest to the file you
                              are holding. Corroborated independently by
                              `/ByteRange`, which states how far the signature
                              actually reaches.
  redaction_overlay_revisions A revision that adds an annotation and touches no
                              content stream — something was drawn ON TOP of
                              the page while the words underneath stayed in the
                              file. This is how redactions leak.
  incremental_update_count    How many times the file was saved after the
                              first. Not suspicious by itself; ordinary editing
                              produces it. It is context for the other two.

`%%EOF` MARKERS ARE NOT REVISIONS
---------------------------------
`%%EOF` is five ordinary bytes and can appear inside a compressed stream or a
piece of embedded text. Counting markers is not parsing a history — an appended
blob with no resolvable `/Prev` is not a revision, and a marker inside image data
is not one either. The chain here is walked through `startxref` -> `/Prev` byte
offsets, and `eof_marker_count` is reported ALONGSIDE it as a separate raw
measurement. The two agree on well-formed files, which is exactly why conflating
them survives testing until it meets a file where they do not.

HYBRID-REFERENCE FILES, AND WHO ACTUALLY WRITES THEM
----------------------------------------------------
This header used to call `/XRefStm` in a classic trailer "Acrobat's way of
staying readable to PDF 1.4 viewers", and to record that no fixture covered it.
Both were corrected by measurement (docs/HYBRID_XREF_PROBE.md): across 174 real
PDFs, 33 were hybrid-reference and ALL 33 were exported by Microsoft Word or
PowerPoint. NONE came from Acrobat. Hybrid is not an exotic Acrobat artefact —
it is what the most common office toolchain in existence emits by default, and
a fixture is now producible headlessly through Word COM.

The layout ends a single save with an EMPTY classic xref whose trailer carries
`/Prev` and `/XRefStm`, both pointing backward. That section is a real xref
section by the grammar and is NOT a revision; `_mark_hybrid_stubs` rejects it on
shape, and the offsets it rejects are published in
`hybrid_compatibility_sections` so the exclusion is visible. Before that rule,
`incremental_update_count` read 1 on 33/33 untouched Word and PowerPoint files —
a false claim about the save history of ordinary documents.

THE `/XRefStm` IS READ, AND WHY THAT WAS A CORRECTNESS BUG
----------------------------------------------------------
A hybrid file's classic table does not OMIT the compressed objects. It lists
them as FREE, so a 1.4 reader sees them absent rather than dangling. Reading
only the table therefore did not under-report — it reported a DELETION.
MEASURED over 186 files (174 real-world plus the Office and library fixtures):
40,209 objects were claimed freed, 40,181 of them phantoms; the worst single
file claimed 11,948 deletions from a document nothing had been deleted from.
Now 28 remain and every one is a real free entry.

`_merge_xref_streams` folds each `/XRefStm`'s entries into the section whose
write it indexes, and `_object_stream_bodies` unpacks the `/ObjStm` containers
so the objects inside get roles like any other. Same sweep: objects carrying a
role went from 59,715 to 139,838. Revision counting is untouched by both —
`incremental_update_count` moved on 0 of the 186.

KNOWN LIMITS, stated rather than discovered later:
  - `objects_freed` IS NOT A FINDING AND HAS NO CONSUMER, deliberately. After
    the `/XRefStm` merge above it fell from 40,209 values to 28, and all 28 were
    free-list entries in a FIRST revision, which cannot be deletions; excluding
    those leaves ZERO across 187 real files. A flag needs a measured population
    and this one has none, so the field is reported accurately and read by
    nothing. tests/test_incremental_update_chain.py::
    TestAFreeEntryInTheFirstRevisionIsNotADeletion::test_the_field_stays_unwired
    fails if that changes without the argument being remade.
  - Objects inside object streams are attributed to the revision that wrote the
    CONTAINING stream. That is where the bytes actually changed, so it is the
    right answer, but it means two objects packed into one container are always
    dated together even if a writer could have added them at different times.
  - `_object_offsets` resolves a container's position with newest-generation-
    wins flattening. That is the one place this module flattens, it is used
    ONLY to find a container, and nothing about the revision history depends
    on it.
  - Role classification reads raw object bodies with regex. It is a
    classifier for a heuristic, not a PDF object parser, and it says "other"
    when unsure rather than guessing.
  - NOT COVERED BY A SUITE FIXTURE: a tampering object packed inside an
    `/ObjStm` in an APPENDED revision. Measured with real MuPDF output, a
    black-filled `/Square` annotation living only inside a container went from
    invisible (no role, no subtype, no black fill) to fully classified — but
    MuPDF packs only on a full save, never on an incremental one, and Word
    exports comments as page content rather than annotations, so no available
    real writer produces that combination. See docs/HYBRID_XREF_PROBE.md.
"""

import os
import re
import zlib
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Annotation subtypes that can paint an opaque region over existing page
# content. `/Redact` is the honest one; the others are what people reach for
# when they mean to redact and do not know the difference.
REDACTION_ADJACENT_SUBTYPES = frozenset({
    "/Square", "/Redact", "/Stamp", "/FreeText", "/Ink", "/Polygon",
})

_MAX_CHAIN_DEPTH = 512          # a file is hostile long before this
_MAX_OBJSTM_OBJECTS = 65536     # /N past this is a claim, not a container
_TRAILER_WINDOW = 4096          # bytes of trailer dictionary worth scanning


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SignatureRecord:
    """A `/Type /Sig` dictionary, located in the revision that wrote it.

    Structural only. Whether the signature VERIFIES is signature_validator.py's
    question and needs certificates this module never loads; whether the file
    changed after it was written is answerable from offsets alone.
    """
    obj_num: int
    revision_index: int
    offset: int
    subfilter: Optional[str] = None
    byte_range: Optional[List[int]] = None
    covers_whole_file: bool = False


@dataclass
class Revision:
    """One incremental save: the bytes it added and the objects it touched."""
    index: int                      # 1-based, oldest first
    start_offset: int
    end_offset: int
    xref_offset: int
    xref_type: str                  # "table" | "stream"
    has_prev: bool
    objects_added: List[int] = field(default_factory=list)
    objects_modified: List[int] = field(default_factory=list)
    objects_freed: List[int] = field(default_factory=list)
    # {object number -> the /ObjStm object holding its body}. These objects have
    # no `N 0 obj` header anywhere in the file; the container is where their
    # bytes actually changed, which is why they belong to this revision.
    objects_in_object_streams: Dict[int, int] = field(default_factory=dict)
    object_roles: Dict[int, str] = field(default_factory=dict)
    annotation_subtypes: List[str] = field(default_factory=list)
    black_fill_annotations: List[int] = field(default_factory=list)
    redaction_overlay: bool = False

    @property
    def byte_length(self) -> int:
        return self.end_offset - self.start_offset


@dataclass
class IncrementalUpdateReport:
    """Everything module 1 has to say about one PDF. No verdict."""
    path: str
    file_size: int
    pdf_version: Optional[str] = None
    revisions: List[Revision] = field(default_factory=list)
    eof_marker_count: int = 0
    signatures: List[SignatureRecord] = field(default_factory=list)
    update_after_signature: bool = False
    revisions_after_signature: List[int] = field(default_factory=list)
    bytes_after_signed_range: Optional[int] = None
    redaction_overlay_revisions: List[int] = field(default_factory=list)
    # Byte offsets of the xref sections excluded from the revision count as
    # hybrid-compatibility stubs. Reported rather than dropped in silence: this
    # is the module declining to call something a revision, and a reader
    # comparing `eof_marker_count` against `incremental_update_count` needs to
    # see where the difference went. Non-empty means the file is hybrid-
    # reference — a fact about it, not a finding against it.
    hybrid_compatibility_sections: List[int] = field(default_factory=list)
    parse_errors: List[str] = field(default_factory=list)
    # WHY THIS EXISTS SEPARATELY FROM `parse_errors` AND `is_parseable`.
    # Both of those were already correct and both were invisible: nothing
    # downstream read either, so a file this module had never meaningfully
    # evaluated still reported `incremental_update_count: 0` and the aggregator
    # filed it as a module that ran and found nothing. This field is the one the
    # aggregator reads, and it is a STRING because "did not get to answer" is
    # only useful with the reason attached.
    #
    # It is also broader than `is_parseable`. A chain can walk — a real xref, a
    # real trailer, one revision built — and still locate no object at all, at
    # which point counting revisions within it means nothing. `is_parseable`
    # answers "did the walk succeed"; this answers "was there anything to walk
    # through", and the second is the question a count of zero depends on.
    unevaluable_reason: Optional[str] = None

    @property
    def incremental_update_count(self) -> int:
        """Saves AFTER the first. A file saved once has been updated zero
        times; reporting 1 there would flag every untouched PDF in the world."""
        return max(0, len(self.revisions) - 1)

    @property
    def is_parseable(self) -> bool:
        return bool(self.revisions)

    @property
    def structure_evaluable(self) -> bool:
        """Was there enough of a PDF here for `incremental_update_count` to be a
        claim rather than a shrug?

        False means this module never meaningfully evaluated the file, and a
        count of 0 from it says nothing about the document. It is NOT a finding
        about the document — see `unevaluable_reason` for why that distinction
        is kept sharp.
        """
        return self.unevaluable_reason is None

    def to_dict(self) -> Dict[str, Any]:
        """JSON-safe. The derived properties are materialised here because a
        consumer reading the serialised form cannot call a property."""
        d = asdict(self)
        d["incremental_update_count"] = self.incremental_update_count
        d["is_parseable"] = self.is_parseable
        d["structure_evaluable"] = self.structure_evaluable
        return d


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def analyze_incremental_updates(path: str) -> IncrementalUpdateReport:
    """Reconstruct a PDF's revision chain from its raw bytes.

    Never raises on a bad file. A PDF that will not parse is itself a finding,
    and a forensic tool that dies on hostile input tells the user nothing about
    the hostile input. Failures land in `parse_errors` and `is_parseable`.
    """
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        return IncrementalUpdateReport(
            path=path, file_size=0, parse_errors=["unreadable: %s" % e],
            unevaluable_reason="the file could not be read: %s" % e)

    report = IncrementalUpdateReport(path=path, file_size=len(data))
    report.eof_marker_count = len(re.findall(rb"%%EOF", data))

    version = _pdf_version(data)
    if version is None:
        report.parse_errors.append("no %PDF- header in the first 1024 bytes")
        report.unevaluable_reason = (
            "no %PDF- header in the first 1024 bytes, so this is not a PDF to "
            "count revisions in")
        return report
    report.pdf_version = version

    sections, chain_errors = _walk_chain(data)
    report.parse_errors.extend(chain_errors)
    if not sections:
        report.unevaluable_reason = (
            "no revision could be established: %s"
            % ("; ".join(chain_errors) or "the cross-reference chain is absent"))
        return report

    report.hybrid_compatibility_sections = [s.offset for s in sections
                                            if s.is_hybrid_stub]
    report.revisions = _build_revisions(data, sections)
    report.unevaluable_reason = _unevaluable_reason(data, sections)
    _classify_objects(data, report.revisions, _object_offsets(sections))
    _find_signatures(data, report)
    _flag_redaction_overlays(report)
    return report


# ─────────────────────────────────────────────────────────────────────────────
# Header
# ─────────────────────────────────────────────────────────────────────────────

def _unevaluable_reason(data: bytes, sections: List["_Section"]) -> Optional[str]:
    """None if the chain locates at least one object; otherwise why it does not.

    THE FOURTH REQUIREMENT, and the only new one. Requirements 1-3 — a %PDF-
    header, a resolvable `startxref`, and a parseable section at that offset —
    were already enforced above and already produced parse_errors. This is the
    case they miss: a chain that WALKS and arrives nowhere. A hand-built file
    with a real `xref` table declaring only the free head entry, or one whose
    in-use entries all address bytes past the end of the file, parses cleanly
    here and yields one revision containing nothing. Counting incremental updates
    inside it is arithmetic over an empty set.

    WHAT COUNTS AS LOCATING AN OBJECT, and why it is not simply "offset < len":

      "n"       an in-use object at a byte offset. Locatable if that offset is
                actually inside the file.
      "objstm"  an object living inside a compressed object stream. Its second
                field is the CONTAINING STREAM'S OBJECT NUMBER, NOT A BYTE
                OFFSET — range-checking it as one would reject every PDF 1.5+
                file that uses object streams, which is most modern PDFs. It is
                counted as locatable without an offset check, which is correct:
                the entry does address something, just indirectly.
      "f"       a free entry addresses nothing by definition and never counts.

    ONE LOCATABLE OBJECT ANYWHERE IN THE CHAIN IS ENOUGH. The test is over every
    section, not per revision, deliberately: an incremental update that only
    FREES objects is legal and has no in-use entries of its own, and judging it
    alone would call a legitimate revision unevaluable.

    /Root IS NOT CHECKED HERE. The document catalog belongs to the module that
    reads the catalog; this one counts revisions and needs no catalog to do it.
    A real PDF whose trailer has lost its /Root still has locatable objects and
    stays evaluable, still reporting its true revision count.
    """
    for section in sections:
        for entry in section.entries:
            if entry.kind == "objstm":
                return None
            if entry.kind == "n" and 0 < entry.offset < len(data):
                return None
    return ("the cross-reference chain resolves but locates no object inside "
            "the file, so there is no revision content to count updates within")


def _pdf_version(data: bytes) -> Optional[str]:
    m = re.search(rb"%PDF-(\d+\.\d+)", data[:1024])
    return m.group(1).decode("ascii") if m else None


# ─────────────────────────────────────────────────────────────────────────────
# Walking the chain
# ─────────────────────────────────────────────────────────────────────────────

class _XrefError(Exception):
    pass


@dataclass
class _Entry:
    obj_num: int
    kind: str          # "n" in use | "f" free | "objstm" inside an object stream
    offset: int        # byte offset for "n"; containing stream objnum for "objstm"


@dataclass
class _Section:
    offset: int
    kind: str          # "table" | "stream"
    entries: List[_Entry]
    prev: Optional[int]
    # The next three exist only so `_mark_hybrid_stubs` can ask its
    # question without re-reading the bytes. `declared_entries` is what the
    # SUBSECTION HEADERS promised, kept separate from `len(entries)` because
    # "the section said it holds nothing" and "nothing was parsed out of it" are
    # different claims, and the stub rule requires both.
    subsection_count: int = 0
    declared_entries: int = 0
    xref_stm: Optional[int] = None
    # Set by `_walk_chain`, not by the parsers: the test needs the other
    # sections for context and a parser only ever sees one.
    is_hybrid_stub: bool = False
    # Where this section's entries were topped up from, and by how many. Set on
    # the MERGE TARGET, which for a stub is the table its /Prev names.
    xref_stm_offset: Optional[int] = None
    xref_stm_entries_merged: int = 0


def _walk_chain(data: bytes) -> Tuple[List[_Section], List[str]]:
    """Follow `startxref` -> `/Prev` and return sections OLDEST FIRST.

    The visited set is not defensive tidiness: `/Prev` is an attacker-controlled
    integer, and a file whose newest trailer points at its own xref offset would
    otherwise spin forever inside a tool being pointed at untrusted documents.
    """
    errors: List[str] = []
    start = _last_startxref(data)
    if start is None:
        errors.append("no resolvable startxref — file truncated or not a PDF")
        return [], errors

    sections: List[_Section] = []
    seen = set()
    offset: Optional[int] = start
    while offset is not None:
        if offset in seen:
            errors.append("cyclic /Prev chain at offset %d — stopped" % offset)
            break
        if len(sections) >= _MAX_CHAIN_DEPTH:
            errors.append("chain deeper than %d revisions — stopped"
                          % _MAX_CHAIN_DEPTH)
            break
        seen.add(offset)
        try:
            section = _parse_section(data, offset)
        except _XrefError as e:
            errors.append("xref at offset %d: %s" % (offset, e))
            break
        sections.append(section)
        offset = section.prev

    sections.sort(key=lambda s: s.offset)
    _mark_hybrid_stubs(sections)
    _merge_xref_streams(data, sections, errors)
    return sections, errors


def _merge_xref_streams(data: bytes, sections: List[_Section],
                        errors: List[str]) -> None:
    """Fold each `/XRefStm`'s entries into the section whose write it indexes.

    WHY THIS IS NOT OPTIONAL, and why it is a CORRECTNESS fix rather than extra
    coverage. In a hybrid-reference file the classic table does not omit the
    compressed objects — it lists them as FREE, so that a PDF 1.4 reader which
    cannot decode a cross-reference stream sees them as absent instead of
    dangling. Reading only the table therefore does not under-report; it reports
    a DELETION. MEASURED across the 39 hybrid files available (33 real-world
    plus the Office fixtures): every one was affected, 40,157 objects were
    claimed freed across the population, and the worst single file claimed
    11,948 deletions in a document nobody had deleted anything from.

    RUNS AFTER `_mark_hybrid_stubs`, AND MERGES INTO A DIFFERENT SECTION. The
    section carrying `/XRefStm` is usually the empty stub itself, and merging
    entries into it would give it entries and stop it being recognised as a
    stub — undoing the revision-count fix. It is also the wrong home: the stub,
    the table its `/Prev` names, and the stream all belong to ONE save, and the
    table is where that save's objects already live. So:

        stub                      -> merge into the section at its /Prev
        any other table + XRefStm -> merge into itself

    Neither path touches `is_hybrid_stub`, and the stub keeps its empty entry
    list.

    MERGE POLICY, derived from measurement rather than chosen. Across all 39
    files there were ZERO offset disagreements: wherever the table and the
    stream both call an object in-use they name the same byte. So the stream is
    purely additive and the only rule needed is "a free entry the stream says is
    live loses". A conflict policy for a case that does not occur would be
    untested code deciding forensic questions.
    """
    by_offset = {s.offset: s for s in sections}
    for section in sections:
        if section.xref_stm is None:
            continue
        target = by_offset.get(section.prev) if section.is_hybrid_stub \
            else section
        if target is None:
            errors.append(
                "/XRefStm at offset %d belongs to a section this walk never "
                "read" % section.xref_stm)
            continue
        try:
            stream = _parse_section(data, section.xref_stm)
        except _XrefError as e:
            errors.append("/XRefStm at offset %d: %s" % (section.xref_stm, e))
            continue
        if stream.kind != "stream":
            errors.append("/XRefStm at offset %d is not a cross-reference "
                          "stream" % section.xref_stm)
            continue

        merged = {e.obj_num: e for e in target.entries}
        added = 0
        for entry in stream.entries:
            existing = merged.get(entry.obj_num)
            if existing is None or (existing.kind == "f" and entry.kind != "f"):
                merged[entry.obj_num] = entry
                added += 1
        target.entries = [merged[n] for n in sorted(merged)]
        target.xref_stm_offset = section.xref_stm
        target.xref_stm_entries_merged = added


def _mark_hybrid_stubs(sections: List[_Section]) -> None:
    """Flag the sections that are a compatibility artefact, not a save.

    THE BUG THIS EXISTS FOR, measured across 174 real PDFs (see
    docs/HYBRID_XREF_PROBE.md): 33 of them were hybrid-reference files, and ALL
    33 reported `incremental_update_count == 1` while having been written
    exactly once. Every one came from Word or PowerPoint. That is a false claim
    about the save history of the single most common provenance this tool meets.

    Word's hybrid tail IS a real xref section by the byte-level grammar — a real
    `xref` keyword, a real trailer, a real `startxref`, a real `%%EOF` — which is
    why counting sections found it. What it is not is a revision. Verbatim, from
    a Word export:

        xref\\r\\n0 0\\r\\ntrailer\\r\\n<</Size 34/Root 1 0 R/Info 26 0 R
        /ID[<...><...>] /Prev 97158/XRefStm 96839>>\\r\\nstartxref\\r\\n97995\\r\\n%%EOF

    THREE CONDITIONS, ALL REQUIRED. Any two of them alone is a rule that either
    still fires on the stub or suppresses something real:

      1. a classic table whose subsections declare ZERO entries and out of which
         zero entries were parsed. Both halves: `0 0` is the promise and an empty
         `entries` is the delivery, and a section that promised entries but
         yielded none is a parse problem, not a stub. `subsection_count > 0`
         keeps a header-less malformed `xref`/`trailer` out of this branch —
         that file has a different problem and should not be silently absorbed.
      2. `/XRefStm` PRESENT. This is what makes the section a hybrid
         compatibility layer at all, and it is the condition that stops the rule
         being too broad: a genuine "touch" save that appends an empty xref and
         a `/Prev` is a real revision, and without this clause it would be
         swallowed.
      3. `/Prev` AND `/XRefStm` both point BACKWARD, into bytes an earlier
         section in this same chain already accounts for. `/Prev` must land
         exactly on a section already walked. A forward or dangling pointer is
         not this artefact and is left alone to be reported as what it is.

    Deliberately NOT part of the rule: byte length, position in the chain, or
    anything about the producer. A size threshold would be a guess, and matching
    on `/Producer` would make the parser trust a string an editor is free to
    write. The shape is the evidence.
    """
    section_offsets = {s.offset for s in sections}
    for section in sections:
        if section.kind != "table":
            continue
        if not (section.subsection_count > 0
                and section.declared_entries == 0
                and not section.entries):
            continue
        if section.xref_stm is None or section.prev is None:
            continue
        if section.xref_stm >= section.offset or section.prev >= section.offset:
            continue
        if section.prev not in section_offsets:
            continue
        section.is_hybrid_stub = True


def _last_startxref(data: bytes) -> Optional[int]:
    idx = data.rfind(b"startxref")
    if idx < 0:
        return None
    m = re.match(rb"startxref\s+(\d+)", data[idx:idx + 64])
    if not m:
        return None
    offset = int(m.group(1))
    return offset if 0 <= offset < len(data) else None


def _parse_section(data: bytes, offset: int) -> _Section:
    if offset < 0 or offset >= len(data):
        raise _XrefError("offset outside the file")
    if re.compile(rb"\s*xref\b").match(data, offset):
        return _parse_xref_table(data, offset)
    return _parse_xref_stream(data, offset)


# -- classic table ------------------------------------------------------------

_SUBSECTION_RE = re.compile(rb"\s*(\d+)\s+(\d+)\b")
_ENTRY_RE = re.compile(rb"\s*(\d{10})\s(\d{5})\s([nf])")
_TRAILER_RE = re.compile(rb"\s*trailer\b")


def _parse_xref_table(data: bytes, offset: int) -> _Section:
    """`xref` / subsections of fixed-width entries / `trailer`.

    Entries are exactly 20 bytes by specification, which is what makes the
    fixed-width `_ENTRY_RE` safe: a sloppier pattern would happily read a
    subsection header as an entry and shift the whole table by one object.
    """
    pos = re.compile(rb"\s*xref\b").match(data, offset).end()
    entries: List[_Entry] = []
    subsection_count = 0
    declared_entries = 0

    while True:
        t = _TRAILER_RE.match(data, pos)
        if t:
            pos = t.end()
            break
        sub = _SUBSECTION_RE.match(data, pos)
        if not sub:
            raise _XrefError("expected a subsection header or `trailer`")
        first, count = int(sub.group(1)), int(sub.group(2))
        subsection_count += 1
        declared_entries += count
        pos = sub.end()
        for i in range(count):
            m = _ENTRY_RE.match(data, pos)
            if not m:
                raise _XrefError("malformed entry in subsection %d %d"
                                 % (first, count))
            entries.append(_Entry(obj_num=first + i,
                                  kind=m.group(3).decode("ascii"),
                                  offset=int(m.group(1))))
            pos = m.end()

    # Bound the trailer at its own `startxref`, which always follows it. A fixed
    # window instead of this boundary reads PAST the trailer on a small file and
    # finds the NEXT revision's /Prev — so revision 1 reports a predecessor it
    # does not have. Invisible on a multi-megabyte PDF, which is why the bound
    # is structural rather than a larger constant.
    limit = data.find(b"startxref", pos)
    if limit < 0:
        limit = pos + _TRAILER_WINDOW
    trailer = data[pos:min(limit, pos + _TRAILER_WINDOW)]
    prev_m = re.search(rb"/Prev\s+(\d+)", trailer)
    stm_m = re.search(rb"/XRefStm\s+(\d+)", trailer)
    return _Section(offset=offset, kind="table", entries=entries,
                    prev=int(prev_m.group(1)) if prev_m else None,
                    subsection_count=subsection_count,
                    declared_entries=declared_entries,
                    xref_stm=int(stm_m.group(1)) if stm_m else None)


# -- PDF 1.5+ cross-reference stream -----------------------------------------

def _parse_xref_stream(data: bytes, offset: int) -> _Section:
    """A `/Type /XRef` object whose decoded payload IS the table.

    Three things have to go right and each fails differently: locating the
    object's dictionary, decoding the stream (usually Flate, usually with a PNG
    predictor applied first), and slicing fixed-width fields per `/W`.
    """
    m = re.compile(rb"\s*(\d+)\s+(\d+)\s+obj\b").match(data, offset)
    if not m:
        raise _XrefError("neither an `xref` table nor an object header")

    stream_kw = data.find(b"stream", m.end())
    if stream_kw < 0:
        raise _XrefError("/Type /XRef object has no stream")
    header = data[m.end():stream_kw]
    if not re.search(rb"/Type\s*/XRef\b", header):
        raise _XrefError("object at this offset is not /Type /XRef")

    payload = _stream_payload(data, header, stream_kw)
    payload = _decode_stream(payload, header)

    widths = _int_array(header, rb"/W")
    if len(widths) < 3:
        raise _XrefError("/W is missing or too short")
    index = _int_array(header, rb"/Index")
    if not index:
        size_m = re.search(rb"/Size\s+(\d+)", header)
        index = [0, int(size_m.group(1))] if size_m else []
    if not index:
        raise _XrefError("neither /Index nor /Size present")

    entries = _decode_xref_stream_entries(payload, widths, index)
    prev_m = re.search(rb"/Prev\s+(\d+)", header)
    # `/Index` is this format's subsection header: [first count first count ...].
    # Recorded for shape parity with the table path only — a cross-reference
    # STREAM is never a hybrid-compatibility stub (the stub exists so that a PDF
    # 1.4 reader, which cannot decode a stream, still finds a table), and
    # `_mark_hybrid_stubs` refuses streams outright.
    return _Section(offset=offset, kind="stream", entries=entries,
                    prev=int(prev_m.group(1)) if prev_m else None,
                    subsection_count=len(index) // 2,
                    declared_entries=sum(index[1::2]),
                    xref_stm=None)


def _stream_payload(data: bytes, header: bytes, stream_kw: int) -> bytes:
    body = stream_kw + len(b"stream")
    if data[body:body + 2] == b"\r\n":
        body += 2
    elif data[body:body + 1] in (b"\n", b"\r"):
        body += 1
    length_m = re.search(rb"/Length\s+(\d+)", header)
    if length_m:
        return data[body:body + int(length_m.group(1))]
    end = data.find(b"endstream", body)
    if end < 0:
        raise _XrefError("stream has neither /Length nor endstream")
    return data[body:end]


def _decode_stream(payload: bytes, header: bytes) -> bytes:
    if b"/FlateDecode" in header:
        try:
            payload = zlib.decompress(payload)
        except zlib.error as e:
            raise _XrefError("FlateDecode failed: %s" % e)
    predictor = _first_int(header, rb"/Predictor\s+(\d+)") or 1
    if predictor >= 10:
        columns = _first_int(header, rb"/Columns\s+(\d+)") or 1
        payload = _undo_png_predictor(payload, columns)
    return payload


def _undo_png_predictor(data: bytes, columns: int) -> bytes:
    """Reverse PNG row filtering, which Acrobat and qpdf apply by default.

    Without this, a real-world PDF 1.5+ file decodes to plausible-looking
    garbage: the entries parse, the offsets are wrong, and every object is
    attributed to the wrong revision. Silent and total.
    """
    out = bytearray()
    prev = bytearray(columns)
    stride = columns + 1
    for start in range(0, len(data) - stride + 1, stride):
        tag = data[start]
        row = bytearray(data[start + 1:start + stride])
        if tag == 0:
            pass
        elif tag == 1:                                  # Sub
            for i in range(1, columns):
                row[i] = (row[i] + row[i - 1]) & 0xFF
        elif tag == 2:                                  # Up
            for i in range(columns):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif tag == 3:                                  # Average
            for i in range(columns):
                left = row[i - 1] if i else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif tag == 4:                                  # Paeth
            for i in range(columns):
                a = row[i - 1] if i else 0
                b = prev[i]
                c = prev[i - 1] if i else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pred) & 0xFF
        else:
            raise _XrefError("unknown PNG predictor tag %d" % tag)
        out += row
        prev = row
    return bytes(out)


def _decode_xref_stream_entries(payload: bytes, widths: Sequence[int],
                                index: Sequence[int]) -> List[_Entry]:
    w1, w2, w3 = widths[0], widths[1], widths[2]
    size = w1 + w2 + w3
    if size == 0:
        raise _XrefError("/W sums to zero")

    entries: List[_Entry] = []
    pos = 0
    for i in range(0, len(index) - 1, 2):
        first, count = index[i], index[i + 1]
        for n in range(count):
            if pos + size > len(payload):
                raise _XrefError("payload shorter than /Index declares")
            chunk = payload[pos:pos + size]
            pos += size
            # A zero-width field means "use the default": type 1, generation 0.
            f1 = int.from_bytes(chunk[:w1], "big") if w1 else 1
            f2 = int.from_bytes(chunk[w1:w1 + w2], "big") if w2 else 0
            obj_num = first + n
            if f1 == 0:
                entries.append(_Entry(obj_num, "f", 0))
            elif f1 == 1:
                entries.append(_Entry(obj_num, "n", f2))
            else:
                entries.append(_Entry(obj_num, "objstm", f2))
    return entries


def _int_array(header: bytes, key: bytes) -> List[int]:
    m = re.search(key + rb"\s*\[([^\]]*)\]", header)
    if not m:
        return []
    return [int(v) for v in re.findall(rb"\d+", m.group(1))]


def _first_int(header: bytes, pattern: bytes) -> Optional[int]:
    m = re.search(pattern, header)
    return int(m.group(1)) if m else None


# ─────────────────────────────────────────────────────────────────────────────
# Sections -> revisions
# ─────────────────────────────────────────────────────────────────────────────

def _build_revisions(data: bytes, sections: List[_Section]) -> List[Revision]:
    """Turn ordered xref sections into byte-ranged revisions.

    Object 0 is skipped everywhere: it is the free-list head, present in almost
    every table, and reporting it as a freed object would put a phantom deletion
    in the findings for every well-formed PDF.

    A hybrid-compatibility stub (see `_mark_hybrid_stubs`) yields NO revision.
    Its bytes are not dropped — they are folded into the revision that precedes
    it, because that is the write which produced them: Word emits the table, the
    object stream and this stub in one save. Discarding the range instead would
    leave a hole between two revisions' byte ranges, and the tiling of the file
    by revision is itself an asserted property.
    """
    revisions: List[Revision] = []
    seen_objects = set()
    cursor = 0

    for i, section in enumerate(sections):
        last = i == len(sections) - 1
        end = len(data) if last else _revision_end(data, section.offset)
        if section.is_hybrid_stub:
            if revisions:
                revisions[-1].end_offset = max(revisions[-1].end_offset, end)
            cursor = max(cursor, end)
            continue
        rev = Revision(index=len(revisions) + 1,
                       start_offset=cursor,
                       end_offset=max(end, cursor),
                       xref_offset=section.offset,
                       xref_type=section.kind,
                       has_prev=section.prev is not None)
        cursor = rev.end_offset

        for entry in section.entries:
            if entry.obj_num == 0:
                continue
            if entry.kind == "f":
                # A free entry in the FIRST revision is not a deletion. There is
                # no earlier state for the object to have been deleted from: it
                # is an unused object number on the free list of ISO 32000-1
                # §7.5.4, which object 0 heads and which every well-formed PDF
                # has. This is the same reasoning the `obj_num == 0` skip above
                # already applies, extended to the rest of that list.
                #
                # MEASURED, 187 files: every one of the 28 remaining freed
                # objects was in a first revision, and 27 of the 28 had no body
                # anywhere in their file — they never existed. One file's list
                # is the textbook linked chain, object 0 -> 7 -> 11 -> 0. Not
                # one of the 13 real-world multi-revision files freed anything
                # at all, so after this the field is empty across the corpus and
                # `objects_freed` finally means what its name says.
                #
                # `seen_objects` is still updated, unchanged. Whether a first-
                # revision free slot later written should read as "added" rather
                # than "modified" is a separate question, and a moot one here:
                # measured across the same 17 multi-revision files, a revision-1
                # free slot is written by a later revision in ZERO of them.
                if revisions:
                    rev.objects_freed.append(entry.obj_num)
                seen_objects.add(entry.obj_num)
                continue
            if entry.kind == "objstm":
                rev.objects_in_object_streams[entry.obj_num] = entry.offset
            if entry.obj_num in seen_objects:
                rev.objects_modified.append(entry.obj_num)
            else:
                rev.objects_added.append(entry.obj_num)
            seen_objects.add(entry.obj_num)

        revisions.append(rev)

    return revisions


def _object_offsets(sections: List[_Section]) -> Dict[int, int]:
    """{object number -> byte offset}, newest generation winning.

    Sections arrive oldest-first, so a later write simply overwrites an earlier
    one — the same "keep only the newest" resolution every PDF reader performs,
    used here for ONE narrow purpose: finding the /ObjStm container an entry
    names. It is deliberately not used for anything the revision history depends
    on, because flattening is exactly what this module exists not to do.
    """
    offsets: Dict[int, int] = {}
    for section in sections:
        for entry in section.entries:
            if entry.kind == "n":
                offsets[entry.obj_num] = entry.offset
    return offsets


def _revision_end(data: bytes, xref_offset: int) -> int:
    """First `%%EOF` at or after this revision's xref, plus its line ending.

    Scanning forward from the XREF OFFSET rather than from the previous
    boundary is what keeps a `%%EOF` embedded in page content from moving a
    revision boundary — that marker sits in the body, before the xref, so it is
    never the one found here.
    """
    idx = data.find(b"%%EOF", xref_offset)
    if idx < 0:
        return len(data)
    end = idx + len(b"%%EOF")
    if data[end:end + 2] == b"\r\n":
        return end + 2
    if data[end:end + 1] in (b"\n", b"\r"):
        return end + 1
    return end


# ─────────────────────────────────────────────────────────────────────────────
# What kind of object is this?
# ─────────────────────────────────────────────────────────────────────────────

def _classify_objects(data: bytes, revisions: List[Revision],
                      object_offsets: Optional[Dict[int, int]] = None) -> None:
    content_refs = _content_stream_refs(data)
    cache: Dict[int, Dict[int, bytes]] = {}
    for rev in revisions:
        window = data[rev.start_offset:rev.end_offset]
        base = rev.start_offset
        for m in re.finditer(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b", window):
            obj_num = int(m.group(1))
            if not (obj_num in rev.objects_added
                    or obj_num in rev.objects_modified):
                continue
            body = _object_body(data, base + m.end())
            _record_role(rev, obj_num, body, content_refs)

        # Objects with no `N 0 obj` header anywhere in the file, because their
        # bodies are packed inside an /ObjStm. The loop above cannot see them by
        # construction — it matches on a header they do not have.
        for obj_num, container in sorted(rev.objects_in_object_streams.items()):
            if obj_num in rev.object_roles:
                continue
            bodies = _object_stream_bodies(data, container, object_offsets or {},
                                           cache)
            body = bodies.get(obj_num)
            if body is not None:
                _record_role(rev, obj_num, body, content_refs)


def _record_role(rev: Revision, obj_num: int, body: bytes,
                 content_refs: set) -> None:
    role = _role_of(obj_num, body, content_refs)
    rev.object_roles[obj_num] = role
    if role == "annotation":
        subtype = _subtype_of(body)
        if subtype:
            rev.annotation_subtypes.append(subtype)
        if _has_black_fill(body):
            rev.black_fill_annotations.append(obj_num)


def _object_stream_bodies(data: bytes, container: int,
                          object_offsets: Dict[int, int],
                          cache: Dict[int, Dict[int, bytes]]
                          ) -> Dict[int, bytes]:
    """Unpack one `/Type /ObjStm` into {object number -> raw body}.

    The container is an ORDINARY uncompressed object, so its byte offset comes
    from the same cross-reference entries everything else here is read from —
    NOT from scanning the file for `N 0 obj`. A container number is reused
    across revisions in a multi-save file, and a scan cannot tell which
    generation it landed on.

    The layout, per ISO 32000-1 §7.5.7: `/N` pairs of "object number, offset
    relative to /First" in the leading section, then the bodies. MEASURED on the
    Word fixture, the pair table is NOT in numeric order — 19, 22, 23, 24, 25,
    18, 14, 15, 16, 17, 20 — so the i-th pair names the i-th body and the
    numbers cannot be assumed sorted. The last body runs to the end of the
    decoded payload; there is no terminator to look for.

    Failures return {} rather than raising. A container that will not decode is
    a fact about the file, and the objects it holds simply stay unclassified —
    which is where they were before this function existed.
    """
    if container in cache:
        return cache[container]
    cache[container] = {}

    offset = object_offsets.get(container)
    if offset is None or not 0 <= offset < len(data):
        return cache[container]
    m = re.compile(rb"\s*(\d+)\s+(\d+)\s+obj\b").match(data, offset)
    if not m or int(m.group(1)) != container:
        return cache[container]

    stream_kw = data.find(b"stream", m.end())
    if stream_kw < 0:
        return cache[container]
    header = data[m.end():stream_kw]
    if not re.search(rb"/Type\s*/ObjStm\b", header):
        return cache[container]

    n = _first_int(header, rb"/N\s+(\d+)")
    first = _first_int(header, rb"/First\s+(\d+)")
    if n is None or first is None or n <= 0 or n > _MAX_OBJSTM_OBJECTS:
        return cache[container]

    try:
        payload = _decode_stream(_stream_payload(data, header, stream_kw),
                                 header)
    except _XrefError:
        return cache[container]
    if not 0 < first <= len(payload):
        return cache[container]

    fields = payload[:first].split()
    if len(fields) < 2 * n:
        return cache[container]
    try:
        pairs = [(int(fields[2 * i]), int(fields[2 * i + 1]))
                 for i in range(n)]
    except ValueError:
        return cache[container]

    bodies: Dict[int, bytes] = {}
    for i, (obj_num, rel) in enumerate(pairs):
        start = first + rel
        end = first + pairs[i + 1][1] if i + 1 < len(pairs) else len(payload)
        if not 0 <= start <= end <= len(payload):
            continue
        bodies[obj_num] = payload[start:end]
    cache[container] = bodies
    return bodies


def _object_body(data: bytes, start: int) -> bytes:
    end = data.find(b"endobj", start)
    return data[start:end if end >= 0 else min(start + 8192, len(data))]


def _content_stream_refs(data: bytes) -> set:
    """Object numbers any `/Contents` entry points at, across the whole file.

    Whole-file rather than per-revision on purpose: a redaction overlay's page
    dictionary still references the ORIGINAL content stream, written in an
    earlier revision. Scanning only the current revision would fail to recognise
    that object as content at all, and the heuristic would lose its meaning.
    """
    refs = set()
    for m in re.finditer(rb"/Contents\s+(\d+)\s+\d+\s+R", data):
        refs.add(int(m.group(1)))
    for m in re.finditer(rb"/Contents\s*\[([^\]]*)\]", data):
        for r in re.finditer(rb"(\d+)\s+\d+\s+R", m.group(1)):
            refs.add(int(r.group(1)))
    return refs


def _role_of(obj_num: int, body: bytes, content_refs: set) -> str:
    """Ordered most-specific first. `/Type /Sig` outranks everything because a
    signature revision must never be mistaken for anything else."""
    if re.search(rb"/Type\s*/Sig(?![A-Za-z])", body):
        return "signature"
    if re.search(rb"/FT\s*/Sig(?![A-Za-z])", body):
        return "signature_field"
    if re.search(rb"/Type\s*/XRef\b", body):
        return "xref_stream"
    if re.search(rb"/Type\s*/ObjStm\b", body):
        return "object_stream"
    if re.search(rb"/Type\s*/Annot\b", body):
        return "annotation"
    if re.search(rb"/Type\s*/Catalog\b", body):
        return "catalog"
    if re.search(rb"/Type\s*/Metadata\b", body):
        return "metadata"
    # Added in module 3 (font_subset_anomaly). Fonts previously fell through to
    # "other", so a revision that embedded a new typeface was indistinguishable
    # from one that changed something unclassified — and embedding a font is
    # exactly what inserting text in a later pass does. Purely additive: the
    # redaction heuristic keys on content_stream / signature / annotation and
    # cannot be reached by either of these.
    if re.search(rb"/Type\s*/Font\b", body):
        return "font"
    if re.search(rb"/Type\s*/FontDescriptor\b", body):
        return "font_descriptor"
    if re.search(rb"/Type\s*/Pages\b", body):
        return "page_tree"
    if re.search(rb"/Type\s*/Page(?![a-zA-Z])", body):
        return "page"
    if obj_num in content_refs:
        return "content_stream"
    if b"stream" in body:
        return "stream"
    return "other"


def _subtype_of(body: bytes) -> Optional[str]:
    m = re.search(rb"/Subtype\s*(/[A-Za-z0-9]+)", body)
    return m.group(1).decode("ascii", "replace") if m else None


def _has_black_fill(body: bytes) -> bool:
    """`/IC` is interior colour, `/C` the border. All-zero in DeviceGray or
    DeviceRGB is black — an opaque black box, not a highlight."""
    for key in (rb"/IC", rb"/C"):
        m = re.search(key + rb"\s*\[([^\]]*)\]", body)
        if not m:
            continue
        vals = [float(v) for v in re.findall(rb"[\d.]+", m.group(1))]
        if vals and all(v == 0.0 for v in vals):
            return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Signatures, and what came after them
# ─────────────────────────────────────────────────────────────────────────────

def _find_signatures(data: bytes, report: IncrementalUpdateReport) -> None:
    # (header_start, body_start, obj_num) for every object header in the file.
    headers = [(m.start(), m.end(), int(m.group(1)))
               for m in re.finditer(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b", data)]

    for m in re.finditer(rb"/Type\s*/Sig(?![A-Za-z])", data):
        enclosing = _enclosing_object(headers, m.start())
        if enclosing is None:
            report.parse_errors.append(
                "/Type /Sig at offset %d is not inside an object" % m.start())
            continue
        header_end, obj_num = enclosing
        # Read from the OBJECT HEADER, not forward from the /Type match. PDF
        # dictionary keys have no required order, and real signers put
        # /ByteRange before /Type often enough that scanning forward from /Type
        # would report a signature with no byte range on those files.
        body = _object_body(data, header_end)
        sub = re.search(rb"/SubFilter\s*(/[A-Za-z0-9.]+)", body)
        br = re.search(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]",
                       body)
        byte_range = [int(g) for g in br.groups()] if br else None
        report.signatures.append(SignatureRecord(
            obj_num=obj_num,
            revision_index=_revision_of(report.revisions, m.start()),
            offset=m.start(),
            subfilter=sub.group(1).decode("ascii", "replace") if sub else None,
            byte_range=byte_range,
            covers_whole_file=(bool(byte_range)
                               and byte_range[2] + byte_range[3]
                               >= report.file_size),
        ))

    if not report.signatures:
        return

    newest_signed = max(s.revision_index for s in report.signatures)
    report.revisions_after_signature = [r.index for r in report.revisions
                                        if r.index > newest_signed]

    covered = [s.byte_range[2] + s.byte_range[3] for s in report.signatures
               if s.byte_range]
    if covered:
        report.bytes_after_signed_range = max(0, report.file_size - max(covered))

    # Two independent routes to the same conclusion, deliberately OR-ed: the
    # revision walk, and /ByteRange. Appended bytes that form no valid revision
    # would be invisible to the first and obvious to the second.
    report.update_after_signature = bool(report.revisions_after_signature) or \
        bool(report.bytes_after_signed_range)


def _enclosing_object(headers: List[Tuple[int, int, int]],
                      offset: int) -> Optional[Tuple[int, int]]:
    """The nearest object header before `offset` -> (body_start, obj_num)."""
    best: Optional[Tuple[int, int]] = None
    for start, body_start, obj_num in headers:
        if start > offset:
            break
        best = (body_start, obj_num)
    return best


def _revision_of(revisions: List[Revision], offset: int) -> int:
    for rev in revisions:
        if rev.start_offset <= offset < rev.end_offset:
            return rev.index
    return revisions[-1].index if revisions else 0


# ─────────────────────────────────────────────────────────────────────────────
# The redaction-overlay pattern
# ─────────────────────────────────────────────────────────────────────────────

def _flag_redaction_overlays(report: IncrementalUpdateReport) -> None:
    """A revision that draws over the page without changing what is on it.

    Four conditions, and the last one is the one that keeps this signal usable:

      not the first revision   the original save is not an overlay on anything
      has a redaction-adjacent annotation   something opaque was added
      touched NO content stream   nothing underneath was removed or rewritten
      touched NO signature object   <- the exclusion

    An ordinary signing revision adds a `/Widget` annotation, rewrites the
    catalog for `/AcroForm`, hangs the widget off the page's `/Annots`, and
    touches no content stream — structurally identical to a redaction overlay.
    Without this exclusion every signed PDF in existence reports a redaction,
    and a signal that fires on everything trains the user to ignore it.
    """
    for rev in report.revisions:
        if rev.index == 1:
            continue
        roles = set(rev.object_roles.values())
        if "content_stream" in roles:
            continue
        if "signature" in roles or "signature_field" in roles:
            continue
        if not REDACTION_ADJACENT_SUBTYPES.intersection(rev.annotation_subtypes):
            continue
        rev.redaction_overlay = True
        report.redaction_overlay_revisions.append(rev.index)
