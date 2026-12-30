"""Shared, pipeline-agnostic building blocks: the result schema, logging, the
VRAM pre-flight, the accuracy display strings, and the run_pipeline spine.

Nothing in here may import from image_pipeline/, document_pipeline/ or
video_pipeline/ — the dependency runs the other way.
"""

from pathlib import Path

# The repo root, two hops up from core/__init__.py.
ROOT = Path(__file__).resolve().parent.parent

# Depth-encoded roots fail SILENTLY. A wrong number of .parent hops still
# imports cleanly and only surfaces much later, as a "missing" models/model.pt
# or as outputs written outside the repo entirely. The 2026-08-15 reorg changed
# the directory depth of nearly every module in this project, so prove the root
# is real at import time rather than trusting the hop count.
#
# Deliberately not a bare `assert`: assertions are stripped under `python -O`,
# and this check is worth more than it costs.
if not (ROOT / "requirements.txt").is_file():
    raise RuntimeError(
        "core: ROOT resolved to {!s}, which is not the ForensiX repo root "
        "(no requirements.txt found there). A module under core/ was most "
        "likely moved to a different directory depth without updating its "
        "Path(__file__).parent hops.".format(ROOT)
    )
