"""
document_pipeline_runner.py — Phase 23. The document orchestration path.
=========================================================================
Routes a document to its format's forensic report, derives one verdict from it,
and — separately — consults metadata_analyst about the document's own metadata.

WHY THIS IS A SEPARATE FUNCTION AND NOT A BRANCH INSIDE run_pipeline
=====================================================================
THIS IS THE TASK 5 ROUTING FORK, and it is the one decision here that touches
orchestration, so it is argued in full.

`core.pipeline.PIPELINE_STEPS` is the single source of BOTH the order of the
GUI's step checklist and its "Step N/6" numbering — that is stated in CLAUDE.md
and pinned by tests/test_pipeline_steps.py, which exists because a step's index
and its label drifting apart was a real bug. A document has no ELA heatmap, no
Grad-CAM attention map and no CNN. Making `run_pipeline` polymorphic would mean
one of:

  (a) keeping the six image steps and reporting three of them SKIPPED for every
      document — a permanent "Grad-CAM: skipped" row on a .docx, which describes
      the tool's history rather than the file;
  (b) making PIPELINE_STEPS depend on the input, which breaks the single-source
      property the numbering and the drift test both rest on;
  (c) branching inside each of the six stages, which puts document logic inside
      functions whose names and tests are all about images.

So documents get their own function with their own step list. The cost is one
more entry point for the GUI to call; the benefit is that the image path is not
touched at all, and `run_pipeline`'s six steps still mean exactly what
tests/test_pipeline_steps.py says they mean.

ROUTING IS BY MAGIC BYTES, NEVER BY EXTENSION
----------------------------------------------
`detect_format` reads the first bytes of the file. A .docx renamed to .xls is a
ZIP and must go to the OOXML pipeline; a legacy container named .txt must still
be read as CFBF. The extension is recorded as a CLAIM alongside the
determination so a disagreement between them is visible rather than silent.

TWO VERDICTS, DELIBERATELY NOT MERGED
--------------------------------------
`document_verdict` comes from document_pipeline/verdict_classifier.py and is
derived from STRUCTURAL findings only. The specialist's opinion is carried
beside it under `llm`, and the two are NEVER combined.

That is not caution for its own sake. severity_max was validated against IMAGE
findings (Phase 11, n=64, McNemar p=0.0391) and its inputs are specialist votes
in the six-value image verdict vocabulary. A document's structural findings are
not votes, are not in that vocabulary, and have never been in a draw that
measured that rule. Feeding them into severity_max would change a validated
arbitration on the strength of no measurement at all — and would do it silently,
because the rule would still run and still produce an answer.

The consequence a reader should hold onto: the document verdict is the one that
describes the file's structure. The specialist reads only the metadata, which is
one of the weakest things about a document, and a clean metadata read means
nothing about whether the container was tampered with.
"""

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.logging import get_logger

log = get_logger(__name__)

# The step list for a DOCUMENT run. Deliberately its own tuple rather than a
# filtered view of PIPELINE_STEPS — see the module docstring. Same shape, so a
# front-end can render either with one widget.
DOCUMENT_PIPELINE_STEPS = (
    ("route", "Format detection — magic bytes"),
    ("analyse", "Structural forensic modules"),
    ("verdict", "Verdict classification"),
    ("reasoning", "LLM metadata specialist"),
)

_DOC_STEP_INDEX = {key: i for i, (key, _) in
                   enumerate(DOCUMENT_PIPELINE_STEPS, start=1)}
_DOC_STEPS = len(DOCUMENT_PIPELINE_STEPS)

# Magic byte signatures. Content, not extension.
_ZIP_MAGIC = b"PK\x03\x04"
_CFBF_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PDF_MAGIC = b"%PDF-"

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".xlsx", ".pptx", ".docm", ".xlsm",
                        ".pptm", ".doc", ".xls", ".ppt", ".dot", ".xlt", ".pot")


