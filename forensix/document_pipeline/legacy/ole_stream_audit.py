"""
ole_stream_audit.py — Phase 22, module 3. Sectors the container cannot account for.
====================================================================================
This is a tamper signal NATIVE TO CFBF. It is not a port of anything from the PDF
or OOXML pipelines and it is not framed as one — the mechanism it reads has no
counterpart in either format, and describing it as "the OLE2 version of" some
other check would misstate both what it finds and what a finding means.

THE MECHANISM
-------------
A Compound File is a small FAT filesystem inside a single file, and like any
filesystem it keeps TWO independent accounts of what exists:

  the DIRECTORY   a tree of 128-byte entries naming streams and where each starts
  the FAT         a table saying, for every sector, what comes next in its chain
                  or that it belongs to nobody (FREESECT)

A correct write updates both. Deleting a stream means dropping its directory
entry AND releasing its sectors back to FREESECT; creating one means allocating
the chain AND adding the entry. The two operations are not atomic and nothing in
the format forces them to agree.

So an editor that does half the job leaves the two accounts contradicting each
other, and BOTH halves of the contradiction ship inside the file:

  ORPHANED SECTORS      the FAT says a chain is allocated; no directory entry
                        names it. The payload is still there. This is the
                        residue of a deletion that dropped the entry and forgot
                        the sectors — the content the user believes is gone.
  DANGLING ENTRIES      a directory entry advertises a stream starting at a
                        sector the FAT calls free. The name is still there.

Neither is visible through a normal reader. MEASURED: on the `orphaned_chain`
fixture — real xlwt output with three sectors chained in the FAT carrying real
payload and no entry naming them — `olefile.listdir()` returns exactly
`['Workbook']`. That is why cfbf_parser reads raw bytes.

THE THIRD CONTRADICTION: TWO CLAIMS ON ONE SECTOR
--------------------------------------------------
The two above are a sector claimed by nobody and an entry claiming nothing. The
third is a sector claimed TWICE, and until Phase 25 it was invisible here.

`cfbf_parser.sectors_claimed_by_structure()` returns a `Set[int]`, which is the
right shape for the orphan check — the question there is membership, not count.
But the orphan check was the only consumer, so the set was also the only account
of who claims what, and in a set a sector claimed by two entries is
indistinguishable from a sector claimed by one. `allocated - claimed` is 0 either
way. MEASURED on a real Word 2016 .doc with a second directory entry pointing at
`WordDocument`'s chain and nothing else changed: 52 entry-sector claims collapse
to 44 distinct sectors, 8 sectors claimed twice, ZERO flags, ZERO parser notes,
CLEAN.

This is the same shape as the OOXML pipeline's `_ghost_parts`, which compares
local file headers against central directory records as a MULTISET and says so in
a comment — because a name with two headers and one record is caught by a
multiset and cancelled out by a set. The same reasoning applies here and had not
been carried across.

WHY THE EXISTING FIXTURES DID NOT CATCH IT. Every earlier fixture that repointed
an entry ALSO abandoned that entry's original chain, and the abandoned chain is a
genuine orphan, so ORPHANED_SECTOR_CHAIN fired and the overlap rode along
unexamined. Remove the abandonment — add a NEW entry aliasing an existing chain
rather than moving an old one — and nothing fires at all. Coincidental coverage
of an adjacent event, which is why `aliased_stream_chain()` is built the way it
is: it is the fixture the old ones were not.

SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES is `high`. It is in the same class as
ORPHANED_SECTOR_CHAIN rather than the softer findings: no writer emits it, an
allocator that hands one sector to two streams is not a rebalance bug or a
rounding artifact, and the file's own bookkeeping is self-contradictory in a way
nothing benign produces. MEASURED across all five writers on record: zero
overlapping sectors.

IT ALSO CLOSES A READ-PATH HOLE, not just a verdict one. `read_stream()` resolves
a stream's chain in whichever table `storage` names, and `storage` is decided by
comparing the entry's DECLARED size against the mini-stream cutoff. Inflating a
mini stream's declared size past 4096 therefore flips it to main storage and
reinterprets its start-sector number from a MiniFAT index into a main-FAT sector
number. MEASURED on real Word output: `\x01CompObj` (114 bytes, mini sectors
[0,1]) became main sectors [0..4] and `read_stream()` returned 4096 bytes of
`WordDocument`'s content under CompObj's name. `ole_property_set` reads
`\x05SummaryInformation` through that same call, so an unfixed alias can hand
`metadata_analyst` one stream's bytes labelled as another's. The flip shows up
here as 8 doubly-claimed sectors, so this check sees it — the only signal it
previously raised was CHAIN_LENGTH_DISAGREES_WITH_DECLARED_SIZE at `low`.

WHAT IS DELIBERATELY NOT REPORTED. Only MAIN-storage chains are compared. Mini
sector numbers index the mini stream, not the file, so a mini sector 3 and a main
sector 3 are unrelated regions and comparing them would invent overlaps in every
container that has a MiniFAT. Storage entries are excluded because they have no
payload, and the FAT/DIFAT/directory/mini-stream sectors are excluded because
they are structure rather than entry claims — a stream that overlaps THOSE is
already reported through the orphan and dangling checks.

AN ENTRY TYPE THE FORMAT DOES NOT DEFINE
-----------------------------------------
A directory entry's object type is a FOUR-VALUE ENUM: 0 empty, 1 storage, 2
stream, 5 root. Nothing else exists. `cfbf_parser` already measures this
correctly and says so — "directory entry 1 has object type 3, which is not a
defined type" — but that lands in `structural_notes`, and notes are carried into
the report as `informational_by_module["cfbf_parser"]`, which
`verdict_classifier` asserts can never contribute to a verdict. The detection was
right, complete, and structurally unable to be heard: MEASURED, types 3 and 255
both classified CLEAN.

THE FIX IS NOT TO PROMOTE THE PARSER'S NOTE. `legacy_forensic_report` asserts
`CONTRIBUTES_NO_FLAGS is True` at runtime, and that contract is what keeps
cfbf_parser a measurement layer rather than a second opinion. Raising it here
instead costs nothing: `entry.type_name` already resolves to `unknown(3)`, so the
measurement crosses the boundary as data and the decision stays on this side of
it — the same split every other finding in this module uses.

THE COERCION IS RECORDED, NOT FLAGGED SEPARATELY. `_resolve_chain` handles the
three defined non-root cases and then FALLS THROUGH, so an entry of type 3 is
resolved exactly as if it were a stream: MEASURED, a type-3 Workbook entry came
back with a fully resolved 88-sector chain. That is worth telling an analyst,
because it means the `sectors` list reported for such an entry is an INFERENCE
rather than a reading — but it is not a second finding. Every undefined-type
entry is coerced and no other entry is, so a second flag would stand in exact
1:1 correspondence with the first and would let a severity layer count one
damaged byte as two defects. It is carried in the finding's own `reason` string.

DECLARED medium, matching ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE rather than the
`high` findings, and the distinction is bit distance. An orphaned chain is a
coherent multi-field inconsistency that no accident assembles. An undefined type
byte is ONE BIT from a legitimate value in both directions — 1 and 2 are each a
single flip from 3, and 5 is a single flip from 4 — so ordinary corruption in
transit produces it as readily as an edit does. Real, never writer-produced,
and not worth a tampering badge on its own.

WHAT MAKES THIS DIFFERENT FROM THE OTHER PIPELINES' FINDINGS
-------------------------------------------------------------
A PDF's incremental update chain is a record the format keeps ON PURPOSE — the
old revision is retained by design and reading it is reading an intended
feature. An orphan here is the opposite: it is the format's bookkeeping FAILING
to be consistent, and no writer intends it. That difference matters to how
strongly a finding should be read, which is why ORPHANED_SECTOR_CHAIN is `high`
while a merely unreachable directory entry — which a red-black rebalance bug
could also produce — is `medium`.

THE CONTROL, AND WHY IT IS THE WHOLE MODULE
--------------------------------------------
A sector-accounting check is trivial to write and trivial to get wrong in the
direction that flags everything. The FAT's own sectors, the DIFAT, the directory
chain and the mini stream are all allocated and none of them is named by a
directory entry, so a scan that only subtracts stream payloads reports them all
as orphaned.

MEASURED: an early version of this scan reported directory sector 89 as orphaned
content on the `orphaned_chain` fixture, alongside the three genuinely orphaned
sectors. It would have fired on every container ever written, because every
container has a directory. `cfbf_parser.sectors_claimed_by_structure()` is where
that accounting lives, and TestCleanControl asserts that clean output from all
four available writers produces ZERO findings.

SIGNAL STRENGTH is per-flag and strings only, the same contract as the OOXML
modules: a later severity layer must weigh these itself and must not find
arithmetic already done here.
"""

