"""
pdf_forensic_report.py — Phase 20 integration. All six modules, one report.
=============================================================================
Runs the six PDF forensic modules over one file and returns their findings in a
single structured object:

  1. incremental_update_chain  revision history, post-signature edits,
                               redaction overlays              (raw bytes)
  2. metadata_crosscheck       /Info vs XMP disagreement        (pypdf)
  3. font_subset_anomaly       conflicting font subset tags     (pypdf)
  4. embedded_action_scan      active content, informational    (pypdf + bytes)
  5. page_tree_audit           page tree vs its own /Count      (pypdf)
  6. content_stream_audit      can each page's declared content
                               actually be produced?           (raw bytes)

SEQUENTIAL, DELIBERATELY
------------------------
No threading, no multiprocessing. Four of the six modules open the file
through pypdf and two read raw bytes; parallelising six sub-second analyses would
buy nothing measurable and would make a failure in one of them arrive without a
stack that says which. The whole point of this layer is that it is debuggable at
6 AM.

THIS LAYER DOES NOT DECIDE ANYTHING
-----------------------------------
It aggregates, it does not synthesise. There is no combined score, no verdict,
and — the part that matters — NO FLATTENED FLAG LIST. `flags_by_module` is a
dict keyed by module name, never a single list, because a flat list invites
`len(flags)` as a severity proxy and that arithmetic would be wrong in both
directions: module 1's post-signature finding and module 3's subset-tag
conflict are not worth the same, and module 4 contributes no findings at all by
design. Weighing them is severity_max's job, in a later phase, with the
evidence in front of it.

`signal_strength_by_module` carries what each module declares about itself so
that layer does not have to guess or hardcode it:

  incremental_update_chain  high           unambiguous structural findings
  metadata_crosscheck       medium         real signal, benign causes exist
  font_subset_anomaly       low            module 3's own SIGNAL_STRENGTH
  embedded_action_scan      informational  CONTRIBUTES_TO_TAMPER_SEVERITY False
  page_tree_audit           high           its own SIGNAL_STRENGTH (ceiling)
  content_stream_audit      medium         its own SIGNAL_STRENGTH (ceiling)

Module 6 is `medium` to match OOXML's MAIN_PART_UNREADABLE, OOXML's
DOCUMENT_PART_UNREADABLE and both of legacy's content flags. It is the same
defect class in a third format and must not read as a different severity because
of the container it arrived in.

Modules 1 and 2 do not export a strength constant of their own, so theirs are
declared here, in one place, with the reasoning above. When severity weighting
is built it should read these rather than re-deriving them.

FAILURE ISOLATION
-----------------
Each module runs inside its own guard. All six are written not to raise, but
"written not to raise" is a property of today's code and this layer outlives
that: one module meeting a file it cannot handle must not cost the report the
other five modules' findings. Failures land in `module_errors` keyed by module
name, and the report is still returned.

NO TIMESTAMP. A generated-at field would make two runs over one file produce
different bytes, which breaks diffing a report against a stored one — the exact
operation a forensic workflow performs. Whatever calls this can timestamp the
result; the analysis itself is a pure function of the file.

MODULE 5 WAS ADDED LATER, and deliberately as a module rather than as a check
inside one of the others. A page tree that contradicts itself was invisible to
all four original modules BY SCOPE — none of them is asked about the page tree —
so it was one missing capability, not four bugs. See page_tree_audit's own
docstring for the probe that established that and for why a shared pre-flight
check would have produced the wrong kind of answer.

MODULE 6 WAS ADDED THE SAME WAY AND ON THE SAME CRITERION, and page_tree_audit
was the candidate host it was deliberately NOT folded into. Nothing here ever
read a page's CONTENT stream — module 5 walks the page tree and reaches every
leaf without opening one, and module 1 knows a content object's NUMBER only as a
label for its per-revision roles. Measured, five adversarial fixtures produced
flags identical to a control with good content: the delta was zero. It is a
module rather than a check inside module 5 because it cannot share module 5's
reader — pypdf resolves a lying /FlateDecode to b'' and a dangling /Contents
array entry to b'
', so a check built on the resolved view would be reading
pypdf's repair of the file rather than the file. See content_stream_audit's own
docstring.
"""

from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional

from document_pipeline.module_progress import (
    DONE, FAILED, RUNNING, ModuleProgress, notify,
)

