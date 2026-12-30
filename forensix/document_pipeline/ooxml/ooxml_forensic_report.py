"""
ooxml_forensic_report.py — Phase 21 integration. All three modules, one report.
================================================================================
Runs the three OOXML forensic modules over one package and returns their findings
in a single structured object:

  1. relationship_graph_audit    the package's own wiring: orphaned targets,
                                 unreferenced parts, rId gaps, and the two
                                 findings only a raw-ZIP read can reach
  2. ooxml_metadata_crosscheck   core.xml vs app.xml vs the ZIP entry timestamps
  3. rsid_discontinuity          Word editing sessions            (DOCX ONLY)

Deliberately the same shape as document_pipeline/pdf/pdf_forensic_report.py, so
a later layer can consume either without knowing which format it is looking at.
Everything that layer relies on is stated below.

SEQUENTIAL, DELIBERATELY
------------------------
No threading, no multiprocessing. All three modules open the same ZIP and two of
them read it twice; parallelising three sub-second analyses would buy nothing
measurable and would make a failure in one arrive without a stack that says
which. TestSequentialExecution fails on any concurrency primitive appearing in
this module.

THIS LAYER DOES NOT DECIDE ANYTHING
-----------------------------------
It aggregates, it does not synthesise. No combined score, no verdict, and NO
FLATTENED FLAG LIST. `flags_by_module` is a dict keyed by module name, never a
single list, because a flat list invites `len(flags)` as a severity proxy and
that arithmetic is wrong in both directions: module 1's
PART_ABSENT_FROM_CENTRAL_DIRECTORY and module 2's MALFORMED_DATE_FIELD are not
worth the same, and module 3 contributes nothing at all for two of the three
formats it is handed. Weighing them is document_pipeline/verdict_classifier.py's
job, with the evidence in front of it.

TWO VIEWS OF SIGNAL STRENGTH, AND WHY BOTH EXIST
-------------------------------------------------
This is the one place the OOXML pipeline genuinely differs in shape from the PDF
one, so it is worth being explicit rather than quietly picking a side.

The PDF modules declare strength PER MODULE — `metadata_crosscheck: medium` — and
pdf_forensic_report.SIGNAL_STRENGTH_BY_MODULE is the whole story there. The three
OOXML modules each declare it PER FLAG, and that is strictly more information:
module 2 emits MODIFIED_BEFORE_CREATED at `high` and MALFORMED_DATE_FIELD at
`low`, and no single word describes that module honestly. Collapsing to one word
per module would either promote a corrupt date field to an arithmetic
impossibility or demote the impossibility to a corrupt field, and both are wrong
answers to a question that did not need to be asked.

So both views are published:

  signal_strength_by_module  SHAPE PARITY with the PDF report. Each value is the
                             strongest strength that module CAN emit — a static
                             declaration of the module's ceiling, not a
                             measurement of this file. It is safe to read as
                             "how much attention this module's findings can
                             ever deserve" and unsafe to read as anything about
                             the document in hand.
  signal_strength_by_flag    The precise per-module, per-flag map, copied
                             straight from the modules' own constants. This is
                             what verdict_classifier consumes; a consumer that
                             uses the per-module view to weigh an individual
                             finding will over- or under-state it.

The ceiling is DERIVED from the per-flag maps rather than typed out again, so a
module that adds a `high` finding cannot leave a stale `medium` here.

FAILURE ISOLATION
-----------------
Each module runs inside its own guard. All three are written not to raise, but
that is a property of today's code and this layer outlives it: one module
meeting a package it cannot handle must not cost the report the other two
modules' findings. Failures land in `module_errors` keyed by module name, and
the report is still returned. Tested by making a module raise, not by trusting
that it does not.

NO TIMESTAMP. A generated-at field would make two runs over one file produce
different bytes, which breaks diffing a report against a stored one — the exact
operation a forensic workflow performs. Whatever calls this can timestamp the
result; the analysis itself is a pure function of the file.
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from document_pipeline.module_progress import (
    DONE, FAILED, RUNNING, ModuleProgress, notify,
)
from document_pipeline.embedded_image_analysis import (
    EMBEDDED_IMAGE_SIGNAL_STRENGTH,
    EmbeddedImageReport,
    analyze_embedded_images,
)
from document_pipeline.ooxml.metadata_crosscheck import (
    METADATA_SIGNAL_STRENGTH,
    OoxmlMetadataReport,
    crosscheck_ooxml_metadata,
)
from document_pipeline.ooxml.relationship_graph_audit import (
    SIGNAL_STRENGTH as RELATIONSHIP_SIGNAL_STRENGTH,
    RelationshipGraphReport,
    audit_relationship_graph,
)
from document_pipeline.ooxml.rsid_discontinuity import (
    RSID_SIGNAL_STRENGTH,
    RsidReport,
    analyze_rsid_discontinuity,
)

# The order the modules run in, and the order they appear in the report. Module 1
# first because the relationship graph is the structural context every other
# finding is read against — a metadata disagreement inside a package whose wiring
# is already broken means something different from one inside an intact package.
# Module 4 runs LAST, and last for a reason that is not arbitrary: it is the
# only module here that reads CONTENT rather than the package's bookkeeping, and
# it is the only one whose cost is not sub-second. The three structural modules
# have already delivered their findings by the time it starts, so a slow or
# failed image analysis costs the report nothing that was already established.
MODULE_ORDER = ("relationship_graph_audit", "ooxml_metadata_crosscheck",
                "rsid_discontinuity", "embedded_image_analysis")

# Per-module, per-flag strength, copied from each module's own constant so there
# is exactly one place a finding's weight is written down — the module that
# raises it. See the docstring for why this is the map a consumer should use.
SIGNAL_STRENGTH_BY_FLAG: Dict[str, Dict[str, str]] = {
    "relationship_graph_audit": dict(RELATIONSHIP_SIGNAL_STRENGTH),
    "ooxml_metadata_crosscheck": dict(METADATA_SIGNAL_STRENGTH),
    "rsid_discontinuity": dict(RSID_SIGNAL_STRENGTH),
    # Cross-format: the same two flags, at the same strengths, in all three
    # aggregators. Copied from the one module that owns them, so a
    # re-measurement of the gate has exactly one place to land.
    "embedded_image_analysis": dict(EMBEDDED_IMAGE_SIGNAL_STRENGTH),
}

# Ordered weakest to strongest. Strings throughout — a later severity layer must
# weigh these itself and must not find arithmetic already done here.
STRENGTH_ORDER = ("informational", "low", "medium", "high")


def _ceiling(per_flag: Dict[str, str]) -> str:
    """The strongest strength a module can emit.

    DERIVED, never typed out a second time: a module that grows a `high` finding
    must not be able to leave a stale `medium` in this file. A module that
    declares no flags at all has no ceiling above `informational`, which is the
    honest answer rather than a guess.
    """
    if not per_flag:
        return "informational"
    return max(per_flag.values(), key=STRENGTH_ORDER.index)


# Shape parity with pdf_forensic_report.SIGNAL_STRENGTH_BY_MODULE. Each value is
# the module's CEILING — what its findings can ever be worth — and says nothing
# about the file in hand. Read signal_strength_by_flag to weigh an actual finding.
SIGNAL_STRENGTH_BY_MODULE: Dict[str, str] = {
    name: _ceiling(SIGNAL_STRENGTH_BY_FLAG[name]) for name in MODULE_ORDER
}


@dataclass
class OoxmlForensicReport:
    """Three modules' findings over one OOXML package. Aggregation only."""
    path: str
    relationships: Optional[RelationshipGraphReport] = None
    metadata: Optional[OoxmlMetadataReport] = None
    rsid: Optional[RsidReport] = None
    embedded_images: Optional[EmbeddedImageReport] = None
    flags_by_module: Dict[str, List[str]] = field(default_factory=dict)
    informational_by_module: Dict[str, List[str]] = field(default_factory=dict)
    signal_strength_by_module: Dict[str, str] = field(default_factory=dict)
    signal_strength_by_flag: Dict[str, Dict[str, str]] = field(default_factory=dict)
    module_errors: Dict[str, str] = field(default_factory=dict)
    modules_run: List[str] = field(default_factory=list)

    @property
    def total_finding_count(self) -> int:
        """How many findings exist, across all modules.

        A COUNT, not a score. Deliberately not weighted and deliberately not
        called anything that sounds like one — two rId gaps from module 1 do not
        outrank one MODIFIED_BEFORE_CREATED from module 2, and this number must
        never be used as though they did.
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


def analyze_ooxml(path: str,
                  on_module: Optional[ModuleProgress] = None
                  ) -> OoxmlForensicReport:
    """Run all three OOXML forensic modules over `path`, in order.

    Never raises: a module that fails is recorded in `module_errors` and the
    other two still deliver. Returns findings only — no verdict, no score.

    `on_module` is READ-ONLY PROGRESS REPORTING and changes nothing about what is
    detected — see document_pipeline/module_progress.py. Omitting it (every
    existing caller) leaves this function's behaviour identical.
    """
    report = OoxmlForensicReport(path=path)
    report.signal_strength_by_module = dict(SIGNAL_STRENGTH_BY_MODULE)
    report.signal_strength_by_flag = {
        name: dict(flags) for name, flags in SIGNAL_STRENGTH_BY_FLAG.items()
    }

    # Module functions are looked up on the MODULE (`_MODULE_FUNCTIONS` is built
    # per call from globals) rather than captured at import time, so a test can
    # monkeypatch one of them to prove failure isolation is real.
    _run(report, "relationship_graph_audit", audit_relationship_graph, path,
         attr="relationships", flags="flags", error_attr="parse_error",
         on_module=on_module)
    _run(report, "ooxml_metadata_crosscheck", crosscheck_ooxml_metadata, path,
         attr="metadata", flags="metadata_flags", error_attr="metadata_error",
         on_module=on_module)
    _run(report, "rsid_discontinuity", analyze_rsid_discontinuity, path,
         attr="rsid", flags="rsid_flags", error_attr="rsid_error",
         on_module=on_module)
    _run(report, "embedded_image_analysis", analyze_embedded_images, path,
         attr="embedded_images", flags="embedded_image_flags",
         error_attr="embedded_image_error", on_module=on_module)
    return report


def _run(report: OoxmlForensicReport, name: str, fn: Callable[[str], Any],
         path: str, attr: str, flags: str, error_attr: str,
         on_module: Optional[ModuleProgress] = None) -> None:
    """Run one module under its own guard and file its output.

    The guard is not decoration. All three modules are written not to raise, but
    that is a property of today's code, and one module meeting a package it
    cannot handle must not cost the report the other two modules' findings.

    `fn` is re-read from this module's globals before it is called so that
    monkeypatching `ooxml_forensic_report.crosscheck_ooxml_metadata` actually
    changes what runs. Binding the import at call-argument time would make the
    isolation test pass against the real module and prove nothing.
    """
    fn = globals().get(fn.__name__, fn)
    notify(on_module, name, RUNNING)
    try:
        result = fn(path)
    except Exception as e:                                   # noqa: BLE001
        report.module_errors[name] = "%s: %s" % (type(e).__name__, e)
        notify(on_module, name, FAILED, "%s: %s" % (type(e).__name__, e))
        return

    setattr(report, attr, result)
    report.modules_run.append(name)
    report.flags_by_module[name] = list(getattr(result, flags, []) or [])

    informational = getattr(result, "informational", None)
    if informational:
        report.informational_by_module[name] = list(informational)

    # A module's own recorded error is a problem with the READING, not a finding
    # about the document. It is filed beside a raised exception because both mean
    # the same thing to a consumer — this module did not get to answer — and kept
    # out of flags_by_module for the same reason module 1 of the PDF pipeline
    # keeps parse errors out of its flag list.
    error = getattr(result, error_attr, None)
    if error:
        report.module_errors[name] = error

    # A module whose own error_attr is set DID run — it is in `modules_run` and
    # its flags are filed — but it did not get to answer, so the progress stream
    # says FAILED for the same reason `module_errors` files both cases together.
    notify(on_module, name, FAILED if error else DONE,
           error or _finding_note(report.flags_by_module.get(name)))


def _finding_note(flags: Optional[List[str]]) -> str:
    """The one-line tail a progress row shows. A COUNT and nothing weighted —
    see the module docstring on flags_by_module never being flattened."""
    count = len(flags or [])
    return "no findings" if count == 0 else "%d finding(s)" % count