import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from document_pipeline.legacy.cfbf_parser import (
    FREESECT,
    MAXREGSECT,
    TYPE_EMPTY,
    TYPE_ROOT,
    TYPE_STORAGE,
    TYPE_STREAM,
    CfbfContainer,
    allocated_sectors,
    parse_cfbf,
    sectors_claimed_by_structure,
)

# The format's entire object-type vocabulary. Imported from cfbf_parser rather
# than retyped, so this module cannot drift from the parser's own definition of
# what `unknown(N)` means.
_DEFINED_ENTRY_TYPES = frozenset((TYPE_EMPTY, TYPE_STORAGE, TYPE_STREAM, TYPE_ROOT))

OLE_SIGNAL_STRENGTH: Dict[str, str] = {
    # Allocated content no directory entry names. The format's bookkeeping is
    # self-contradictory and no writer intends this.
    "ORPHANED_SECTOR_CHAIN": "high",
    # A live entry advertising a stream that starts on a sector the FAT calls
    # free. The other half of the same contradiction.
    "DIRECTORY_ENTRY_POINTS_AT_FREE_SECTOR": "high",
    # One sector, two directory entries. The third contradiction, and the one a
    # set-based account of "who claims what" cannot express. See the docstring.
    "SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES": "high",
    # An entry present in the directory ARRAY but not reachable through the
    # red-black TREE. Real, but a rebalance bug in a writer could also produce
    # it, so it is not `high`.
    "ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE": "medium",
    # An object type outside the format's four-value enum. Never written by any
    # writer, but one bit from a legitimate value — see the docstring.
    "UNDEFINED_DIRECTORY_ENTRY_TYPE": "medium",
    # A chain that ran off the end of the table or looped instead of reaching
    # ENDOFCHAIN.
    "STREAM_CHAIN_UNTERMINATED": "medium",
    # The entry declares a size the chain cannot hold, or holds far more than.
    "CHAIN_LENGTH_DISAGREES_WITH_DECLARED_SIZE": "low",
}

