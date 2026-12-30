"""
cfbf_parser.py — Phase 22, module 1. The sector-chain reader. NOT a forensic module.
=====================================================================================
Reads a Compound File Binary Format container — the thing inside every .doc,
.xls and .ppt — and reports what is actually there: the header, the FAT, the
MiniFAT, the directory tree, and which sectors each stream occupies.

THIS MODULE EMITS NO FLAGS AND MAKES NO FINDINGS.
It is infrastructure for ole_stream_audit.py and biff_extractor.py. Everything
here is a measurement; nothing here is an opinion. If a value looks wrong the
right response is to record it and keep going, because the modules built on this
one exist precisely to look at containers whose structure is inconsistent, and a
reader that refuses those has thrown away the evidence.

WHY THIS EXISTS WHEN olefile IS INSTALLED
------------------------------------------
olefile 0.47 is present and is a good library. It is used in the tests as an
independent ORACLE — where both should agree, a test asserts they do. It is not
used in the module for the same reason Phase 20 module 1 reads a PDF's xref out
of the raw bytes instead of asking pypdf: a convenience reader's job is to
present a coherent view of a document, which means smoothing over exactly the
inconsistencies a forensic module is looking for.

MEASURED, and the concrete case that settles it: on the `orphaned_chain` fixture
— real xlwt output with three extra sectors chained together in the FAT and no
directory entry naming them — olefile.listdir() reports `['Workbook']`. The
orphaned payload is in the file, is allocated, and is invisible. An auditor built
on listdir() cannot see it, in the same way an OOXML auditor built on
ZipFile.read() cannot see a duplicate part name.

THE STRUCTURE, MEASURED BEFORE THIS WAS WRITTEN (task 2a)
----------------------------------------------------------
Probed on real output from all three writers available here:

  every container   major version 3, byte order 0xFFFE, sector shift 9 =>
                    512-byte sectors, mini sector shift 6 => 64-byte mini
                    sectors, mini-stream cutoff 4096 bytes
  xlwt .xls         1 FAT sector,  directory at sector 9,   no MiniFAT
  Word .doc         1 FAT sector,  directory at sector 44,  MiniFAT at 46
  PowerPoint .ppt   5 FAT sectors, directory at sector 535, no MiniFAT

Version 4 containers use 4096-byte sectors and are handled by reading the shift
from the header rather than assuming 512 — but nothing available here writes one,
so v4 support is UNTESTED against real output and says so in `header_notes`
rather than pretending otherwise.

TWO ALLOCATION TABLES, AND WHY BOTH MATTER
-------------------------------------------
A stream shorter than the mini-stream cutoff (4096) does not get its own sectors.
It lives inside the ROOT ENTRY'S stream — the "mini stream" — which is itself an
ordinary chain in the main FAT, subdivided into 64-byte mini sectors indexed by a
second table, the MiniFAT. So a small stream's sector numbers mean something
completely different from a large stream's, and reading the two the same way
gives confident nonsense: mini sector 3 and main sector 3 are unrelated regions
of the file. `StreamEntry.storage` records which table an entry's chain belongs
to so no consumer has to re-derive it, and so no consumer gets it wrong.

EVERY WALK IS BOUNDED
----------------------
A tampered FAT can contain a cycle, and a cycle in a chain walk is an infinite
loop over a file an analyst pointed this at deliberately. Every traversal here —
FAT chains, MiniFAT chains, the DIFAT, the directory tree — carries an explicit
visited-set or a hard bound, and records that it hit one rather than silently
truncating. `CfbfContainer.structural_notes` is where that lands.
"""

import os
import struct
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ─────────────────────────────────────────────────────────────────────────────
# Format constants
# ─────────────────────────────────────────────────────────────────────────────

CFBF_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
HEADER_SIZE = 512
DIR_ENTRY_SIZE = 128

# Reserved sector values. Anything <= MAXREGSECT is a real sector number.
MAXREGSECT = 0xFFFFFFFA
DIFSECT = 0xFFFFFFFC       # this sector holds part of the DIFAT
FATSECT = 0xFFFFFFFD       # this sector holds part of the FAT
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF      # a directory link that points nowhere

