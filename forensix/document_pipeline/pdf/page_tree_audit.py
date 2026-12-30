"""
page_tree_audit.py — does the PDF's page tree agree with itself?
=================================================================
The fifth PDF module, and the PDF analogue of OOXML's relationship_graph_audit:
a structural graph integrity check that owns its own findings. The PDF pipeline
never had one.

WHY IT IS A NEW MODULE RATHER THAN A CHECK ADDED TO AN EXISTING ONE
--------------------------------------------------------------------
Probed first, over five hand-built inconsistent page trees run against all four
pre-existing modules in isolation. Four of the five produced a CONFIDENT CLEAN
result from ALL FOUR modules, and every one of the five classified CLEAN.

That count is 4-of-4, which is past the threshold that would normally argue for
a single shared check. It is not one here, and the reason is what the number
MEANS rather than what it is:

  In the rebuild-onto-nothing audit, 3 of 4 modules DETECTED the condition,
  because each of their jobs required a document to exist. The one that missed
  it had a job that did not. One module was wrong; a shared check would have
  duplicated work three modules already did correctly.

  Here NO module detects it, and none of them SHOULD. metadata_crosscheck reads
  /Info and XMP. font_subset_anomaly reads fonts. embedded_action_scan reads
  actions. incremental_update_chain counts revisions from raw bytes. A /Count
  that disagrees with the tree beneath it is invisible to all four BY SCOPE, not
  by oversight. That is not one defect replicated four times — it is ONE MISSING
  CAPABILITY observed four times, and fixing it in four places would be four
  wrong fixes, each putting page-tree logic inside a module named for something
  else.

AND A SHARED PRE-FLIGHT CHECK WOULD PRODUCE THE WRONG KIND OF ANSWER. The files
in question are READABLE. Every other module did its job correctly and
completely on them; nothing failed. A shared "is this a real PDF" gate reports
UNDETERMINED, which means "could not be analysed" — a false statement about a
file that analysed fine. A page tree contradicting itself is the container's own
bookkeeping disagreeing with itself, which is this project's definition of a
FINDING: cf. OOXML's DUPLICATE_PART_NAME and legacy's ORPHANED_SECTOR_CHAIN.
So these are flags with declared strengths, and the existing verdict rule turns
them into a tier with no change to verdict_classifier.py.

READABILITY FAILURES ARE STILL ERRORS, NOT FINDINGS. A file whose catalog cannot
be reached did not fail a check — this module did not get to run one. That goes
to `page_tree_error` and thence to module_errors, the same contract the other
four modules use, so the all-modules-failed rule still resolves such files to
UNDETERMINED.

WHAT IT CHECKS, AND WHY PER NODE
---------------------------------
Every Pages node's own /Count against the number of leaf pages actually beneath
it. NOT just the root: a file whose root count is correct while an inner node
claims nine children over its two is inconsistent, and a root-only comparison
reports it clean. That case was in the probe and is pinned by a test.

TERMINATION IS NOT TIDINESS. /Kids is an attacker-controlled structure and a
cycle in it is one of the five variants probed. The visited set here is the same
lesson incremental_update_chain's /Prev walk already learned: a forensic tool
pointed at hostile input must not spin.

NESTING IS ORDINARY. Every PDF with more than a handful of pages has an
intermediate Pages node. A check that treated depth itself as suspicious would
be worse than the bug it replaced, so the control for this module is a nested
tree whose counts all agree, and it must stay clean.

NO TIMESTAMP, NO VERDICT, NO SCORE — the same contract the other four modules
and all three format reports hold to.
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set

# What an individual finding here is worth. Declared in the module that raises
# it, which is where CLAUDE.md says a strength belongs.
#
# PAGE_COUNT_MISMATCH is MEDIUM, not high. A generator that miscounts is a real
# and unremarkable benign cause — most readers recompute the tree and never
# notice — and escalating every such file to TAMPER_SUSPECTED would repeat the
# INCREMENTAL_UPDATES_PRESENT mistake this project has already paid for once.
# FLAGGED_FOR_REVIEW is the honest statement: something here needs a human.
#
# PAGE_TREE_CYCLE is HIGH. A cycle makes the document unrenderable and no
# ordinary writing process produces one; there is no benign cause to weigh.
#
# MALFORMED_KIDS_ENTRY is MEDIUM. A /Kids array holding a bare integer or a
# string is a spec violation, but a broken writer reaches it as easily as
# anything deliberate.
SIGNAL_STRENGTH_BY_FLAG: Dict[str, str] = {
    "PAGE_COUNT_MISMATCH": "medium",
    "MALFORMED_KIDS_ENTRY": "medium",
    "PAGE_TREE_CYCLE": "high",
}

SIGNAL_STRENGTH = "high"          # the module ceiling: what it CAN be worth

# A tree deeper than this is not a document. Bounded for the same reason the
# visited set exists.
_MAX_DEPTH = 64


@dataclass
class PageTreeReport:
    """One PDF's page tree, as traversed. Findings only — no verdict."""
    path: str
    declared_page_count: Optional[int] = None
    traversed_page_count: int = 0
    node_count: int = 0
    max_depth: int = 0
    # Which node disagreed, and by how much. The flag says a count is wrong;
    # this says where, so a finding can be checked without re-running the tool.
    count_disagreements: List[str] = field(default_factory=list)
    page_tree_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    page_tree_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_page_tree(path: str) -> PageTreeReport:
    """Walk the page tree and report where it contradicts itself.

    Never raises. A file that cannot be opened, or whose catalog cannot be
    reached, is recorded in `page_tree_error` — that is a problem with the
    READING and is deliberately not a finding about the document.
    """
    report = PageTreeReport(path=path)

    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
    except Exception as e:                                   # noqa: BLE001
        report.page_tree_error = "could not open as PDF: %s" % e
        return report

    # The same catalog-reachability requirement metadata_crosscheck and
    # embedded_action_scan hold: opening is not reading, and pypdf's rebuild
    # recovery opens files that contain no document at all.
    try:
        root = reader.trailer["/Root"].get_object()
        pages_node = root["/Pages"].get_object() if root is not None else None
    except Exception as e:                                   # noqa: BLE001
        report.page_tree_error = (
            "the file opened but its page tree could not be reached (%s: %s)"
            % (type(e).__name__, e))
        return report

    if pages_node is None:
        report.page_tree_error = (
            "the file opened but its page tree resolved to nothing")
        return report

    flags: Set[str] = set()
    try:
        report.declared_page_count = _as_int(pages_node.get("/Count"))
        report.traversed_page_count = _walk(pages_node, report, flags,
                                            visited=set(), depth=1)
    except Exception as e:                                   # noqa: BLE001
        report.page_tree_error = "page tree could not be walked: %s: %s" % (
            type(e).__name__, e)
        return report

    # Ordered so two runs over one file produce identical output — the same
    # reason the reports carry no timestamp.
    report.page_tree_flags = [f for f in ("PAGE_COUNT_MISMATCH",
                                          "MALFORMED_KIDS_ENTRY",
                                          "PAGE_TREE_CYCLE") if f in flags]
    return report