_FLAG_ORDER = ("ORPHANED_SECTOR_CHAIN", "DIRECTORY_ENTRY_POINTS_AT_FREE_SECTOR",
               "SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES",
               "ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE",
               "UNDEFINED_DIRECTORY_ENTRY_TYPE",
               "STREAM_CHAIN_UNTERMINATED",
               "CHAIN_LENGTH_DISAGREES_WITH_DECLARED_SIZE")


@dataclass(frozen=True)
class OrphanedRun:
    """A maximal run of consecutive orphaned sectors.

    Reported as runs rather than as a bare sector list because an orphan is
    almost always a whole former stream, and 40 consecutive numbers is one
    finding presented as forty. `byte_offset` is where it starts in the file so
    an analyst can go and look at it — the payload is still there, which is the
    entire point of the finding.
    """
    first_sector: int
    sector_count: int
    byte_offset: int
    byte_length: int


@dataclass(frozen=True)
class SectorConflict:
    """One sector, and the entries that all claim it.

    `claimants` is sorted for determinism and carries entry INDEX as well as
    name, because two entries can share a name — a duplicated directory slot is
    one of the ways this arises, and reporting two identical strings would hide
    that there are two of them.
    """
    sector: int
    byte_offset: int
    claimants: List[str]


@dataclass(frozen=True)
class DanglingEntry:
    """A directory entry pointing at a sector the FAT does not consider live."""
    index: int
    name: str
    start_sector: int
    declared_size: int
    reason: str


@dataclass
class OleStreamAuditReport:
    """What one container's two accounts of itself say. Findings, no verdict."""
    path: str
    applicable: bool = False
    is_cfbf: bool = False

    total_sectors: int = 0
    allocated_sector_count: int = 0
    claimed_sector_count: int = 0
    orphaned_sector_count: int = 0
    conflicted_sector_count: int = 0
    orphaned_runs: List[OrphanedRun] = field(default_factory=list)

    # Sectors more than one directory entry claims. A COUNT-based finding: the
    # orphan check's set cannot express it. See the module docstring.
    sector_conflicts: List[SectorConflict] = field(default_factory=list)

    # Entries whose object type is outside the format's four-value enum. Reuses
    # DanglingEntry: the shape is the same — an entry, located, with a reason.
    undefined_type_entries: List[DanglingEntry] = field(default_factory=list)

    dangling_entries: List[DanglingEntry] = field(default_factory=list)
    unreachable_entries: List[DanglingEntry] = field(default_factory=list)
    unterminated_chains: List[str] = field(default_factory=list)
    size_disagreements: List[str] = field(default_factory=list)

    ole_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    ole_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def audit_ole_streams(path: str,
                      container: Optional[CfbfContainer] = None
                      ) -> OleStreamAuditReport:
    """Compare a container's FAT against its directory. Never raises.

    `container` lets a caller that has already parsed the CFBF pass it in rather
    than paying for a second full read; the aggregation layer does exactly that.
    """
    report = OleStreamAuditReport(path=path)

    if container is None:
        container = parse_cfbf(path)
    report.is_cfbf = container.is_cfbf

    if not container.is_cfbf:
        report.ole_error = container.parse_error or "not a CFBF container"
        return report
    if container.header is None:
        report.ole_error = container.parse_error or "the container header was unreadable"
        return report

    report.applicable = True
    if container.parse_error:
        # The container parsed far enough to have a header but something failed
        # afterwards. The audit still runs on what was read, and the reason is
        # carried so a finding is never read as more complete than it is.
        report.informational.append("PARTIAL_PARSE")
        report.ole_error = container.parse_error

    _audit_sectors(report, container)
    _audit_sector_conflicts(report, container)
    _audit_entry_types(report, container)
    _audit_entries(report, container)

    report.ole_flags = [f for f in _FLAG_ORDER if f in set(report.ole_flags)]
    return report