# Directory entry object types.
TYPE_EMPTY = 0
TYPE_STORAGE = 1
TYPE_STREAM = 2
TYPE_ROOT = 5

_TYPE_NAMES = {TYPE_EMPTY: "empty", TYPE_STORAGE: "storage",
               TYPE_STREAM: "stream", TYPE_ROOT: "root"}

# Directory entry field offsets within a 128-byte entry.
_OFF_NAME = 0x00
_OFF_NAME_LEN = 0x40
_OFF_TYPE = 0x42
_OFF_COLOUR = 0x43
_OFF_LEFT = 0x44
_OFF_RIGHT = 0x48
_OFF_CHILD = 0x4C
_OFF_CLSID = 0x50
_OFF_CREATED = 0x64
_OFF_MODIFIED = 0x6C
_OFF_START = 0x74
_OFF_SIZE = 0x78

# The header DIFAT holds 109 FAT sector numbers; beyond that it chains through
# dedicated DIFAT sectors.
_HEADER_DIFAT_COUNT = 109
_OFF_HEADER_DIFAT = 76

# Hard bounds. A container that exceeds one of these is hostile or corrupt long
# before it is interesting, and the walk records which bound it hit.
_MAX_SECTORS = 1 << 22             # 4M sectors == 2GB at 512 bytes
_MAX_DIR_ENTRIES = 1 << 18
_MAX_DIFAT_SECTORS = 1 << 16

LEGACY_EXTENSIONS = (".doc", ".xls", ".ppt", ".dot", ".xlt", ".pot")


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CfbfHeader:
    """The 512-byte header, read as-is.

    `sector_size` and `mini_sector_size` are DERIVED from the shifts rather than
    assumed to be 512/64, because a v4 container uses 4096-byte sectors and
    hardcoding the v3 value would misaddress every sector in it.
    """
    signature_ok: bool
    minor_version: int
    major_version: int
    byte_order: int
    sector_shift: int
    mini_sector_shift: int
    sector_size: int
    mini_sector_size: int
    directory_sector_count: int
    fat_sector_count: int
    first_directory_sector: int
    transaction_signature: int
    mini_stream_cutoff: int
    first_minifat_sector: int
    minifat_sector_count: int
    first_difat_sector: int
    difat_sector_count: int


@dataclass(frozen=True)
class StreamEntry:
    """One directory entry, and where its bytes live.

    `storage` is "mini" or "main" and is the field that keeps a consumer from
    reading a small stream's chain against the wrong allocation table. It is
    "mini" when the entry is a stream shorter than the header's cutoff — the
    root entry is always "main", because the root entry IS the mini stream's
    container and cannot live inside itself.

    `sectors` is the resolved chain in the table `storage` names. It is empty for
    a storage or empty entry, which have no payload by definition.
    """
    index: int
    name: str
    entry_type: int
    type_name: str
    size: int
    start_sector: int
    storage: str
    sectors: List[int]
    clsid: str
    left_sibling: int
    right_sibling: int
    child: int
    # True when the entry is reachable by walking the directory TREE from the
    # root, as opposed to merely occupying a slot in the directory array. The
    # difference is a finding for ole_stream_audit, so it is measured here and
    # judged there.
    reachable_from_root: bool
    chain_terminated_cleanly: bool
    path: str