@dataclass
class DocumentAnalysis:
    """Everything a document run produced. Display-driving orchestration only."""
    path: str
    format_family: Optional[str] = None
    claimed_extension: Optional[str] = None
    extension_matches_content: Optional[bool] = None
    report: Any = None
    verdict: Any = None
    llm: Optional[Dict[str, Any]] = None
    flags_by_module: Dict[str, List[str]] = field(default_factory=dict)
    document_metadata: Optional[Dict[str, Any]] = None
    # Part C. Advisory only: never a vote, never a flag, never a verdict.
    # See specialists/document_advisors.py for why the gate is the absence of
    # the wire rather than a check on it.
    advisory_specialists: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    elapsed_seconds: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "format_family": self.format_family,
            "claimed_extension": self.claimed_extension,
            "extension_matches_content": self.extension_matches_content,
            "report": self.report.to_dict() if hasattr(self.report, "to_dict")
            else None,
            "verdict": self.verdict.to_dict() if hasattr(self.verdict, "to_dict")
            else None,
            "llm": self.llm,
            "flags_by_module": self.flags_by_module,
            "document_metadata": self.document_metadata,
            "advisory_specialists": self.advisory_specialists,
            "error": self.error,
        }


def detect_format(path: str) -> Optional[str]:
    """Which document pipeline owns this file. BY CONTENT.

    Returns "pdf", "ooxml", "legacy_binary", or None.

    A renamed file must not silently misroute, which is the whole reason this
    reads bytes. Note the asymmetry that makes extension-based routing actively
    dangerous here: a ZIP and a CFBF container are BOTH plausible things to name
    ".xls", and only one of them can be parsed by a CFBF reader.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return None
    return _routed(head)


def _routed(head: bytes) -> Optional[str]:
    """Which pipeline owns a file starting with these bytes. The signature table
    itself, shared by detect_format and unroutable_reason so the two can never
    disagree about what counts as recognised."""
    if head.startswith(_PDF_MAGIC):
        return "pdf"
    if head.startswith(_ZIP_MAGIC):
        return "ooxml"
    if head.startswith(_CFBF_MAGIC):
        return "legacy_binary"
    return None


def unroutable_reason(path: str) -> Optional[str]:
    """WHY this file has no format — and only what was actually observed.

    Returns None for anything `detect_format` can route, and otherwise one of
    four answers. The distinction this draws is the whole point:

      a DIRECTORY            nothing was read from it
      COULD NOT BE OPENED    permissions, a vanished file, a dropped share.
                             NOTHING about the contents is known.
      EMPTY                  zero bytes. There is nothing there to have a
                             signature, so nothing was rejected.
      BAD SIGNATURE          opened, read, and the first bytes are not one this
                             pipeline handles. THE ONLY ONE OF THE FOUR
                             ENTITLED TO DESCRIBE THE CONTENT.

    Previously all four were reported as the last, so a file that vanished
    between being picked and being run was told it "does not begin with a PDF,
    ZIP or CFBF signature" — a claim about bytes this process never obtained. In
    a pipeline whose central promise is that it routes on content and never on
    names, that is the one sentence it must not get wrong.

    WHY THIS IS SEPARATE FROM `detect_format` RATHER THAN A WIDER RETURN TYPE.
    detect_format answers one question — can this be routed — and for all four
    cases the answer is honestly no. Its `Optional[str]` is compared against
    None by callers including the Document tab's file picker, and widening it
    would change a contract that is not wrong. The reason is a second question,
    asked only when the first has already answered no, and it costs one open of
    eight bytes.

    THE ANSWERS MIRROR THE DOCUMENT TAB'S (commit 569822f) DELIBERATELY. Two
    surfaces describing one file two different ways is the class of bug Phase 18
    removed from the image path, and a test pins the two against each other. The
    UI still carries its own copy of this logic; collapsing it onto this function
    is a UI change and is left for that.
    """
    if os.path.isdir(path):
        return ("that path is a DIRECTORY, not a file; nothing was read from it "
                "and no format was determined")
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError as e:
        return ("the file could not be opened, so nothing about its contents is "
                "known - including whether it is a document at all (%s: %s). A "
                "file on a disconnected share, one held open exclusively by "
                "another program, or one whose permissions have changed all look "
                "like this" % (type(e).__name__, e))
    if not head:
        return ("the file is EMPTY - zero bytes were read from it, so there is "
                "no signature to reject and nothing to analyse")
    if _routed(head) is not None:
        return None
    return ("the file does not begin with a PDF, ZIP or CFBF signature (first "
            "bytes: %s)" % " ".join("%02X" % b for b in head))


def is_supported_document(path: str) -> bool:
    """Can this file be analysed by the document pipeline at all? By content."""
    return detect_format(path) is not None


def _claimed_family(path: str) -> Optional[str]:
    extension = os.path.splitext(path)[1].lower()
    if extension == ".pdf":
        return "pdf"
    if extension in (".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm"):
        return "ooxml"
    if extension in (".doc", ".xls", ".ppt", ".dot", ".xlt", ".pot"):
        return "legacy_binary"
    return None


def analyze_document(
    path: str,
    *,
    skip_llm: bool = False,
    on_status: Optional[Callable[[str], None]] = None,
    on_step: Optional[Callable[[Any], None]] = None,
    on_module: Optional[Callable[[str, str, str], None]] = None,
) -> DocumentAnalysis:
    """Route, analyse, classify, and optionally consult the metadata specialist.

    Never raises. A file that cannot be routed or read comes back with `error`
    set and an UNDETERMINED verdict — which is deliberately not the same as a
    clean one.

    `on_module` reports PER-MODULE progress inside step 2 of the four. It is
    read-only instrumentation — see document_pipeline/module_progress.py — and
    nothing about the analysis changes when it is omitted. The four-step
    `on_step` stream is UNCHANGED; this is finer detail underneath step 2, not a
    replacement for it, so a front-end can take either or both.
    """
    started = time.time()
    analysis = DocumentAnalysis(path=path)
    analysis.claimed_extension = os.path.splitext(path)[1].lower() or None
    status = on_status or (lambda _m: None)

    # ── 1. Route ────────────────────────────────────────────────────────────
    _step(on_step, "route", "RUNNING")
    status("Detecting document format...")
    family = detect_format(path)
    analysis.format_family = family
    claimed = _claimed_family(path)
    analysis.extension_matches_content = (
        None if claimed is None or family is None else claimed == family)

    if family is None:
        # The REASON, not a single sentence covering four different situations.
        # A file that vanished and a file that is genuinely not a document are
        # both unroutable and are not the same finding.
        analysis.error = ("not a supported document: %s"
                          % (unroutable_reason(path) or "no format determined"))
        analysis.verdict = _undetermined(analysis.error)
        _step(on_step, "route", "FAILED", analysis.error)
        analysis.elapsed_seconds = round(time.time() - started, 3)
        return analysis

    if analysis.extension_matches_content is False:
        # A finding about the FILE, surfaced immediately. Recorded rather than
        # corrected: the content decides where it goes, and the disagreement is
        # information the analyst should have.
        log.warning("%s: extension claims %s, content is %s",
                    path, claimed, family)
    _step(on_step, "route", "DONE", family)

    # ── 2. Structural modules ───────────────────────────────────────────────
    _step(on_step, "analyse", "RUNNING")
    status("Running %s forensic modules..." % family)
    try:
        analysis.report = _run_modules(family, path, on_module)
    except Exception as e:                                   # noqa: BLE001
        analysis.error = "%s: %s" % (type(e).__name__, e)
        analysis.verdict = _undetermined(analysis.error)
        _step(on_step, "analyse", "FAILED", analysis.error)
        analysis.elapsed_seconds = round(time.time() - started, 3)
        return analysis

    analysis.flags_by_module = dict(
        getattr(analysis.report, "flags_by_module", {}) or {})
    _step(on_step, "analyse", "DONE",
          "%d finding(s)" % sum(len(v) for v in analysis.flags_by_module.values()))

    # ── 3. Verdict ──────────────────────────────────────────────────────────
    _step(on_step, "verdict", "RUNNING")
    status("Classifying...")
    from document_pipeline.verdict_classifier import classify

    analysis.verdict = classify(analysis.report)
    _step(on_step, "verdict", "DONE", analysis.verdict.verdict.value)

    # ── 4. The metadata specialist ──────────────────────────────────────────
    from document_pipeline.metadata_backends import extract_document_metadata

    metadata = extract_document_metadata(analysis.report)
    analysis.document_metadata = metadata.to_dict()

    # CaseLens copy: the language model specialists, local and cloud, are not part of this copy.
    # `skip_llm` is accepted and ignored, so they can never be called.
    _step(on_step, "reasoning", "SKIPPED", "not in this copy")
    analysis.elapsed_seconds = round(time.time() - started, 3)
    return analysis


def build_specialist_input(analysis: DocumentAnalysis) -> Dict[str, Any]:
    """The forensix_result dict handed to run_llm_reasoning for a document.

    Shaped like the image pipeline's so the existing prompt builder and
    consensus code need no document branch. The pixel-signal keys are ABSENT
    rather than zeroed: a zero would be read as a measurement, and
    `_resolved_pixel_evidence` and the prompt both render an absent value as
    "N/A", which is the truth — nothing measured them.

    `signals.document_metadata` is what makes this a document run.
    `reasoning_engine.is_document_result` keys on exactly this, and it is what
    narrows the panel to metadata_analyst.
    """
    verdict = analysis.verdict
    flags: List[str] = []
    for module_flags in (analysis.flags_by_module or {}).values():
        flags.extend(module_flags)

    return {
        "file": os.path.basename(analysis.path),
        "flags": flags,
        "signals": {
            "metadata": {
                "has_exif": False,
                "file_format": (analysis.format_family or "DOCUMENT").upper(),
                "metadata_flags": [],
            },
            "document_metadata": analysis.document_metadata,
        },
        "aggregator": {
            "metadata_summary": {"origin_guess": "DOCUMENT"},
            "risk_profile": {
                "overall_risk": verdict.verdict.value if verdict else "UNKNOWN"},
        },
        # The structural verdict travels WITH the input so the record is
        # self-describing, and is never read by the consensus code.
        "document_verdict": verdict.to_dict() if hasattr(verdict, "to_dict")
        else None,
    }


def _run_modules(family: str, path: str,
                 on_module: Optional[Callable[[str, str, str], None]] = None
                 ) -> Any:
    if family == "pdf":
        from document_pipeline.pdf.pdf_forensic_report import analyze_pdf

        return analyze_pdf(path, on_module=on_module)
    if family == "ooxml":
        from document_pipeline.ooxml.ooxml_forensic_report import analyze_ooxml

        return analyze_ooxml(path, on_module=on_module)
    if family == "legacy_binary":
        from document_pipeline.legacy.legacy_forensic_report import analyze_legacy

        return analyze_legacy(path, on_module=on_module)
    raise ValueError("unknown document family %r" % family)


def module_order_for(family: Optional[str]) -> List[str]:
    """The modules that format runs, in order. READ FROM THE AGGREGATOR.

    Imported from the format's own MODULE_ORDER rather than restated here, for
    the reason every other list in this pipeline is derived: a fifth OOXML module
    must not be able to leave a four-row progress panel behind. An unknown or
    unrouted family has no module list, and an empty one is the honest answer.
    """
    if family == "pdf":
        from document_pipeline.pdf.pdf_forensic_report import MODULE_ORDER
    elif family == "ooxml":
        from document_pipeline.ooxml.ooxml_forensic_report import MODULE_ORDER
    elif family == "legacy_binary":
        from document_pipeline.legacy.legacy_forensic_report import MODULE_ORDER
    else:
        return []
    return list(MODULE_ORDER)


def module_states(analysis: DocumentAnalysis) -> Dict[str, str]:
    """What actually became of each module, DERIVED FROM THE FINISHED REPORT.

    The progress stream is live and partial; this is the settled account, and the
    two are deliberately separate. `analyze_legacy` short-circuits before its
    modules on an unreadable directory and correctly emits nothing at all, so a
    consumer that trusts only the stream is left with rows stuck at PENDING and
    no way to tell "still running" from "never ran". Three states, and the
    distinction between the last two is the point:

      DONE     the module is in `modules_run` and recorded no error
      FAILED   it raised, or recorded its own error — either way it did not
               get to answer
      SKIPPED  it never ran. NOT the same as running and finding nothing.
    """
    report = analysis.report
    ran = set(getattr(report, "modules_run", []) or [])
    errors = getattr(report, "module_errors", {}) or {}
    states = {}
    for name in module_order_for(analysis.format_family):
        if name in errors:
            states[name] = "FAILED"
        elif name in ran:
            states[name] = "DONE"
        else:
            states[name] = "SKIPPED"
    return states


def _undetermined(reason: str):
    from document_pipeline.verdict_classifier import DocumentVerdict, Verdict

    return Verdict(verdict=DocumentVerdict.UNDETERMINED,
                   undetermined_reason=reason,
                   rationale="The file could not be analysed (%s), so no verdict "
                             "was formed. This is not a finding that the "
                             "document is clean." % reason)


def _step(on_step: Optional[Callable[[Any], None]], key: str, state: str,
          note: str = "") -> None:
    """Emit a StepEvent, reusing core.pipeline's dataclass.

    The same event type the image path emits, so a front-end renders either with
    one widget. Index and total come from DOCUMENT_PIPELINE_STEPS, so a
    document's "Step 2/4" cannot drift from its label for the same reason the
    image path's cannot.
    """
    if on_step is None:
        return
    try:
        from core.pipeline import StepEvent

        label = dict(DOCUMENT_PIPELINE_STEPS)[key]
        on_step(StepEvent(key=key, label=label, state=state,
                          index=_DOC_STEP_INDEX[key], total=_DOC_STEPS,
                          note=note))
    except Exception:                                        # noqa: BLE001
        # A raising callback must never break the run — the same contract
        # run_pipeline's callbacks have.
        pass


def llm_reasoning_of(analysis: DocumentAnalysis) -> Dict[str, Any]:
    """The reasoning block, whichever nesting level it arrived at.

    `run_llm_reasoning` returns {"llm_reasoning": {...}} — the report lives one
    level down, and reading the wrapper's keys silently yields None for every
    field rather than raising. Every consumer goes through here so that shape is
    unwrapped in exactly one place.
    """
    if not analysis.llm:
        return {}
    inner = analysis.llm.get("llm_reasoning")
    return inner if isinstance(inner, dict) else analysis.llm


def specialist_detail(analysis: DocumentAnalysis) -> Dict[str, Any]:
    """metadata_analyst's own parsed answer, for the LLM DETAIL view."""
    analyses = llm_reasoning_of(analysis).get("model_analyses") or {}
    detail = analyses.get("metadata_analyst")
    return detail if isinstance(detail, dict) else {}


def document_verdict_and_specialist(analysis: DocumentAnalysis) -> tuple:
    """(structural_verdict, specialist_verdict) — the two, side by side.

    A display helper, and the shape of the answer is the point: it returns a
    PAIR. There is no combined value to return, because combining them would
    mean feeding structural findings into an arbitration validated only on image
    specialist votes.

    The two genuinely disagree in practice, and that is not a bug to reconcile:
    the structural verdict describes the CONTAINER, the specialist reads only
    the METADATA. A document whose relationship graph is broken can carry
    perfectly ordinary metadata, and the specialist will say so.
    """
    structural = (analysis.verdict.verdict.value
                  if analysis.verdict is not None else "UNDETERMINED")
    reasoning = llm_reasoning_of(analysis)
    specialist = reasoning.get("final_verdict") if reasoning.get("llm_ran") else None
    return structural, specialist