def _audit_sectors(report: OleStreamAuditReport, container: CfbfContainer) -> None:
    """Allocated minus accounted-for.

    `sectors_claimed_by_structure` counts the FAT's own sectors, the DIFAT, the
    directory chain and the mini stream — not just stream payloads. Subtracting
    only payloads reports the directory itself as orphaned content, i.e. fires
    on every container in existence. See the module docstring.
    """
    header = container.header
    assert header is not None

    allocated = allocated_sectors(container)
    claimed = sectors_claimed_by_structure(container)
    orphaned = sorted(allocated - claimed)

    report.total_sectors = container.sector_count
    report.allocated_sector_count = len(allocated)
    report.claimed_sector_count = len(claimed)
    report.orphaned_sector_count = len(orphaned)

    for run in _runs(orphaned):
        first, count = run
        report.orphaned_runs.append(OrphanedRun(
            first_sector=first, sector_count=count,
            byte_offset=512 + first * header.sector_size,
            byte_length=count * header.sector_size))

    if orphaned:
        report.ole_flags.append("ORPHANED_SECTOR_CHAIN")


def _audit_sector_conflicts(report: OleStreamAuditReport,
                            container: CfbfContainer) -> None:
    """Sectors claimed by more than one directory entry.

    A COUNTER, not a set. `sectors_claimed_by_structure()` answers "is this
    sector accounted for", which is the right question for the orphan check and
    the wrong one here — in a set, one claim and two claims are the same value.
    Same reasoning as the OOXML pipeline's `_ghost_parts`, which compares local
    headers against central directory records as a multiset for this exact
    reason. That function is left alone: its consumer needs membership, and
    everything needed here is already published on `container.entries`.

    MAIN STORAGE ONLY. A mini stream's sector numbers index the mini stream, not
    the file — mini sector 3 and main sector 3 are unrelated regions — so
    comparing the two tables would invent an overlap in every container that has
    a MiniFAT. The root entry IS the mini stream's container and is included:
    its chain is a real main-FAT chain, and a stream overlapping it is a real
    conflict.
    """
    header = container.header
    assert header is not None

    claimants: Dict[int, List[str]] = {}
    for entry in container.entries:
        if entry.storage != "main" or entry.entry_type not in (TYPE_STREAM, TYPE_ROOT):
            continue
        for sector in entry.sectors:
            # A duplicated sector WITHIN one entry's own chain is a FAT cycle,
            # not two entries disagreeing. _follow_chain already reports that as
            # an unterminated chain; counting it here would report one damaged
            # chain as a conflict with itself.
            label = "%s[%d]" % (entry.name.lstrip("\x05") or "<unnamed>", entry.index)
            if label not in claimants.setdefault(sector, []):
                claimants[sector].append(label)

    for sector in sorted(claimants):
        names = claimants[sector]
        if len(names) < 2:
            continue
        report.sector_conflicts.append(SectorConflict(
            sector=sector,
            byte_offset=512 + sector * header.sector_size,
            claimants=sorted(names)))

    report.conflicted_sector_count = len(report.sector_conflicts)
    if report.sector_conflicts:
        report.ole_flags.append("SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES")


def _runs(sectors: List[int]) -> List[tuple]:
    """Consecutive sectors grouped into (first, count) runs."""
    out: List[tuple] = []
    for sector in sectors:
        if out and sector == out[-1][0] + out[-1][1]:
            first, count = out[-1]
            out[-1] = (first, count + 1)
        else:
            out.append((sector, 1))
    return out