from document_pipeline.embedded_image_analysis import (
    EMBEDDED_IMAGE_CEILING,
    EMBEDDED_IMAGE_SIGNAL_STRENGTH,
    EmbeddedImageReport,
    analyze_embedded_images,
)
from document_pipeline.pdf.embedded_action_scan import (
    CONTRIBUTES_TO_TAMPER_SEVERITY,
    EmbeddedActionReport,
    scan_embedded_actions,
)
from document_pipeline.pdf.font_subset_anomaly import (
    SIGNAL_STRENGTH as FONT_SIGNAL_STRENGTH,
    FontSubsetReport,
    analyze_font_subsets,
)
from document_pipeline.pdf.incremental_update_chain import (
    IncrementalUpdateReport,
    analyze_incremental_updates,
)
from document_pipeline.pdf.metadata_crosscheck import (
    MetadataCrosscheckReport,
    crosscheck_metadata,
)
from document_pipeline.pdf.content_stream_audit import (
    SIGNAL_STRENGTH as CONTENT_STREAM_SIGNAL_STRENGTH,
    SIGNAL_STRENGTH_BY_FLAG as CONTENT_STREAM_STRENGTH_BY_FLAG,
    ContentStreamReport,
    analyze_content_streams,
)
from document_pipeline.pdf.page_tree_audit import (
    SIGNAL_STRENGTH as PAGE_TREE_SIGNAL_STRENGTH,
    SIGNAL_STRENGTH_BY_FLAG as PAGE_TREE_STRENGTH_BY_FLAG,
    PageTreeReport,
    analyze_page_tree,
)

# The order the modules run in, and the order they appear in the report. Module
# 1 first because it is the only one that reads raw bytes and the only one whose
# findings are unambiguous; the rest are context for it.
# Module 7 runs LAST. It is the only module here that reads pixels rather than
# structure, and the only one whose cost is not sub-second; the six structural
# modules have already delivered by the time it starts.
MODULE_ORDER = ("incremental_update_chain", "metadata_crosscheck",
                "font_subset_anomaly", "embedded_action_scan",
                "page_tree_audit", "content_stream_audit",
                "embedded_image_analysis")

# What each module's findings are worth, declared once. See the module docstring
# for why modules 1 and 2 are declared here rather than in themselves.
SIGNAL_STRENGTH_BY_MODULE: Dict[str, str] = {
    "incremental_update_chain": "high",
    "metadata_crosscheck": "medium",
    "font_subset_anomaly": FONT_SIGNAL_STRENGTH,
    "embedded_action_scan": "informational",
    # The ceiling. A cycle is a high finding, so the module can be worth high;
    # what an INDIVIDUAL finding is worth is in the per-flag map below.
    "page_tree_audit": PAGE_TREE_SIGNAL_STRENGTH,
    # All three of module 6's flags are medium, so its ceiling is too.
    "content_stream_audit": CONTENT_STREAM_SIGNAL_STRENGTH,
    # The ceiling, derived from the module's own per-flag map rather than typed
    # out again, so a re-measurement that moves a strength cannot leave a stale
    # word here.
    "embedded_image_analysis": EMBEDDED_IMAGE_CEILING,
}

# What an INDIVIDUAL finding is worth, where that differs from its module's
# ceiling above. The ceiling says what a module's findings CAN be worth; this
# says what one of them actually is, and the classifier prefers this map and
# falls back to the ceiling for any flag not named here.
#
# WHY MODULE 1 NEEDED SPLITTING. Declared per module, all three of its findings
# inherited `high`, including INCREMENTAL_UPDATES_PRESENT — whose own comment in
# _module1_flags says it is "Not suspicious on its own — ordinary editing
# produces it". The module and the declaration flatly contradicted each other,
# and the declaration won: MEASURED, an ordinary two-save PDF with nothing else
# wrong classified TAMPER_SUSPECTED, as did every appended fixture in the suite
# regardless of what it was built to test.
#
# INCREMENTAL_UPDATES_PRESENT IS `informational`, NOT `low`. It is not a weak
# finding; it is not a finding at all. It is the CONTEXT the other two are read
# against — the flag's own comment says exactly that, and adds that its absence
# is equally informative. `informational` is the one strength this codebase
# defines as recorded-and-visible-but-never-contributing, which is that role
# precisely, and it is what embedded_action_scan already uses for the same
# reason. `low` was rejected: virtually every PDF that has ever been edited
# carries this flag, so NOTED would become the default tier for ordinary
# documents and would stop meaning anything — the same defect one tier down.
#
# UPDATE_AFTER_SIGNATURE AND REDACTION_OVERLAY_PATTERN KEEP `high`. They are the
# findings that distinguish a dangerous incremental update from an ordinary one,
# and they are untouched by this. The point of the split is that module 1 can now
# say "this file was edited after it was signed" without also having to say
# "this file was edited" in the same breath and at the same volume.
SIGNAL_STRENGTH_BY_FLAG: Dict[str, Dict[str, str]] = {
    "incremental_update_chain": {
        "UPDATE_AFTER_SIGNATURE": "high",
        "REDACTION_OVERLAY_PATTERN": "high",
        "INCREMENTAL_UPDATES_PRESENT": "informational",
    },
    # Read from the module that raises them rather than restated here — a
    # strength copied into a second place is a strength that can drift.
    "page_tree_audit": dict(PAGE_TREE_STRENGTH_BY_FLAG),
    "content_stream_audit": dict(CONTENT_STREAM_STRENGTH_BY_FLAG),
    # Cross-format: the same two flags, at the same strengths, as the OOXML and
    # legacy reports carry. One module owns them.
    "embedded_image_analysis": dict(EMBEDDED_IMAGE_SIGNAL_STRENGTH),
}


