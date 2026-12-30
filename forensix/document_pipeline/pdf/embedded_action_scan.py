"""
embedded_action_scan.py — Phase 20, module 4. Active content, for completeness.
===============================================================================
Reports whether a PDF carries active content: `/OpenAction` (run this when the
document opens), `/AA` (additional actions bound to a page, an annotation or a
form field), and `/JavaScript` / `/JS` action dictionaries wherever they hang.

THIS IS NOT A TAMPER SIGNAL. IT MUST NOT CONTRIBUTE TO A TAMPER SEVERITY SCORE.
------------------------------------------------------------------------------
Read that again before wiring this into anything. Active content is ORTHOGONAL
to whether a document has been altered:

  - Interactive forms, the single most common legitimate use, are full of
    /AA — field validation, format-on-blur, calculate-order scripts. A tax
    return, an expense claim and a job application all ship with more
    JavaScript than most malware.
  - A document with no JavaScript at all can be thoroughly forged. The two
    properties are unrelated; the presence of one says nothing about the other.
  - Conversely, active content IS a security concern in its own right — a
    /OpenAction is how a PDF runs something the moment it is opened. That is a
    real thing worth surfacing, and it is a different question from "was this
    document altered after it was signed".

Folding these into a tamper score would do both jobs badly: it would flag every
interactive form as tampered, and it would bury a genuine active-content warning
inside a number that means something else.

HOW THAT IS ENFORCED RATHER THAN JUST ASKED FOR
-----------------------------------------------
This report has NO flags list. Modules 1-3 each emit a `*_flags` field holding
their findings; this module deliberately emits none, so a future severity layer
that collects flags by shape finds nothing here to collect. Everything lands in
`informational`, and `CONTRIBUTES_TO_TAMPER_SEVERITY = False` is exported for
anything that wants to ask explicitly. Both are pinned by
tests/test_embedded_action_scan.py::TestNotATamperSignal.

WHERE ACTIONS HIDE
------------------
A scan that reads only the catalog's `/OpenAction` misses most of them. Four
attachment points are walked, and each one has its own fixture:

  catalog /OpenAction        runs on open
  catalog /Names /JavaScript the name tree where DOCUMENT-WIDE scripts live
  page /AA                   page open/close triggers
  annotation /A and /AA      the most common hiding place in a real file

TWO MEASUREMENTS, KEPT SEPARATE
-------------------------------
The structural walk answers "this action is REACHABLE from the catalog".
`raw_token_counts` answers "these byte sequences appear in the file", which also
catches objects orphaned by an incremental update that the walk never reaches —
and, being a byte scan, counts tokens inside strings and compressed streams it
cannot interpret. Neither is a superset of the other, so they are reported side
by side rather than merged into one number that would overstate whichever
property the reader assumed.

HYBRID /XRefStm NOTE for the outstanding real-fixture gap: the structural walk
goes through pypdf and is not exposed to module 1's classic-table limitation.
The raw token scan reads the whole file as bytes and is indifferent to xref
layout — but for the same reason it CANNOT see tokens inside compressed object
streams, which is where a PDF 1.5+ writer puts most small dictionaries. On such
a file expect the raw counts to UNDER-report relative to the structural walk;
that is the documented direction of the discrepancy, and it is not a bug.
"""

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Set

# Exported so a future severity layer can ask instead of assume.
CONTRIBUTES_TO_TAMPER_SEVERITY = False

# Counted as raw bytes, independently of the structural walk.
RAW_TOKENS = ("/JavaScript", "/JS", "/OpenAction", "/AA")

# Scripts are previewed, never reproduced in full. This module's question is
# "is there active content", and copying an arbitrary script body into a report
# that may be rendered somewhere else is a different decision than the one this
# module was asked to make.
JAVASCRIPT_PREVIEW_CHARS = 120

_MAX_NAME_TREE_DEPTH = 8

# /AA keys are one- or two-letter codes whose meaning depends on what the /AA
# hangs off — /O on a page is "page opened", /O on an annotation is "cursor
# entered". Reporting the raw code renders as `page_o`, which tells a reader
# nothing; these names are what the codes mean in ISO 32000-1 tables 194-197.
_AA_TRIGGER_NAMES: Dict[str, Dict[str, str]] = {
    "page": {"/O": "open", "/C": "close"},
    "annotation": {"/E": "cursor_enter", "/X": "cursor_exit",
                   "/D": "mouse_down", "/U": "mouse_up",
                   "/Fo": "focus", "/Bl": "blur",
                   "/PO": "page_open", "/PC": "page_close",
                   "/PV": "page_visible", "/PI": "page_invisible"},
    "document": {"/WC": "before_close", "/WS": "before_save",
                 "/DS": "after_save", "/WP": "before_print",
                 "/DP": "after_print"},
}