def _audit_entry_types(report: OleStreamAuditReport,
                       container: CfbfContainer) -> None:
    """Directory entries whose object type is not one of the format's four.

    Runs BEFORE and OUTSIDE `_audit_entries`, which filters on
    `entry_type in (TYPE_STREAM, TYPE_ROOT)` — an undefined type fails that
    filter, so an entry with one is skipped by every other check in this module.
    That is the right behaviour for those checks (they read a stream's chain, and
    this entry's chain is an inference) and it is exactly why this one cannot
    live inside that loop.

    `type_name` is read rather than the raw byte because cfbf_parser already
    renders the undefined case as `unknown(N)`. The measurement stays with the
    parser; only the decision is made here.
    """
    for entry in container.entries:
        if entry.entry_type in _DEFINED_ENTRY_TYPES:
            continue
        # The coercion, recorded with the finding rather than as a second flag.
        # See the module docstring for why it is not counted separately.
        coerced = " and its chain was resolved as if it were a stream" \
            if entry.sectors else ""
        report.undefined_type_entries.append(DanglingEntry(
            index=entry.index, name=entry.name, start_sector=entry.start_sector,
            declared_size=entry.size,
            reason="object type %d is not one of the four the format defines"
                   "%s" % (entry.entry_type, coerced)))
        report.ole_flags.append("UNDEFINED_DIRECTORY_ENTRY_TYPE")


def _audit_entries(report: OleStreamAuditReport, container: CfbfContainer) -> None:
    fat = container.fat
    for entry in container.entries:
        if entry.entry_type not in (TYPE_STREAM, TYPE_ROOT):
            continue

        # A zero-length stream legitimately has no chain, and its start sector is
        # meaningless. Flagging those would fire on the empty streams real
        # writers routinely leave behind.
        if entry.size == 0:
            continue

        start = entry.start_sector
        if entry.storage == "main" and start <= MAXREGSECT:
            if start < len(fat) and fat[start] == FREESECT:
                report.dangling_entries.append(DanglingEntry(
                    index=entry.index, name=entry.name, start_sector=start,
                    declared_size=entry.size,
                    reason="the FAT marks this sector free"))
                report.ole_flags.append("DIRECTORY_ENTRY_POINTS_AT_FREE_SECTOR")
            elif start >= container.sector_count:
                report.dangling_entries.append(DanglingEntry(
                    index=entry.index, name=entry.name, start_sector=start,
                    declared_size=entry.size,
                    reason="the start sector lies past the end of the file"))
                report.ole_flags.append("DIRECTORY_ENTRY_POINTS_AT_FREE_SECTOR")

        if not entry.reachable_from_root:
            report.unreachable_entries.append(DanglingEntry(
                index=entry.index, name=entry.name, start_sector=start,
                declared_size=entry.size,
                reason="present in the directory array, absent from its tree"))
            report.ole_flags.append("ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE")

        if not entry.chain_terminated_cleanly:
            report.unterminated_chains.append(entry.name)
            report.ole_flags.append("STREAM_CHAIN_UNTERMINATED")

        _check_size(report, container, entry)


def _check_size(report: OleStreamAuditReport, container: CfbfContainer,
                entry) -> None:
    """Does the chain hold what the entry says it holds?

    Deliberately ONE-SIDED and deliberately `low`. A chain is always rounded up
    to a whole number of sectors, so holding MORE than the declared size is
    normal and is not reported — the last sector is partly padding in nearly
    every stream. Only a chain too SHORT to contain the declared size is a
    disagreement, and even that can be produced by ordinary truncation, which is
    why it does not outrank an orphan.
    """
    header = container.header
    if header is None or not entry.sectors:
        return
    unit = (header.mini_sector_size if entry.storage == "mini"
            else header.sector_size)
    capacity = len(entry.sectors) * unit
    if capacity < entry.size:
        report.size_disagreements.append(
            "%s declares %d bytes; its chain holds at most %d"
            % (entry.name or "<unnamed>", entry.size, capacity))
        report.ole_flags.append("CHAIN_LENGTH_DISAGREES_WITH_DECLARED_SIZE")


def orphaned_payload(path: str, report: OleStreamAuditReport,
                     limit: int = 4096) -> bytes:
    """The bytes sitting in the orphaned runs, for an analyst to look at.

    Separate from the audit and never called by it: the finding is that the
    sectors are unaccounted for, and that is true whatever they contain. Reading
    the payload is a follow-up an analyst chooses, and it is bounded because an
    orphan can be arbitrarily large.
    """
    if not report.orphaned_runs:
        return b""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return b""
    out = bytearray()
    for run in report.orphaned_runs:
        chunk = data[run.byte_offset:run.byte_offset + run.byte_length]
        out.extend(chunk[:max(0, limit - len(out))])
        if len(out) >= limit:
            break
    return bytes(out)