@dataclass
class PdfForensicReport:
    """Six modules' findings over one PDF. Aggregation only — no verdict."""
    path: str
    incremental_updates: Optional[IncrementalUpdateReport] = None
    metadata: Optional[MetadataCrosscheckReport] = None
    fonts: Optional[FontSubsetReport] = None
    actions: Optional[EmbeddedActionReport] = None
    page_tree: Optional[PageTreeReport] = None
    content_streams: Optional[ContentStreamReport] = None
    embedded_images: Optional[EmbeddedImageReport] = None
    flags_by_module: Dict[str, List[str]] = field(default_factory=dict)
    informational_by_module: Dict[str, List[str]] = field(default_factory=dict)
    signal_strength_by_module: Dict[str, str] = field(default_factory=dict)
    # The per-flag map. Present on the OOXML and legacy reports since Phases 21
    # and 22; this report was the only one of the three without it, which is why
    # a per-flag strength could not be expressed here until now.
    signal_strength_by_flag: Dict[str, Dict[str, str]] = field(
        default_factory=dict)
    module_errors: Dict[str, str] = field(default_factory=dict)
    modules_run: List[str] = field(default_factory=list)

    @property
    def total_finding_count(self) -> int:
        """How many findings exist, across all modules.

        A COUNT, not a score. Deliberately not weighted and deliberately not
        called anything that sounds like one — two findings from module 3 do not
        outrank one from module 1, and this number must never be used as though
        they did.
        """
        return sum(len(v) for v in self.flags_by_module.values())

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["total_finding_count"] = self.total_finding_count
        # `asdict` WALKS NESTED DATACLASSES ITSELF and never calls their own
        # to_dict, so `embedded_images` came back through the generic walk with
        # `thumbnail` and `gradcam_overlay` -- two live PIL images per finding --
        # in it, deep-copied on every call. `EmbeddedImageReport.to_dict` is the
        # form that drops them, and
        # test_embedded_image_analysis::test_the_serialised_form_carries_no_image_object
        # pins that promise ONE LEVEL DOWN from here; this is where the promise
        # was being undone.
        if self.embedded_images is not None:
            d["embedded_images"] = self.embedded_images.to_dict()
        return d


def analyze_pdf(path: str,
                on_module: Optional[ModuleProgress] = None) -> PdfForensicReport:
    """Run all six PDF forensic modules over `path`, in order.

    `on_module` is READ-ONLY PROGRESS REPORTING and changes nothing about what is
    detected — see document_pipeline/module_progress.py. Omitting it (every
    existing caller) leaves this function's behaviour identical.
    """
    report = PdfForensicReport(path=path)
    report.signal_strength_by_module = dict(SIGNAL_STRENGTH_BY_MODULE)
    report.signal_strength_by_flag = {
        name: dict(flags) for name, flags in SIGNAL_STRENGTH_BY_FLAG.items()
    }

    _run(report, "incremental_update_chain", analyze_incremental_updates, path,
         attr="incremental_updates", flags="parse_errors_are_not_flags",
         on_module=on_module)
    _run(report, "metadata_crosscheck", crosscheck_metadata, path,
         attr="metadata", flags="metadata_flags", on_module=on_module)
    _run(report, "font_subset_anomaly", analyze_font_subsets, path,
         attr="fonts", flags="font_flags", on_module=on_module)
    # Module 4 has no flags field, by design. It contributes `informational`
    # only, and passing flags=None is what keeps it out of flags_by_module.
    _run(report, "embedded_action_scan", scan_embedded_actions, path,
         attr="actions", flags=None, on_module=on_module)
    # Module 5. Structural graph integrity — the PDF analogue of OOXML's
    # relationship_graph_audit. Added because a page tree that contradicts
    # itself was invisible to all four modules above, BY SCOPE rather than by
    # oversight: none of them is asked about the page tree. See its docstring
    # for why that was a missing capability rather than four bugs.
    _run(report, "page_tree_audit", analyze_page_tree, path,
         attr="page_tree", flags="page_tree_flags", on_module=on_module)
    # Module 6. Can each page's DECLARED content actually be produced? Last
    # because it is the only module that re-reads the raw encoded stream bytes
    # rather than trusting pypdf's resolved view, and because its question only
    # makes sense once the tree above it has been described.
    _run(report, "content_stream_audit", analyze_content_streams, path,
         attr="content_streams", flags="content_stream_flags", on_module=on_module)
    # Module 7. What do the PICTURES say? Last, and the only module that leaves
    # this package to answer — it runs the image pipeline, unmodified, over each
    # extracted image. See document_pipeline/embedded_image_analysis.py.
    _run(report, "embedded_image_analysis", analyze_embedded_images, path,
         attr="embedded_images", flags="embedded_image_flags",
         on_module=on_module)

    assert CONTRIBUTES_TO_TAMPER_SEVERITY is False, (
        "embedded_action_scan changed its severity contract; "
        "pdf_forensic_report assumes it contributes nothing")
    return report