@dataclass(frozen=True)
class ActionRecord:
    """One action, and where in the document it hangs."""
    location: str                       # e.g. "page[1]/AA/O"
    action_type: Optional[str]          # /JavaScript, /URI, /Launch, /GoTo ...
    trigger: Optional[str]              # document_open, page_open, annotation ...
    javascript_preview: Optional[str] = None
    name: Optional[str] = None          # name-tree key, where applicable


@dataclass
class EmbeddedActionReport:
    """Active-content observations. Informational — no flags, and no verdict."""
    path: str
    has_open_action: bool = False
    has_additional_actions: bool = False
    has_javascript: bool = False
    actions: List[ActionRecord] = field(default_factory=list)
    javascript_names: List[str] = field(default_factory=list)
    raw_token_counts: Dict[str, int] = field(default_factory=dict)
    informational: List[str] = field(default_factory=list)
    action_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def scan_embedded_actions(path: str) -> EmbeddedActionReport:
    """Find active content. Never raises; failures land in `action_error`."""
    report = EmbeddedActionReport(path=path)
    report.raw_token_counts = {token: 0 for token in RAW_TOKENS}

    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        report.action_error = "unreadable: %s" % e
        return report

    _count_raw_tokens(raw, report)

    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        catalog = reader.trailer["/Root"].get_object()
        pages = list(reader.pages)
    except Exception as e:                                   # noqa: BLE001
        report.action_error = "could not open as PDF: %s" % e
        return report

    seen: Set[int] = set()
    _scan_catalog(catalog, report, seen)
    for page_number, page in enumerate(pages, start=1):
        _scan_page(page, page_number, report, seen)

    report.has_javascript = any(a.action_type == "/JavaScript"
                                for a in report.actions)
    if not report.actions:
        report.informational.append("NO_EMBEDDED_ACTIONS")
    if report.has_open_action:
        report.informational.append("OPEN_ACTION_PRESENT")
    if report.has_additional_actions:
        report.informational.append("ADDITIONAL_ACTIONS_PRESENT")
    if report.has_javascript:
        report.informational.append("JAVASCRIPT_PRESENT")
    return report


def _count_raw_tokens(raw: bytes, report: EmbeddedActionReport) -> None:
    """Byte-level token counts.

    `/JS` needs a negative lookahead: without it every `/JavaScript` would also
    be counted as a `/JS`, and the two numbers would silently move together as
    though they were corroborating each other.
    """
    for token in RAW_TOKENS:
        if token == "/JS":
            pattern = rb"/JS(?![A-Za-z0-9])"
        else:
            pattern = re.escape(token.encode("ascii")) + rb"(?![A-Za-z0-9])"
        report.raw_token_counts[token] = len(re.findall(pattern, raw))


# ─────────────────────────────────────────────────────────────────────────────
# Structural walk
# ─────────────────────────────────────────────────────────────────────────────

def _scan_catalog(catalog: Any, report: EmbeddedActionReport,
                  seen: Set[int]) -> None:
    open_action = catalog.get("/OpenAction")
    if open_action is not None:
        try:
            action = open_action.get_object()
        except Exception:                                    # noqa: BLE001
            action = None
        # /OpenAction may be a destination ARRAY rather than an action
        # dictionary — "go to page 3" is not active content, and reporting it
        # as one would make has_open_action fire on ordinary bookmarked files.
        if hasattr(action, "get") and action.get("/S") is not None:
            report.has_open_action = True
            report.actions.append(_action_record(
                action, "catalog/OpenAction", "document_open"))
        else:
            report.informational.append("OPEN_ACTION_IS_A_DESTINATION_NOT_AN_ACTION")

    _scan_additional_actions(catalog, "catalog", "document", report)

    names = catalog.get("/Names")
    if names is None:
        return
    try:
        js_tree = names.get_object().get("/JavaScript")
    except Exception:                                        # noqa: BLE001
        return
    if js_tree is not None:
        _walk_name_tree(js_tree.get_object(), report, seen, depth=0)