@dataclass
class CfbfContainer:
    """Everything cfbf_parser could read. Measurements only, never a finding."""
    path: str
    file_size: int = 0
    is_cfbf: bool = False
    header: Optional[CfbfHeader] = None
    fat: List[int] = field(default_factory=list)
    minifat: List[int] = field(default_factory=list)
    fat_sectors: List[int] = field(default_factory=list)
    difat_sectors: List[int] = field(default_factory=list)
    directory_sectors: List[int] = field(default_factory=list)
    mini_stream_sectors: List[int] = field(default_factory=list)
    entries: List[StreamEntry] = field(default_factory=list)
    root_clsid: Optional[str] = None
    # Notes about the READING, never about the document. A finding belongs to a
    # forensic module; this list is for "the header claims 5 FAT sectors and 3
    # are addressable", which is a fact about parsing.
    header_notes: List[str] = field(default_factory=list)
    structural_notes: List[str] = field(default_factory=list)
    parse_error: Optional[str] = None

    @property
    def sector_count(self) -> int:
        """How many whole sectors the file actually contains after the header."""
        if not self.header or self.header.sector_size <= 0:
            return 0
        return max(0, (self.file_size - HEADER_SIZE) // self.header.sector_size)

    def entry_by_name(self, name: str) -> Optional[StreamEntry]:
        """Find an entry by name, ignoring the \\x05 property-set prefix.

        Office prefixes property-set stream names with \\x05 (so the real name is
        "\\x05SummaryInformation"). Callers should not have to embed a control
        character to ask for one, and a caller that forgets the prefix would
        otherwise silently find nothing.
        """
        wanted = name.lstrip("\x05").lower()
        for entry in self.entries:
            if entry.name.lstrip("\x05").lower() == wanted:
                return entry
        return None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def looks_like_cfbf(path: str) -> bool:
    """Does this file begin with the CFBF signature?

    BY CONTENT, NOT BY EXTENSION. A .xls that is really a renamed .xlsx is a ZIP
    and must not be routed here, and the reverse — a legacy container with the
    wrong name — must not be refused.
    """
    try:
        with open(path, "rb") as f:
            return f.read(8) == CFBF_SIGNATURE
    except OSError:
        return False


def parse_cfbf(path: str) -> CfbfContainer:
    """Read one CFBF container. Never raises.

    A container this cannot read is described in `parse_error` and returned
    anyway, because "this file would not parse" is information the layers above
    need and an exception would replace it with a traceback.
    """
    container = CfbfContainer(path=path)
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        container.parse_error = "could not read the file: %s: %s" % (type(e).__name__, e)
        return container

    container.file_size = len(data)
    if len(data) < HEADER_SIZE:
        container.parse_error = (
            "file is %d bytes; a CFBF header alone is %d" % (len(data), HEADER_SIZE))
        return container
    if data[:8] != CFBF_SIGNATURE:
        container.parse_error = "no CFBF signature; this is not an OLE2 container"
        return container

    container.is_cfbf = True
    try:
        container.header = _read_header(container, data)
        _read_fat(container, data)
        _read_minifat(container, data)
        _read_directory(container, data)
    except Exception as e:                                   # noqa: BLE001
        # Deliberately broad. This module is pointed at deliberately damaged
        # files; whatever it managed to read before the failure is still worth
        # returning, and the layers above must not have to guard every call.
        container.parse_error = "%s: %s" % (type(e).__name__, e)
    return container


# ─────────────────────────────────────────────────────────────────────────────
# Header
# ─────────────────────────────────────────────────────────────────────────────

def _read_header(container: CfbfContainer, data: bytes) -> CfbfHeader:
    minor, major, byte_order, sector_shift, mini_shift = struct.unpack_from(
        "<HHHHH", data, 24)
    dir_count, fat_count, first_dir, txn = struct.unpack_from("<IIII", data, 40)
    cutoff, first_mini, mini_count, first_difat, difat_count = struct.unpack_from(
        "<IIIII", data, 56)

    sector_size = 1 << sector_shift if 0 < sector_shift < 32 else 0
    mini_sector_size = 1 << mini_shift if 0 < mini_shift < 32 else 0

    if major not in (3, 4):
        container.header_notes.append(
            "unexpected major version %d; expected 3 or 4" % major)
    if major == 4:
        # v4 uses 4096-byte sectors. The shift is read from the header so this
        # addresses correctly, but nothing available on this machine writes a v4
        # container, so the path is UNVERIFIED against real output and says so
        # rather than being presented as tested.
        container.header_notes.append(
            "CFBF major version 4: sector addressing is read from the header and "
            "should be correct, but no v4 container was available to verify it "
            "against")
    if byte_order != 0xFFFE:
        container.header_notes.append(
            "byte-order mark is 0x%04X, not 0xFFFE" % byte_order)
    if sector_size == 0:
        raise ValueError("sector shift %d gives an unusable sector size" % sector_shift)
    if major == 3 and sector_size != 512:
        container.header_notes.append(
            "version 3 container with %d-byte sectors; 512 is the specified "
            "value" % sector_size)

    expected_sectors = (len(data) - HEADER_SIZE) / float(sector_size)
    if expected_sectors != int(expected_sectors):
        container.header_notes.append(
            "file body is %d bytes, not a whole number of %d-byte sectors — the "
            "container is truncated or has trailing data"
            % (len(data) - HEADER_SIZE, sector_size))

    return CfbfHeader(
        signature_ok=True, minor_version=minor, major_version=major,
        byte_order=byte_order, sector_shift=sector_shift,
        mini_sector_shift=mini_shift, sector_size=sector_size,
        mini_sector_size=mini_sector_size, directory_sector_count=dir_count,
        fat_sector_count=fat_count, first_directory_sector=first_dir,
        transaction_signature=txn, mini_stream_cutoff=cutoff,
        first_minifat_sector=first_mini, minifat_sector_count=mini_count,
        first_difat_sector=first_difat, difat_sector_count=difat_count)


# ─────────────────────────────────────────────────────────────────────────────
# Sector addressing
# ─────────────────────────────────────────────────────────────────────────────

def _sector_bytes(container: CfbfContainer, data: bytes,
                  sector: int) -> Optional[bytes]:
    """One sector's bytes, or None if it lies outside the file.

    Returning None rather than raising is the whole posture of this module: a
    directory entry pointing past the end of a truncated file is the kind of
    thing the modules above exist to notice, and it must arrive as a measurement.
    """
    assert container.header is not None
    size = container.header.sector_size
    start = HEADER_SIZE + sector * size
    if sector < 0 or start < 0 or start + size > len(data):
        return None
    return data[start:start + size]


def _follow_chain(container: CfbfContainer, start: int, table: Sequence[int],
                  label: str) -> Tuple[List[int], bool]:
    """Walk one allocation chain. Returns (sectors, terminated_cleanly).

    BOUNDED BY A VISITED SET, not by a counter. A tampered FAT can point a
    sector at itself or build a loop of any length, and a counter large enough to
    be safe for a real container is large enough to hang on a hostile one. A
    chain that revisits a sector stops there and is reported as not having
    terminated cleanly — which is a measurement, not a finding.
    """
    chain: List[int] = []
    seen: Set[int] = set()
    current = start
    while True:
        if current > MAXREGSECT:
            # ENDOFCHAIN is the clean ending; FREESECT/FATSECT/DIFSECT as a
            # chain's NEXT pointer are not, and the difference matters to
            # ole_stream_audit.
            return chain, current == ENDOFCHAIN
        if current in seen:
            container.structural_notes.append(
                "%s chain revisits sector %d; walk stopped there" % (label, current))
            return chain, False
        if current >= len(table):
            container.structural_notes.append(
                "%s chain leaves sector %d, which is beyond the %d-entry "
                "allocation table" % (label, current, len(table)))
            chain.append(current)
            return chain, False
        seen.add(current)
        chain.append(current)
        if len(chain) > _MAX_SECTORS:
            container.structural_notes.append(
                "%s chain exceeded %d sectors; walk abandoned" % (label, _MAX_SECTORS))
            return chain, False
        current = table[current]


# ─────────────────────────────────────────────────────────────────────────────
# FAT and DIFAT
# ─────────────────────────────────────────────────────────────────────────────

def _read_fat(container: CfbfContainer, data: bytes) -> None:
    """Assemble the FAT from the header DIFAT plus any DIFAT sectors."""
    header = container.header
    assert header is not None

    fat_sectors: List[int] = []
    for i in range(_HEADER_DIFAT_COUNT):
        (value,) = struct.unpack_from("<I", data, _OFF_HEADER_DIFAT + i * 4)
        if value <= MAXREGSECT:
            fat_sectors.append(value)

    # DIFAT continuation. The last 4 bytes of each DIFAT sector point at the
    # next one; everything before is FAT sector numbers.
    difat_sectors: List[int] = []
    seen: Set[int] = set()
    current = header.first_difat_sector
    per_sector = header.sector_size // 4
    while current <= MAXREGSECT and len(difat_sectors) < _MAX_DIFAT_SECTORS:
        if current in seen:
            container.structural_notes.append(
                "DIFAT revisits sector %d; walk stopped there" % current)
            break
        seen.add(current)
        raw = _sector_bytes(container, data, current)
        if raw is None:
            container.structural_notes.append(
                "DIFAT sector %d lies beyond the end of the file" % current)
            break
        difat_sectors.append(current)
        values = struct.unpack("<%dI" % per_sector, raw)
        for value in values[:-1]:
            if value <= MAXREGSECT:
                fat_sectors.append(value)
        current = values[-1]

    container.difat_sectors = difat_sectors
    container.fat_sectors = fat_sectors

    if len(fat_sectors) != header.fat_sector_count:
        container.header_notes.append(
            "header claims %d FAT sectors; %d were addressable"
            % (header.fat_sector_count, len(fat_sectors)))

    fat: List[int] = []
    for sector in fat_sectors:
        raw = _sector_bytes(container, data, sector)
        if raw is None:
            container.structural_notes.append(
                "FAT sector %d lies beyond the end of the file; the allocation "
                "table is incomplete from entry %d onward" % (sector, len(fat)))
            break
        fat.extend(struct.unpack("<%dI" % (len(raw) // 4), raw))
    container.fat = fat


def _read_minifat(container: CfbfContainer, data: bytes) -> None:
    header = container.header
    assert header is not None
    if header.first_minifat_sector > MAXREGSECT:
        return                      # no MiniFAT; measured normal for xlwt and PPT

    chain, clean = _follow_chain(container, header.first_minifat_sector,
                                 container.fat, "MiniFAT")
    if not clean:
        container.structural_notes.append("the MiniFAT chain did not terminate cleanly")
    if len(chain) != header.minifat_sector_count:
        container.header_notes.append(
            "header claims %d MiniFAT sectors; the chain walks %d"
            % (header.minifat_sector_count, len(chain)))

    minifat: List[int] = []
    for sector in chain:
        raw = _sector_bytes(container, data, sector)
        if raw is None:
            container.structural_notes.append(
                "MiniFAT sector %d lies beyond the end of the file" % sector)
            break
        minifat.extend(struct.unpack("<%dI" % (len(raw) // 4), raw))
    container.minifat = minifat


# ─────────────────────────────────────────────────────────────────────────────
# Directory
# ─────────────────────────────────────────────────────────────────────────────

def _read_directory(container: CfbfContainer, data: bytes) -> None:
    header = container.header
    assert header is not None

    dir_chain, clean = _follow_chain(container, header.first_directory_sector,
                                     container.fat, "directory")
    container.directory_sectors = dir_chain
    if not clean:
        container.structural_notes.append(
            "the directory chain did not terminate cleanly")

    raw_entries: List[Tuple[int, bytes]] = []
    per_sector = header.sector_size // DIR_ENTRY_SIZE
    index = 0
    for sector in dir_chain:
        block = _sector_bytes(container, data, sector)
        if block is None:
            container.structural_notes.append(
                "directory sector %d lies beyond the end of the file; %d entries "
                "were read before it" % (sector, index))
            break
        for slot in range(per_sector):
            at = slot * DIR_ENTRY_SIZE
            raw_entries.append((index, block[at:at + DIR_ENTRY_SIZE]))
            index += 1
            if index > _MAX_DIR_ENTRIES:
                container.structural_notes.append(
                    "directory exceeded %d entries; read abandoned" % _MAX_DIR_ENTRIES)
                break

    # The root entry's own chain is the mini stream, and it has to be resolved
    # before any mini-storage entry can be addressed — a mini sector number is an
    # index INTO this chain, not into the file.
    root_start, root_size = _root_chain_seed(raw_entries)
    if root_start is not None:
        mini_chain, _clean = _follow_chain(container, root_start, container.fat,
                                           "mini stream")
        container.mini_stream_sectors = mini_chain

    reachable = _reachable_indices(container, raw_entries)
    # Paths are resolved BEFORE the entries are built, not patched onto them
    # afterwards. StreamEntry is frozen, so an after-the-fact assignment raises
    # FrozenInstanceError — which the broad guard in parse_cfbf() would have
    # swallowed into parse_error, quietly turning every successful parse into a
    # failed one. Resolving first also means an entry is complete the moment it
    # exists, with no window in which its path is wrong.
    paths = _resolve_paths(container, raw_entries)

    for entry_index, raw in raw_entries:
        entry = _build_entry(container, entry_index, raw, reachable, paths)
        if entry is not None:
            container.entries.append(entry)

    if container.entries and container.entries[0].entry_type == TYPE_ROOT:
        container.root_clsid = container.entries[0].clsid


def _root_chain_seed(raw_entries: Sequence[Tuple[int, bytes]]
                     ) -> Tuple[Optional[int], int]:
    for _index, raw in raw_entries:
        if len(raw) >= DIR_ENTRY_SIZE and raw[_OFF_TYPE] == TYPE_ROOT:
            (start,) = struct.unpack_from("<I", raw, _OFF_START)
            (size,) = struct.unpack_from("<Q", raw, _OFF_SIZE)
            return start, size
    return None, 0


def _reachable_indices(container: CfbfContainer,
                       raw_entries: Sequence[Tuple[int, bytes]]) -> Set[int]:
    """Which directory slots are reachable by walking the tree from the root.

    A CFBF directory is BOTH an array of 128-byte slots AND a red-black tree
    linked by left/right/child indices. Those two views can disagree, and the
    disagreement is a finding — a slot holding a live-looking stream that no
    tree link reaches is content the format's own reader will never open. That
    is measured here and judged in ole_stream_audit.

    Bounded by a visited set: the links are just integers in a file and nothing
    stops a tampered container from making a cycle.
    """
    by_index = {i: raw for i, raw in raw_entries}
    reachable: Set[int] = set()
    root = next((i for i, raw in raw_entries if raw[_OFF_TYPE] == TYPE_ROOT), None)
    if root is None:
        container.structural_notes.append(
            "no root directory entry; tree reachability could not be established")
        return reachable

    stack = [root]
    while stack:
        current = stack.pop()
        if current in reachable or current == NOSTREAM:
            continue
        raw = by_index.get(current)
        if raw is None or len(raw) < DIR_ENTRY_SIZE:
            continue
        reachable.add(current)
        for offset in (_OFF_LEFT, _OFF_RIGHT, _OFF_CHILD):
            (link,) = struct.unpack_from("<I", raw, offset)
            if link != NOSTREAM and link not in reachable:
                stack.append(link)
    return reachable


def _build_entry(container: CfbfContainer, index: int, raw: bytes,
                 reachable: Set[int],
                 paths: Dict[int, str]) -> Optional[StreamEntry]:
    header = container.header
    assert header is not None
    if len(raw) < DIR_ENTRY_SIZE:
        return None

    entry_type = raw[_OFF_TYPE]
    if entry_type not in _TYPE_NAMES:
        container.structural_notes.append(
            "directory entry %d has object type %d, which is not a defined type"
            % (index, entry_type))
    name = _entry_name(raw)
    if entry_type == TYPE_EMPTY and not name:
        # An unused slot. Not recorded — a 512-byte directory sector holds four
        # of them and every container ends with a run of empties, so keeping
        # them would bury the real entries in padding.
        return None

    (start,) = struct.unpack_from("<I", raw, _OFF_START)
    (size,) = struct.unpack_from("<Q", raw, _OFF_SIZE)
    left, right, child = struct.unpack_from("<III", raw, _OFF_LEFT)

    storage, sectors, clean = _resolve_chain(container, entry_type, start, size)

    return StreamEntry(
        index=index, name=name, entry_type=entry_type,
        type_name=_TYPE_NAMES.get(entry_type, "unknown(%d)" % entry_type),
        size=size, start_sector=start, storage=storage, sectors=sectors,
        clsid=_read_clsid(raw), left_sibling=left, right_sibling=right,
        child=child, reachable_from_root=index in reachable,
        chain_terminated_cleanly=clean, path=paths.get(index, name))


def _resolve_chain(container: CfbfContainer, entry_type: int, start: int,
                   size: int) -> Tuple[str, List[int], bool]:
    """Which table this entry's chain lives in, and the chain itself.

    The root entry is always "main": it IS the mini stream's container and
    cannot be stored inside itself. A stream below the cutoff is "mini" and its
    sector numbers index the MiniFAT. Everything else is "main".
    """
    header = container.header
    assert header is not None

    if entry_type in (TYPE_EMPTY, TYPE_STORAGE):
        # No payload by definition. A storage entry's start sector is meaningless
        # and resolving it would invent a chain.
        return "none", [], True
    if entry_type == TYPE_ROOT:
        chain, clean = _follow_chain(container, start, container.fat,
                                     "root/mini-stream")
        return "main", chain, clean
    if size < header.mini_stream_cutoff:
        chain, clean = _follow_chain(container, start, container.minifat,
                                     "mini stream entry")
        return "mini", chain, clean
    chain, clean = _follow_chain(container, start, container.fat, "stream")
    return "main", chain, clean


def _entry_name(raw: bytes) -> str:
    """The entry's UTF-16LE name, using the length the entry declares.

    The length field counts BYTES INCLUDING the terminating NUL, so the usable
    span is name_len - 2. A declared length outside 2..64 is not trusted; the
    name is recovered by cutting at the first NUL pair instead, because an entry
    with a damaged length field is exactly the sort this pipeline must still be
    able to name.
    """
    (name_len,) = struct.unpack_from("<H", raw, _OFF_NAME_LEN)
    if 2 <= name_len <= 64:
        return raw[_OFF_NAME:_OFF_NAME + name_len - 2].decode("utf-16-le", "replace")
    block = raw[_OFF_NAME:_OFF_NAME + 64]
    cut = len(block)
    for i in range(0, len(block) - 1, 2):
        if block[i:i + 2] == b"\x00\x00":
            cut = i
            break
    return block[:cut].decode("utf-16-le", "replace")


def _read_clsid(raw: bytes) -> str:
    """The entry's CLSID in the usual mixed-endian display form.

    Measured on real output: 00020906-0000-0000-C000-000000000046 for a Word
    .doc root, 64818D10-4F9B-11CF-86EA-00AA00B929E8 for PowerPoint.
    """
    blob = raw[_OFF_CLSID:_OFF_CLSID + 16]
    if len(blob) < 16 or blob == b"\x00" * 16:
        return ""
    d1, d2, d3 = struct.unpack_from("<IHH", blob, 0)
    rest = blob[8:]
    return "%08X-%04X-%04X-%s-%s" % (
        d1, d2, d3, rest[:2].hex().upper(), rest[2:].hex().upper())


def _resolve_paths(container: CfbfContainer,
                   raw_entries: Sequence[Tuple[int, bytes]]) -> Dict[int, str]:
    """Every entry's full storage path, keyed by directory index.

    A CFBF directory NESTS: a storage entry's `child` opens a new red-black tree
    whose members live inside it. Reporting a bare name would merge two streams
    called `Contents` in different storages into one, so paths are resolved even
    though every fixture available here happens to be flat.

    ITERATIVE, not recursive. The links are arbitrary integers in a file, and a
    tampered container can nest them as deeply as it likes; a recursive walk
    would meet Python's recursion limit and raise on exactly the input this
    pipeline exists to examine. The explicit stack plus a visited set makes both
    depth and cycles finite.
    """
    raw_by_index = {i: raw for i, raw in raw_entries}
    root_index = next((i for i, raw in raw_entries
                       if raw[_OFF_TYPE] == TYPE_ROOT), None)
    if root_index is None:
        return {}

    paths: Dict[int, str] = {root_index: _entry_name(raw_by_index[root_index])}
    seen: Set[int] = {root_index}

    (first_child,) = struct.unpack_from("<I", raw_by_index[root_index], _OFF_CHILD)
    stack: List[Tuple[int, str]] = [(first_child, "")]
    while stack:
        index, prefix = stack.pop()
        if index == NOSTREAM or index in seen:
            continue
        raw = raw_by_index.get(index)
        if raw is None or len(raw) < DIR_ENTRY_SIZE:
            continue
        seen.add(index)
        name = _entry_name(raw)
        full = prefix + name
        paths[index] = full
        left, right, child = struct.unpack_from("<III", raw, _OFF_LEFT)
        # Siblings share this entry's prefix; a child opens a new level.
        stack.append((left, prefix))
        stack.append((right, prefix))
        stack.append((child, full + "/"))
    return paths


# ─────────────────────────────────────────────────────────────────────────────
# Reading a stream's bytes
# ─────────────────────────────────────────────────────────────────────────────

def read_stream(container: CfbfContainer, entry: StreamEntry,
                data: Optional[bytes] = None) -> bytes:
    """The bytes of one stream, truncated to the size its entry declares.

    Handles both storages. A mini stream's sector numbers index the MINI STREAM,
    not the file, so each one is translated through the root entry's own chain
    before it can be read — getting this wrong reads unrelated regions of the
    file and returns them confidently.

    Returns as much as is actually present. A stream whose chain runs off the end
    of a truncated file yields the sectors that exist, because a partial payload
    is evidence and an exception is not.
    """
    if data is None:
        try:
            with open(container.path, "rb") as f:
                data = f.read()
        except OSError:
            return b""
    header = container.header
    if header is None:
        return b""

    if entry.storage == "mini":
        out = bytearray()
        mini_size = header.mini_sector_size
        per_sector = header.sector_size // mini_size if mini_size else 0
        if per_sector == 0:
            return b""
        for mini_sector in entry.sectors:
            which, offset = divmod(mini_sector, per_sector)
            if which >= len(container.mini_stream_sectors):
                break
            block = _sector_bytes(container, data,
                                  container.mini_stream_sectors[which])
            if block is None:
                break
            out.extend(block[offset * mini_size:(offset + 1) * mini_size])
        return bytes(out[:entry.size])

    out = bytearray()
    for sector in entry.sectors:
        block = _sector_bytes(container, data, sector)
        if block is None:
            break
        out.extend(block)
    return bytes(out[:entry.size])


def sectors_claimed_by_structure(container: CfbfContainer) -> Set[int]:
    """Every sector the container's own bookkeeping accounts for.

    THE FAT'S OWN SECTORS COUNT, AND SO DOES THE DIRECTORY'S. This is the detail
    that decides whether an orphan check is usable: measured on the
    `orphaned_chain` fixture, a scan that forgot the directory chain reported
    directory sector 89 as orphaned content alongside the three genuinely
    orphaned sectors — i.e. it would fire on every container ever written,
    because every container has a directory.

    Returned as a set for ole_stream_audit to subtract from the allocated set.
    This function measures; it does not decide anything.
    """
    claimed: Set[int] = set()
    claimed.update(container.fat_sectors)
    claimed.update(container.difat_sectors)
    claimed.update(container.directory_sectors)
    claimed.update(container.mini_stream_sectors)
    for entry in container.entries:
        if entry.storage == "main":
            claimed.update(entry.sectors)
    header = container.header
    if header is not None and header.first_minifat_sector <= MAXREGSECT:
        chain, _clean = _follow_chain(container, header.first_minifat_sector,
                                      container.fat, "MiniFAT")
        claimed.update(chain)
    return claimed


def allocated_sectors(container: CfbfContainer) -> Set[int]:
    """Every sector the FAT marks as belonging to something.

    A sector is allocated when its FAT entry is neither FREESECT nor one of the
    self-describing markers (FATSECT/DIFSECT) — those two mean "this sector is
    part of the allocation machinery", which `sectors_claimed_by_structure`
    already accounts for by sector number.

    Bounded to sectors the file actually contains: a FAT longer than the file is
    normal (the last FAT sector is padded with FREESECT) and entries past the end
    describe nothing.
    """
    limit = container.sector_count
    return {i for i, value in enumerate(container.fat)
            if i < limit and value not in (FREESECT, FATSECT, DIFSECT)}
