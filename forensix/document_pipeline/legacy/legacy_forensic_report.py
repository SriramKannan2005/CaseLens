"""
legacy_forensic_report.py — Phase 22 integration. All three modules, one report.
=================================================================================
Runs the legacy binary forensic modules over one CFBF container and returns their
findings in a single structured object:

  1. cfbf_parser         INFRASTRUCTURE. Runs first, emits no flags, and its
                         result is handed to the other two so the container is
                         read from disk ONCE.
  2. biff_extractor      BIFF8 records inside an .xls Workbook stream. XLS ONLY.
  3. ole_stream_audit    orphaned sectors and dangling directory entries. Applies
                         to every CFBF container, .doc and .ppt included.
  4. doc_content_audit   does the main content stream hold a document? DOC AND
                         PPT ONLY — the complement of biff_extractor's scope, and
                         Phase 26's answer to the last open item of the Phase 25
                         audit. Until it existed, a .doc or .ppt whose content
                         stream had been zeroed classified CLEAN.

Same shape as pdf_forensic_report.py and ooxml_forensic_report.py, so
verdict_classifier can consume any of the three without knowing which format it
is looking at: flags_by_module keyed by module name and never flattened,
per-module failure isolation, no timestamp, no verdict.

AN UNREADABLE DIRECTORY IS A CONTAINER FAILURE, NOT A CLEAN RESULT
-------------------------------------------------------------------
`cfbf_parser` is built to degrade gracefully: it records what it could not read
in `header_notes` / `structural_notes` and returns, rather than raising. That is
right for a forensic reader — a container an analyst pointed this at deliberately
must still yield whatever it holds. But graceful degradation at the parser is
INDISTINGUISHABLE FROM SUCCESS at the verdict layer unless this module says
otherwise, and until Phase 25 it did not.

MEASURED, and latent since Phase 22: a truncated .xls swept at twelve truncation
points from 5% to 95% read ZERO directory entries and found no root entry at
every one of them, set no `parse_error`, and classified CLEAN. The byte-identical
damage class in the OOXML pipeline classifies UNDETERMINED, and legacy's own
not-a-CFBF path already did too — only this one disagreed.

The false-clean is not even the worst of it. MEASURED at 95-99% truncation, where
the directory sector lands just past the end of the file: zero entries were read,
so NOTHING claimed any sector, so `ole_stream_audit` reported the whole 88-sector
file as one orphaned run and the container classified TAMPER_SUSPECTED. Both
outcomes are the same bug — a finding derived from an empty read — and they point
in opposite directions, which is why the fix cannot be a flag. A flag says
"something is wrong with this document". The honest statement is "this document
could not be read", and in this pipeline that is `container_error`, which
`verdict_classifier` turns into UNDETERMINED.

WHY `container_error` AND NOT A FLAG IN ole_stream_audit. Both were available:
the audit module already holds the entry list and could raise its own finding
from it. It must not, for a reason that is about meaning rather than plumbing —
`verdict_classifier` maps every flag onto a tampering tier, and an unreadable
container is an ABSENCE of evidence, not evidence. UNDETERMINED exists precisely
for this and is documented there as "NOT the same as CLEAN". Putting it in
`container_error` also keeps the signal in the same field the OOXML and PDF
pipelines' container-level failures land in, so a consumer needs one rule.

AND IT SHORT-CIRCUITS, unlike the pre-existing `container.parse_error` path.
Running the modules against an empty directory is what manufactured the 88-sector
orphan above. `flags_by_module` would still carry that finding even though the
verdict is UNDETERMINED, and the Document tab renders flags directly — so a file
that could not be read would show a tampering flag on screen under an
UNDETERMINED badge. The parser's notes are attached BEFORE the return, so the
report still says why.

THE PARSE IS SHARED, AND THAT IS A DELIBERATE DIFFERENCE
---------------------------------------------------------
The PDF and OOXML aggregators hand each module a PATH and let it open the file
itself. This one parses the container once and passes the result down. Two
reasons, and the second is the real one:

  cost      a CFBF parse walks the FAT, the DIFAT, the MiniFAT and the whole
            directory tree. Doing it three times is three times the work for an
            identical answer.
  CONSISTENCY  more importantly, both modules make findings about the SAME
            structural reading. If each parsed independently, a module could in
            principle report an orphan against one view of the FAT while another
            reported clean against a second view of it, and the report would
            contain two findings that cannot both be about the same file. One
            parse means one account of the container, which is the only way the
            findings compose.

The cost is that a failure in the shared parse affects both modules — but that
is honest rather than hidden: an unparseable container genuinely gives neither
module anything to say, and `container_error` records it once instead of twice.
Both modules still accept a path and parse it themselves when called directly;
the sharing is an optimisation of this layer, not a coupling in theirs.

MODULE 1 IS NOT IN flags_by_module, BY DESIGN
----------------------------------------------
cfbf_parser is infrastructure and emits no flags — the same relationship module 4
has to pdf_forensic_report, where `embedded_action_scan` contributes
`informational` only. Its header and structural notes are carried in
`informational_by_module` so an analyst can see what the reading itself said,
and a runtime assertion pins that it never grew a flag field. See
`CONTRIBUTES_NO_FLAGS`.

SEQUENTIAL, DELIBERATELY. No threading, no multiprocessing.

NO TIMESTAMP. Two runs over one file must produce identical bytes, because
diffing a report against a stored one is what a forensic workflow actually does.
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
from document_pipeline.legacy.biff_extractor import (
    BIFF_SIGNAL_STRENGTH,
    BiffReport,
    analyze_biff,
)
from document_pipeline.legacy.cfbf_parser import (
    TYPE_ROOT,
    CfbfContainer,
    looks_like_cfbf,
    parse_cfbf,
)
from document_pipeline.legacy.doc_content_audit import (
    DOC_CONTENT_SIGNAL_STRENGTH,
    DocContentReport,
    audit_document_content,
)
from document_pipeline.legacy.ole_stream_audit import (
    OLE_SIGNAL_STRENGTH,
    OleStreamAuditReport,
    audit_ole_streams,
)

# cfbf_parser is a measurement layer. This is the same contract
# CONTRIBUTES_TO_TAMPER_SEVERITY gives embedded_action_scan in the PDF pipeline,
# and analyze_legacy() asserts on it at runtime.
CONTRIBUTES_NO_FLAGS = True

# The order the modules run in, and the order they appear in the report. The
# parser is not in this tuple: it is infrastructure that runs before all of them
# and contributes no findings.
# The two content modules are MUTUALLY EXCLUSIVE by format — biff_extractor is
# .xls-only, doc_content_audit is .doc/.ppt-only — so exactly one of them is
# applicable to any given container and the other reports why it is not. That is
# the same shape the OOXML report has with rsid_discontinuity, which is DOCX
# ONLY, and it is why neither is allowed to grow into the other's format.
# Module 4 runs LAST: it is the only module here that reads pixels rather than
# structure, and the only one whose cost is not sub-second. The three structural
# modules have already delivered by the time it starts.
MODULE_ORDER = ("biff_extractor", "doc_content_audit", "ole_stream_audit",
                "embedded_image_analysis")

SIGNAL_STRENGTH_BY_FLAG: Dict[str, Dict[str, str]] = {
    "biff_extractor": dict(BIFF_SIGNAL_STRENGTH),
    "doc_content_audit": dict(DOC_CONTENT_SIGNAL_STRENGTH),
    "ole_stream_audit": dict(OLE_SIGNAL_STRENGTH),
    # Cross-format: the same two flags, at the same strengths, as the PDF and
    # OOXML reports carry. One module owns them.
    "embedded_image_analysis": dict(EMBEDDED_IMAGE_SIGNAL_STRENGTH),
}

STRENGTH_ORDER = ("informational", "low", "medium", "high")


def _ceiling(per_flag: Dict[str, str]) -> str:
    """The strongest strength a module can emit. DERIVED, never typed out twice."""
    if not per_flag:
        return "informational"
    return max(per_flag.values(), key=STRENGTH_ORDER.index)


# Shape parity with the PDF report's SIGNAL_STRENGTH_BY_MODULE. Each value is the
# module's CEILING — what its findings can ever be worth — and says nothing about
# the file in hand. Weigh an individual finding with signal_strength_by_flag.
SIGNAL_STRENGTH_BY_MODULE: Dict[str, str] = {
    name: _ceiling(SIGNAL_STRENGTH_BY_FLAG[name]) for name in MODULE_ORDER
}


@dataclass
class LegacyForensicReport:
    """Findings over one legacy binary container. Aggregation only, no verdict."""
    path: str
    format: Optional[str] = None
    is_cfbf: bool = False
    container: Optional[CfbfContainer] = None
    biff: Optional[BiffReport] = None
    content: Optional[DocContentReport] = None
    streams: Optional[OleStreamAuditReport] = None
    embedded_images: Optional[EmbeddedImageReport] = None
    flags_by_module: Dict[str, List[str]] = field(default_factory=dict)
    informational_by_module: Dict[str, List[str]] = field(default_factory=dict)
    signal_strength_by_module: Dict[str, str] = field(default_factory=dict)
    signal_strength_by_flag: Dict[str, Dict[str, str]] = field(default_factory=dict)
    module_errors: Dict[str, str] = field(default_factory=dict)
    modules_run: List[str] = field(default_factory=list)
    container_error: Optional[str] = None

    @property
    def total_finding_count(self) -> int:
        """A COUNT, not a score. Two BIFF findings do not outrank one orphaned
        chain, and this number must never be used as though they did."""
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


def analyze_legacy(path: str,
                   on_module: Optional[ModuleProgress] = None
                   ) -> LegacyForensicReport:
    """Run the legacy binary forensic modules over `path`, in order.

    Never raises. A module that fails is recorded in `module_errors` and the
    other still delivers. Returns findings only — no verdict, no score.

    `on_module` is READ-ONLY PROGRESS REPORTING and changes nothing about what is
    detected — see document_pipeline/module_progress.py.

    NOTE FOR A PROGRESS CONSUMER: the three early returns above the `_run` calls
    (not a CFBF container, an unreadable directory, a failed header parse) emit
    NOTHING, because no module ran. A row that never reported is a module that
    never ran, and reconciling that against `modules_run` is the consumer's job —
    see `document_pipeline_runner.module_states`. Emitting a synthesised event
    from a branch that was not taken would be a fabrication.
    """
    assert CONTRIBUTES_NO_FLAGS is True, (
        "cfbf_parser changed its contract; legacy_forensic_report assumes it "
        "contributes no findings")

    report = LegacyForensicReport(path=path)
    report.signal_strength_by_module = dict(SIGNAL_STRENGTH_BY_MODULE)
    report.signal_strength_by_flag = {
        name: dict(flags) for name, flags in SIGNAL_STRENGTH_BY_FLAG.items()
    }
    report.format = _format_of(path)

    # ROUTED BY CONTENT, NOT BY EXTENSION. A renamed .xlsx must not be handed to
    # a CFBF reader, and a legacy container with the wrong name must not be
    # refused. This is the same rule the UI's file picker applies.
    try:
        container = parse_cfbf(path)
    except Exception as e:                                   # noqa: BLE001
        report.container_error = "%s: %s" % (type(e).__name__, e)
        return report

    report.container = container
    report.is_cfbf = container.is_cfbf

    # The parser's own account of the reading, attached BEFORE any early return
    # so that a container this module refuses to audit still says why it refused.
    notes = list(container.header_notes) + list(container.structural_notes)
    if notes:
        report.informational_by_module["cfbf_parser"] = notes

    if not container.is_cfbf:
        report.container_error = container.parse_error or "not a CFBF container"
        return report

    unreadable = _directory_unreadable(container)
    if unreadable is not None:
        # SHORT-CIRCUITS. See the module docstring: running the modules against
        # an empty directory manufactures findings out of the failure — measured,
        # a 99%-truncated file reported its entire 88-sector body as one orphaned
        # run, because nothing was left to claim any sector.
        report.container_error = unreadable
        return report

    if container.parse_error:
        # The container parsed far enough to be usable but something failed
        # afterwards. Recorded once, here, rather than separately by each module.
        # Deliberately does NOT short-circuit: the directory was read, so both
        # modules have a real structural account to work from.
        report.container_error = container.parse_error

    _run(report, "biff_extractor", analyze_biff, path, container,
         attr="biff", flags="biff_flags", error_attr="biff_error",
         on_module=on_module)
    _run(report, "doc_content_audit", audit_document_content, path, container,
         attr="content", flags="content_flags", error_attr="content_error",
         on_module=on_module)
    _run(report, "ole_stream_audit", audit_ole_streams, path, container,
         attr="streams", flags="ole_flags", error_attr="ole_error",
         on_module=on_module)
    # Module 4. The container it is handed is the one already parsed above, so
    # the pictures are read without a second full pass over the file — the same
    # arrangement doc_content_audit has.
    _run(report, "embedded_image_analysis", analyze_embedded_images, path,
         container, attr="embedded_images", flags="embedded_image_flags",
         error_attr="embedded_image_error", on_module=on_module)
    return report


def _directory_unreadable(container: CfbfContainer) -> Optional[str]:
    """Why this container's directory cannot be audited, or None if it can.

    TWO CONDITIONS, one principle: nothing downstream of a directory that was not
    read is trustworthy, in either direction.

      NO ENTRIES AT ALL       the directory chain ran off the end of the file, so
                              there is no account of what the container holds.
                              Every allocated sector then looks unclaimed.
      NO ROOT ENTRY           the entries were read but slot 0 is not a root
                              storage, so the red-black tree has no starting
                              point. `reachable_from_root` is then False for
                              EVERY entry by default rather than by observation,
                              and the mini-stream sector list — which lives on
                              the root entry — is empty, so every mini stream
                              resolves against nothing.

    The second condition is why this is not simply `if not container.entries`.
    MEASURED on a container whose root entry was re-typed as an ordinary stream:
    all entries read fine, and ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE was raised
    for every one of them — a finding produced entirely by a tree walk that could
    not start. That is the same manufactured-finding failure as the empty read,
    arriving by a different route.

    NOT A JUDGEMENT ABOUT THE DOCUMENT. This says the reading failed. Whether the
    file was truncated, tampered with, or was never a well-formed container is a
    question this module deliberately does not answer, because it cannot.

    MEASURED against every real writer on record — xlwt (two shapes), Excel 2016,
    Word 2016 and PowerPoint 2016 COM — all five produce a root entry and between
    2 and 6 entries. `TestContainerReadability` re-measures rather than assuming.
    """
    if not container.entries:
        return ("the directory could not be read: no entries were recovered, so "
                "the container has no account of its own contents")
    if not any(e.entry_type == TYPE_ROOT for e in container.entries):
        return ("the directory has no root storage entry, so its tree cannot be "
                "walked and no reachability finding derived from it would be real")
    return None


def _format_of(path: str) -> Optional[str]:
    """The format an extension claims. A CLAIM, not a determination.

    Recorded so a mismatch between what the name says and what the bytes say is
    visible in the report; `is_cfbf` is the determination.
    """
    import os

    return {".doc": "doc", ".dot": "doc", ".xls": "xls", ".xlt": "xls",
            ".xla": "xls", ".ppt": "ppt", ".pot": "ppt"}.get(
                os.path.splitext(path)[1].lower())


def _run(report: LegacyForensicReport, name: str, fn: Callable[..., Any],
         path: str, container: CfbfContainer, attr: str, flags: str,
         error_attr: str,
         on_module: Optional[ModuleProgress] = None) -> None:
    """Run one module under its own guard and file its output.

    The guard is not decoration. Both modules are written not to raise, but that
    is a property of today's code, and one module meeting a container it cannot
    handle must not cost the report the other's findings.

    `fn` is re-read from this module's globals before it is called so a test can
    monkeypatch one and prove the isolation is real; binding the import at
    call-argument time would make that test pass against the real module.
    """
    fn = globals().get(fn.__name__, fn)
    notify(on_module, name, RUNNING)
    try:
        result = fn(path, container)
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
    # about the document, so it goes beside a raised exception rather than into
    # flags_by_module.
    error = getattr(result, error_attr, None)
    if error:
        report.module_errors[name] = error

    # A module whose own error is set DID run, but did not get to answer, so the
    # progress stream says FAILED for the same reason `module_errors` files both
    # cases in one channel.
    notify(on_module, name, FAILED if error else DONE,
           error or _finding_note(report.flags_by_module.get(name)))


def _finding_note(flags: Optional[List[str]]) -> str:
    """The one-line tail a progress row shows. A COUNT and nothing weighted."""
    count = len(flags or [])
    return "no findings" if count == 0 else "%d finding(s)" % count


def is_legacy_binary(path: str) -> bool:
    """Should this file be routed to the legacy pipeline? BY CONTENT."""
    return looks_like_cfbf(path)