def _walk_name_tree(node: Any, report: EmbeddedActionReport, seen: Set[int],
                    depth: int) -> None:
    """Name trees are a B-tree of /Names leaves and /Kids branches.

    Small documents put everything in one leaf, which is why a scan written
    against a small fixture and never tested on a branching tree quietly misses
    scripts on larger files. Both shapes are handled here.
    """
    if depth > _MAX_NAME_TREE_DEPTH or not hasattr(node, "get"):
        return
    marker = id(node)
    if marker in seen:
        return
    seen.add(marker)

    entries = node.get("/Names")
    if entries is not None:
        try:
            entries = list(entries.get_object())
        except Exception:                                    # noqa: BLE001
            entries = []
        for i in range(0, len(entries) - 1, 2):
            name = str(entries[i])
            try:
                action = entries[i + 1].get_object()
            except Exception:                                # noqa: BLE001
                continue
            report.javascript_names.append(name)
            report.actions.append(_action_record(
                action, "names/JavaScript/%s" % name, "document_level",
                name=name))

    kids = node.get("/Kids")
    if kids is None:
        return
    try:
        kids = list(kids.get_object())
    except Exception:                                        # noqa: BLE001
        return
    for kid in kids:
        try:
            _walk_name_tree(kid.get_object(), report, seen, depth + 1)
        except Exception:                                    # noqa: BLE001
            continue


def _scan_page(page: Any, page_number: int, report: EmbeddedActionReport,
               seen: Set[int]) -> None:
    _scan_additional_actions(page, "page[%d]" % page_number, "page", report)

    annots = page.get("/Annots")
    if annots is None:
        return
    try:
        annots = list(annots.get_object())
    except Exception:                                        # noqa: BLE001
        return
    for index, ref in enumerate(annots):
        try:
            annot = ref.get_object()
        except Exception:                                    # noqa: BLE001
            continue
        where = "page[%d]/annot[%d]" % (page_number, index)
        direct = annot.get("/A")
        if direct is not None:
            try:
                report.actions.append(_action_record(
                    direct.get_object(), where + "/A", "annotation_activate"))
            except Exception:                                # noqa: BLE001
                pass
        _scan_additional_actions(annot, where, "annotation", report)


def _scan_additional_actions(node: Any, where: str, kind: str,
                             report: EmbeddedActionReport) -> None:
    """/AA is a dictionary of TRIGGER -> action, not an action itself."""
    aa = node.get("/AA")
    if aa is None:
        return
    try:
        aa = aa.get_object()
    except Exception:                                        # noqa: BLE001
        return
    report.has_additional_actions = True
    for trigger, ref in aa.items():
        try:
            action = ref.get_object()
        except Exception:                                    # noqa: BLE001
            continue
        report.actions.append(_action_record(
            action, "%s/AA%s" % (where, trigger),
            "%s_%s" % (kind, _trigger_name(kind, str(trigger)))))


def _trigger_name(kind: str, key: str) -> str:
    """The /AA key's meaning, falling back to the raw code when unrecognised.

    Falling back rather than guessing: an unknown code reported verbatim is
    honest, whereas mapping it to the nearest known name would put a trigger in
    the report that the file does not contain.
    """
    known = _AA_TRIGGER_NAMES.get(kind, {})
    if key in known:
        return known[key]
    return key.lstrip("/").lower()


def _action_record(action: Any, location: str, trigger: str,
                   name: Optional[str] = None) -> ActionRecord:
    action_type = None
    preview = None
    if hasattr(action, "get"):
        subtype = action.get("/S")
        action_type = str(subtype) if subtype is not None else None
        if action_type == "/JavaScript":
            preview = _javascript_preview(action.get("/JS"))
    return ActionRecord(location=location, action_type=action_type,
                        trigger=trigger, javascript_preview=preview, name=name)


def _javascript_preview(js: Any) -> Optional[str]:
    """/JS may be a string or a stream. Truncated to a preview either way."""
    if js is None:
        return None
    try:
        js = js.get_object()
    except Exception:                                        # noqa: BLE001
        pass
    try:
        if hasattr(js, "get_data"):
            text = js.get_data().decode("utf-8", "replace")
        elif isinstance(js, bytes):
            text = js.decode("utf-8", "replace")
        else:
            text = str(js)
    except Exception:                                        # noqa: BLE001
        return None
    text = " ".join(text.split())
    if not text:
        return None
    if len(text) > JAVASCRIPT_PREVIEW_CHARS:
        return text[:JAVASCRIPT_PREVIEW_CHARS - 1] + "…"
    return text
