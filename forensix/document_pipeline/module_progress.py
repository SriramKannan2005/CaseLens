"""module_progress.py — read-only progress reporting for the three aggregators.

WHAT THIS IS, AND WHAT IT DELIBERATELY IS NOT
==============================================
`analyze_document` has emitted a four-step `StepEvent` stream since Phase 23, and
step 2 of those four — "Structural forensic modules" — is the one that takes the
time. On the formats measured it covers between four and seven modules, one of
which leaves the package entirely to run the image pipeline. A front-end
watching that stream sees one row that says RUNNING and then, some seconds later,
says DONE. That is the same defect Phase 17b removed from the image path: a stage
whose internal progress exists but is not reportable.

This module is the callback plumbing for reporting it, and NOTHING ELSE.

  - It carries a module's NAME and its OUTCOME. It never carries a finding, a
    strength or a verdict, so no consumer can start deriving an answer from the
    progress stream instead of from `flags_by_module`.
  - The aggregators' behaviour with `on_module=None` — every existing caller,
    including run_forensix.py, the evaluation harnesses and the whole test suite
    — is BYTE-IDENTICAL to before. The notify call is a function call and a None
    check.
  - `notify` SWALLOWS a raising callback, the same contract
    `document_pipeline_runner._step` and `core.pipeline`'s callbacks have. A
    display that crashes must not cost the analysis its remaining modules; that
    is the whole reason each module already runs under its own guard.

WHY THE STATES ARE STRINGS AND NOT core.pipeline's CONSTANTS
------------------------------------------------------------
`document_pipeline` does not import from `core`, and inverting that would put a
display package's vocabulary underneath the detection modules. The three values
here are spelled the same as core.pipeline's RUNNING/DONE/FAILED so a front-end
can map them without a translation table, and the mapping is the front-end's job.

WHY THERE IS NO "SKIPPED"
--------------------------
A module that never ran emits nothing, because there is nothing to emit from —
`analyze_legacy` short-circuits before its `_run` calls when the CFBF directory
is unreadable, and a callback fired from a code path that was not taken would be
a fabrication. The absence is the signal, and it is reconciled against
`modules_run` / `module_errors` by whoever renders it. See
`document_pipeline_runner.module_states`.
"""

from typing import Any, Callable, Optional

RUNNING = "RUNNING"
DONE = "DONE"
FAILED = "FAILED"

# (module_name, state, note) -> None. `note` is a short human-readable tail —
# a finding count, or the error's text — and is never parsed by anything.
ModuleProgress = Callable[[str, str, str], Any]


def notify(on_module: Optional[ModuleProgress], name: str, state: str,
           note: str = "") -> None:
    """Tell `on_module` about one module, if anyone is listening. Never raises."""
    if on_module is None:
        return
    try:
        on_module(name, state, note)
    except Exception:                                        # noqa: BLE001
        pass