def _walk(node: Any, report: PageTreeReport, flags: Set[str],
          visited: Set[int], depth: int) -> int:
    """Leaf pages actually beneath `node`, checking each node's own /Count.

    Returns the TRAVERSED count. Every Pages node compares its own declaration
    against what is really under it, which is what catches an inner node lying
    beneath a truthful root.
    """
    report.node_count += 1
    report.max_depth = max(report.max_depth, depth)

    if depth > _MAX_DEPTH:
        flags.add("PAGE_TREE_CYCLE")
        report.count_disagreements.append(
            "depth limit %d reached — tree is not finite" % _MAX_DEPTH)
        return 0

    if node.get("/Type") == "/Page":
        return 1

    kids = node.get("/Kids")
    if kids is None:
        # A Pages node with no /Kids is empty, not malformed. A zero-page PDF
        # is legal and is not this module's business.
        return 0

    try:
        kid_list = list(kids)
    except Exception:                                        # noqa: BLE001
        flags.add("MALFORMED_KIDS_ENTRY")
        report.count_disagreements.append("/Kids is not an array")
        return 0

    total = 0
    for kid in kid_list:
        ident = getattr(kid, "idnum", None)
        if ident is not None:
            if ident in visited:
                # The node has already been entered on this path. Following it
                # again is the cycle, and counting it again would inflate the
                # total as well as never terminating.
                flags.add("PAGE_TREE_CYCLE")
                report.count_disagreements.append(
                    "object %d appears twice in the page tree" % ident)
                continue
            visited.add(ident)

        try:
            resolved = kid.get_object()
        except Exception as e:                               # noqa: BLE001
            flags.add("MALFORMED_KIDS_ENTRY")
            report.count_disagreements.append(
                "a /Kids entry did not resolve (%s)" % type(e).__name__)
            continue

        if resolved is None or not hasattr(resolved, "get"):
            # A bare integer, a string, or a reference to nothing. Any of them
            # means the tree says something is here that is not.
            flags.add("MALFORMED_KIDS_ENTRY")
            report.count_disagreements.append(
                "a /Kids entry is not a page or a Pages node (%s)"
                % type(resolved).__name__)
            continue

        total += _walk(resolved, report, flags, visited, depth + 1)

    declared = _as_int(node.get("/Count"))
    if declared is not None and declared != total:
        flags.add("PAGE_COUNT_MISMATCH")
        report.count_disagreements.append(
            "a Pages node at depth %d declares /Count %d over %d actual page(s)"
            % (depth, declared, total))
    return total


def _as_int(value: Any) -> Optional[int]:
    """/Count as an int, or None. A count that is not a number is not a count."""
    try:
        resolved = value.get_object() if hasattr(value, "get_object") else value
        return int(resolved)
    except Exception:                                        # noqa: BLE001
        return None