def _run(report: PdfForensicReport, name: str, fn: Callable[[str], Any],
         path: str, attr: str, flags: Optional[str],
         on_module: Optional[ModuleProgress] = None) -> None:
    """Run one module under its own guard and file its output.

    The guard is not decoration. All five modules are written not to raise, but
    that is a property of today's code, and one module meeting a file it cannot
    handle must not cost the report the other four modules' findings.
    """
    notify(on_module, name, RUNNING)
    try:
        result = fn(path)
    except Exception as e:                                   # noqa: BLE001
        report.module_errors[name] = "%s: %s" % (type(e).__name__, e)
        notify(on_module, name, FAILED, "%s: %s" % (type(e).__name__, e))
        return

    setattr(report, attr, result)
    report.modules_run.append(name)

    if flags == "parse_errors_are_not_flags":
        # Module 1 reports FINDINGS as named booleans and lists rather than as
        # flag strings, so they are translated here — into the same vocabulary
        # the other modules use, once, in the place that has to compare them.
        report.flags_by_module[name] = _module1_flags(result)
    elif flags is not None:
        report.flags_by_module[name] = list(getattr(result, flags, []) or [])

    informational = getattr(result, "informational", None)
    if informational:
        report.informational_by_module[name] = list(informational)

    # `unevaluable_reason` is module 1's. It is filed here, in the same channel
    # as the other three modules' own recorded errors, because it means the same
    # thing to a consumer: this module did not get to answer. Module 1 reads raw
    # bytes and so cannot fail the way modules 2-4 do — it survives corruption
    # that defeats them — and before this it was the one module that would report
    # a clean "0 incremental updates" from a file it had never evaluated, while
    # the other three correctly recorded that they could not read it.
    error = (getattr(result, "metadata_error", None)
             or getattr(result, "font_error", None)
             or getattr(result, "action_error", None)
             or getattr(result, "unevaluable_reason", None)
             or getattr(result, "page_tree_error", None)
             or getattr(result, "content_error", None)
             or getattr(result, "embedded_image_error", None))
    if error:
        report.module_errors[name] = error

    # A module whose own error is set DID run, but did not get to answer, so the
    # progress stream says FAILED for the same reason `module_errors` files a
    # raised exception and a recorded error in one channel.
    notify(on_module, name, FAILED if error else DONE,
           error or _finding_note(report.flags_by_module.get(name)))


def _finding_note(flags: Optional[List[str]]) -> str:
    """The one-line tail a progress row shows. A COUNT and nothing weighted."""
    count = len(flags or [])
    return "no findings" if count == 0 else "%d finding(s)" % count


def _module1_flags(result: IncrementalUpdateReport) -> List[str]:
    """Module 1's findings as flag strings.

    Module 1 predates this vocabulary and reports its findings as typed fields —
    which is the better shape for its own consumers, and the reason this
    translation lives here rather than being pushed back into it. Parse errors
    are NOT translated: a file that would not parse is a problem with the
    reading, not a finding about the document, and mixing the two would put
    "this file is truncated" beside "this file was edited after signing".
    """
    flags: List[str] = []
    if result.update_after_signature:
        flags.append("UPDATE_AFTER_SIGNATURE")
    if result.redaction_overlay_revisions:
        flags.append("REDACTION_OVERLAY_PATTERN")
    if result.incremental_update_count > 0:
        # Not suspicious on its own — ordinary editing produces it. Recorded as
        # a finding because it is the context every other module 1 finding is
        # read against, and its absence is equally informative.
        flags.append("INCREMENTAL_UPDATES_PRESENT")
    return flags
