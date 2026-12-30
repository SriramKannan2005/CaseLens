"""
core/accuracy_display.py — how the CNN's accuracy is described to a human.
===========================================================================
DISPLAY LAYER ONLY. Nothing here computes an accuracy. Every number is copied
from an evaluation artifact that already exists in the repo, and carries the
provenance a reader needs in order to judge it.

WHY THIS FILE EXISTS
The checkpoint stores exactly one accuracy — `val_acc` = 0.9589 — and it is the
most flattering number this project has. It is the best validation accuracy over
20 epochs, and the checkpoint was saved *because* it scored highest on that split
(scripts/train_cnn.py: `is_best = va_acc > best_val_acc`). That makes it a
model-selection-biased estimate of generalization rather than a measurement of
it. Phase 10 removed it from the LLM specialist prompts for exactly this reason;
Phase 14 found the GUI and the PDF report were still leading with it, in the
largest type on the screen. This is where that correction lives.

The point is accuracy of representation, not self-flagellation: the training
figure is still shown, labelled as what it is, next to the held-out figure.

SOURCE OF TRUTH
    evaluation/model_comparison.json  (Phase 3 pt2, n=4523, Phase 0 held-out
    split; the same split calibration.json reports accuracy_unchanged=0.8669 on)
Do not hand-edit the numbers below. Re-run the eval and copy them across,
keeping `checkpoint_val_acc` in step so the guard in heldout_for() stays valid.
"""

import re

# Held-out figures for the PRODUCTION checkpoint (models/model.pt).
PRODUCTION_HELDOUT = {
    # The checkpoint these numbers were measured on, identified by its own
    # reported val_acc. See heldout_for().
    "checkpoint_val_acc": 0.9589,

    "overall": 0.8669,
    "cifake":  0.979,
    "casia":   0.778,
    "roc_auc": 0.9418,
    "n":       4523,

    # Recorded verbatim in model_comparison.json as `holdout_independence`, and
    # it matters: even 86.69% flatters model.pt, because the Phase 0 holdout sat
    # inside the split this checkpoint was selected on. The genuinely clean
    # comparison is model_augmented.pt at 0.8523 — which is NOT what production
    # runs. So the honest phrasing is "upper bound", not "true accuracy".
    "independence": "OPTIMISTIC",
}

# Tolerance for matching a float val_acc read back from a checkpoint. Wide enough
# to absorb the 4-decimal rounding in model_loader, far tighter than the gap to
# any other trained checkpoint (model_augmented.pt reports 0.9663).
_VAL_ACC_TOL = 5e-4


def _as_float(value):
    """Coerce a checkpoint val_acc to float, or None. Callers pass whatever the
    signals dict holds, which on the degraded path is the string "N/A" — this
    must never raise inside a report generator."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def heldout_for(checkpoint_val_acc):
    """Held-out figures for this checkpoint, or None if it is not the one measured.

    Keyed on the checkpoint's own val_acc so that retraining the model
    INVALIDATES the lookup instead of silently inheriting a different model's
    held-out score. A stale accuracy claim is worse than no accuracy claim —
    it is the same class of error this module exists to fix.
    """
    v = _as_float(checkpoint_val_acc)
    if v is None:
        return None
    if abs(v - PRODUCTION_HELDOUT["checkpoint_val_acc"]) > _VAL_ACC_TOL:
        return None
    return PRODUCTION_HELDOUT


def accuracy_headline(checkpoint_val_acc) -> str:
    """The one line that replaces 'Val Acc: 95.89%'.

    Leads with held-out accuracy and breaks it down by source, because the spread
    is the story: this is a tampering detector, and a user uploading a real
    photograph is in the CASIA regime (77.8%), not the CIFAKE one (97.9%). An
    unqualified average would let a demo audience read the wrong number.
    """
    h = heldout_for(checkpoint_val_acc)
    if h is None:
        return "Held-out accuracy: not measured for this checkpoint"
    return ("Held-out accuracy: {overall:.1%}   "
            "(AI-generated {cifake:.1%} · human splices {casia:.1%})"
            .format(**h))


def accuracy_caveat(checkpoint_val_acc) -> str:
    """The provenance line that must travel with the headline."""
    v = _as_float(checkpoint_val_acc)
    h = heldout_for(checkpoint_val_acc)
    if h is None:
        # No held-out measurement for this checkpoint. Say so plainly rather
        # than falling back to the training figure, which is how the original
        # problem arose.
        if v is not None:
            return ("Training-validation accuracy is {:.2%}, but that split "
                    "selected this checkpoint, so it is not a generalization "
                    "estimate. No held-out evaluation is on file for this model."
                    .format(v))
        return "No accuracy evaluation is on file for this model."

    line = ("Training-validation was {:.2%}; that split selected this "
            "checkpoint, so it overstates unseen-data performance."
            .format(v))
    if h["independence"] == "OPTIMISTIC":
        line += (" The held-out split sat inside that same selection, so "
                 "{:.1%} is an upper bound too.".format(h["overall"]))
    return line


# Matches the ", val_acc 95.89%" fragment that detector.py used to inline into
# cnn_note (fixed at source; this still catches stored/exported legacy notes).
_VAL_ACC_IN_NOTE = re.compile(r",\s*val_acc\s+\d+(?:\.\d+)?%")


def strip_val_acc(note):
    """Remove an embedded "val_acc NN.NN%" fragment from a cnn_note string.

    BACKSTOP, not the primary fix. detector.py used to build its status note as
    "CNN (resnet18, val_acc 95.89%) P(forged)=...", which made every consumer of
    cnn_note republish the training-validation accuracy. That is now fixed at
    source, so on a freshly computed result this function is a no-op.

    It is kept, and still applied at the display sites, because notes outlive the
    code that wrote them: exported JSON reports, `outputs/logs/forensix.log`, and
    the cached eval artifacts under evaluation/ all contain the old string. If any
    of those is ever re-rendered, it must not reintroduce the number. Cheap
    insurance against a regression at source, too.
    """
    if not isinstance(note, str):
        return note
    return _VAL_ACC_IN_NOTE.sub("", note)
