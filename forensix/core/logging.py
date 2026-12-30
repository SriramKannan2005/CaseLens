"""
core/logging.py — Shared logging setup for ForensiX.
========================================================
One helper, `get_logger(name)`, gives every module a logger that writes to BOTH:
  * a persisted rotating file  (outputs/logs/forensix.log)  — the forensic audit
    trail: survives past the terminal session, records WHY each verdict was
    reached (per-specialist verdicts, consensus_source, timings), and
  * stdout (INFO+)                                          — live progress.

Why a persisted log matters here (audit sec 3.5): `consensus_source` — the metric
for "how often does the LLM layer change the outcome" — was computed but never
recorded anywhere durable. It is now logged on every pipeline run.

Usage:
    from core.logging import get_logger
    log = get_logger(__name__)
    log.info("...")
"""

import logging
import sys
from pathlib import Path

# Depth note: this file was forensix_logging.py at the repo root before the
# 2026-08-15 reorg, so the root is now two hops up rather than one. `core`
# re-checks this at import time and raises if it resolved somewhere wrong.
from core import ROOT as _ROOT  # noqa: E402

_LOG_DIR = _ROOT / "outputs" / "logs"
_LOG_FILE = _LOG_DIR / "forensix.log"
_configured: set = set()

_FMT = logging.Formatter(
    "%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def get_logger(name: str) -> logging.Logger:
    """Return a logger writing to the shared forensix.log (DEBUG) + stdout (INFO).

    Idempotent per name: handlers are attached once, so repeated imports do not
    duplicate log lines. Never raises — if the log file cannot be opened (e.g.
    read-only CWD) it degrades to stdout only.
    """
    logger = logging.getLogger(name)
    if name in _configured:
        return logger

    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    # File handler (best-effort; forensic audit trail).
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(_LOG_FILE, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(_FMT)
        logger.addHandler(fh)
    except Exception:  # noqa: BLE001 — logging must never break the pipeline
        pass

    # Stdout handler (live progress).
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(_FMT)
    logger.addHandler(sh)

    _configured.add(name)
    return logger
