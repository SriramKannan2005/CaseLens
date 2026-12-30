"""
verdict_classifier.py — one verdict rule over all three document formats.
==========================================================================
Consumes a PdfForensicReport, an OoxmlForensicReport or a LegacyForensicReport
and returns a `Verdict`. It reads only the shape all three share —
`flags_by_module` plus the signal-strength declarations — so it never needs to
know which format it was handed, and a fourth format would need no change here.

THE RULE
--------
  a HIGH-strength flag, alone          -> TAMPER_SUSPECTED
  a MEDIUM-strength flag, alone        -> FLAGGED_FOR_REVIEW
  a LOW-strength flag, alone           -> NOTED
  informational only, or nothing       -> CLEAN

BADGE PRECEDENCE, ENFORCED. The verdict may never display cleaner than the worst
individual finding. This is the same rule the image pipeline enforces through
`hard_flag_floor_applied()`, and it exists because the failure it prevents
actually shipped once: before Phase 18 the GUI could show an AUTHENTIC badge
above a tampering report, because the badge and the report were derived
separately. Here there is one derivation, `_worst_strength`, and
`assert_badge_precedence()` re-checks the finished verdict against the flags it
was built from.

WHY MEDIUM ALONE DOES NOT ESCALATE — A DELIBERATE JUDGEMENT CALL
-----------------------------------------------------------------
This is the one threshold in this module that is a choice rather than a
consequence, so it is argued rather than asserted.

A MEDIUM flag is one where a REAL BENIGN CAUSE EXISTS and is common. Concretely,
the medium-strength findings across the three pipelines are:
  ORPHANED_RELATIONSHIP_TARGET / UNREFERENCED_PART   an OOXML package edited by
      a tool that did not tidy the relationship graph — routine for
      non-Microsoft writers
  ZIP_ENTRY_TIMESTAMPS_INCONSISTENT                  produced by ordinary
      repackaging and by version control
  ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE              a red-black rebalance bug in
      a writer produces this too
  RECORD_LENGTH_EXCEEDS_STREAM                       benign truncation produces
      it as readily as tampering
Each of these fires on documents nobody tampered with. Escalating a lone MEDIUM
to TAMPER_SUSPECTED would therefore put a tampering badge on ordinary files, and
the cost of that is not symmetrical with the cost of under-calling: a forensic
tool that cries tampering on routine documents stops being read at all, and
then its HIGH findings go unread too.

FLAGGED_FOR_REVIEW is not a weaker accusation — it is a different statement.
It says: something here needs a human, and this tool is not willing to call it.
Two or more MEDIUM findings still do not escalate, and that is deliberate too:
they are usually the same underlying event seen twice (an editing tool that
broke the relationship graph broke several relationships), so counting them
would be counting one cause as corroboration of itself. Corroboration that DOES
escalate has to come from a HIGH finding.

If a future draw shows a specific MEDIUM flag never has a benign cause in
practice, the right fix is to promote THAT FLAG to high in the module that
raises it — not to lower this threshold for all of them.

NO NUMERIC SCORE. `Verdict` carries an enum, the flags that produced it and a
one-line rationale. There is deliberately no number anywhere, matching the
convention Phase 20's integration tests already enforce: a score invites
arithmetic across findings that are not commensurable, and `len(flags)` is the
first such arithmetic anyone reaches for.
"""

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

# Ordered weakest to strongest. The ONLY ordering in this module.
STRENGTH_ORDER = ("informational", "low", "medium", "high")

# `informational` findings never contribute to a verdict. Same contract as
# embedded_action_scan.CONTRIBUTES_TO_TAMPER_SEVERITY, and asserted at runtime
# in classify() rather than merely documented.
INFORMATIONAL_CONTRIBUTES_TO_VERDICT = False


class DocumentVerdict(Enum):
    """Four tiers. An enum, never a number.

    CLEAN is a real answer, not the absence of one: every module ran and none of
    them found anything. It is distinct from a report that failed to parse,
    which produces UNDETERMINED.
    """
    CLEAN = "CLEAN"
    NOTED = "NOTED"
    FLAGGED_FOR_REVIEW = "FLAGGED_FOR_REVIEW"
    TAMPER_SUSPECTED = "TAMPER_SUSPECTED"
    UNDETERMINED = "UNDETERMINED"


# The verdict a lone finding of each strength produces. Written as data so the
# rule can be read in one place and tested directly.
STRENGTH_TO_VERDICT: Dict[str, DocumentVerdict] = {
    "high": DocumentVerdict.TAMPER_SUSPECTED,
    "medium": DocumentVerdict.FLAGGED_FOR_REVIEW,
    "low": DocumentVerdict.NOTED,
    "informational": DocumentVerdict.CLEAN,
}

# How severe each verdict is, for the badge-precedence check. NOT a score and
# never exposed: it exists only so "cleaner than" is a well-defined comparison.
_VERDICT_RANK = {
    DocumentVerdict.CLEAN: 0,
    DocumentVerdict.UNDETERMINED: 0,
    DocumentVerdict.NOTED: 1,
    DocumentVerdict.FLAGGED_FOR_REVIEW: 2,
    DocumentVerdict.TAMPER_SUSPECTED: 3,
}


@dataclass(frozen=True)
class ContributingFlag:
    """One finding that shaped the verdict, and where it came from."""
    module: str
    flag: str
    strength: str


@dataclass
class Verdict:
    """A document verdict. Enum, contributing flags, one-line rationale."""
    verdict: DocumentVerdict = DocumentVerdict.UNDETERMINED
    contributing_flags: List[ContributingFlag] = field(default_factory=list)
    rationale: str = ""
    format_family: Optional[str] = None
    # Findings that were present and deliberately did NOT contribute. Kept so a
    # reader can see that an informational finding was seen and discounted,
    # rather than wondering whether it was missed.
    excluded_flags: List[ContributingFlag] = field(default_factory=list)
    undetermined_reason: Optional[str] = None

    @property
    def is_clean(self) -> bool:
        return self.verdict is DocumentVerdict.CLEAN

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["verdict"] = self.verdict.value
        return d


def classify(report: Any) -> Verdict:
    """Derive one verdict from any of the three document forensic reports.

    Never raises. A report that could not be produced yields UNDETERMINED with
    the reason attached — which is NOT the same as CLEAN, and the distinction is
    the whole reason UNDETERMINED exists.
    """
    assert INFORMATIONAL_CONTRIBUTES_TO_VERDICT is False, (
        "informational findings must never contribute to a document verdict; "
        "this mirrors embedded_action_scan.CONTRIBUTES_TO_TAMPER_SEVERITY")

    verdict = Verdict(format_family=_format_family(report))

    if report is None:
        verdict.undetermined_reason = "no report was supplied"
        verdict.rationale = "No analysis was available, so no verdict was formed."
        return verdict

    flags_by_module = getattr(report, "flags_by_module", None)
    if flags_by_module is None:
        verdict.undetermined_reason = (
            "%s does not expose flags_by_module" % type(report).__name__)
        verdict.rationale = "The report shape was not recognised."
        return verdict

    blocked = _blocking_error(report)
    if blocked is not None:
        verdict.undetermined_reason = blocked
        verdict.rationale = (
            "The file could not be analysed (%s), so no verdict was formed. This "
            "is not a finding that the document is clean." % blocked)
        return verdict

    contributing, excluded = _collect(report, flags_by_module)
    verdict.contributing_flags = contributing
    verdict.excluded_flags = excluded

    if not contributing:
        verdict.verdict = DocumentVerdict.CLEAN
        verdict.rationale = _clean_rationale(report, excluded)
        assert_badge_precedence(verdict)
        return verdict

    worst = _worst_strength(contributing)
    verdict.verdict = STRENGTH_TO_VERDICT[worst]
    verdict.rationale = _rationale(verdict.verdict, worst, contributing)

    # Re-derive the floor from the flags and check the finished verdict against
    # it. The check is redundant with the line above BY DESIGN — it is what
    # catches a future edit that computes the verdict some other way, which is
    # exactly how the image pipeline's AUTHENTIC-badge-above-a-tampering-report
    # bug happened before Phase 18.
    assert_badge_precedence(verdict)
    return verdict


def assert_badge_precedence(verdict: Verdict) -> None:
    """A verdict may never display cleaner than its worst contributing finding.

    Raises AssertionError rather than silently correcting. A verdict that
    disagrees with its own evidence is a bug in this module, and quietly
    repairing it would hide the bug while leaving the two derivations that
    disagree both in place.
    """
    if not verdict.contributing_flags:
        return
    floor = STRENGTH_TO_VERDICT[_worst_strength(verdict.contributing_flags)]
    if _VERDICT_RANK[verdict.verdict] < _VERDICT_RANK[floor]:
        raise AssertionError(
            "badge precedence violated: verdict %s is cleaner than its worst "
            "finding, which requires at least %s"
            % (verdict.verdict.value, floor.value))


def _worst_strength(flags: List[ContributingFlag]) -> str:
    """The strongest strength among the contributing findings.

    A MAX, not a sum. Two medium findings are not a high one — see the module
    docstring on why counting them would count one cause as corroboration of
    itself.
    """
    return max((f.strength for f in flags), key=STRENGTH_ORDER.index)


def _collect(report: Any, flags_by_module: Dict[str, List[str]]
             ) -> Tuple[List[ContributingFlag], List[ContributingFlag]]:
    """Split every raised flag into contributing and excluded.

    Strength is resolved PER FLAG where the report offers it, falling back to
    the per-module declaration. The per-flag view is strictly more precise: a
    module that emits both a high and a low finding cannot be described by one
    word, and weighing an individual finding by the module ceiling would
    over-state it.
    """
    by_flag = getattr(report, "signal_strength_by_flag", {}) or {}
    by_module = getattr(report, "signal_strength_by_module", {}) or {}

    contributing: List[ContributingFlag] = []
    excluded: List[ContributingFlag] = []

    for module in sorted(flags_by_module):
        for flag in flags_by_module[module] or []:
            strength = (by_flag.get(module, {}) or {}).get(flag)
            if strength is None:
                strength = by_module.get(module)
            if strength not in STRENGTH_ORDER:
                # An undeclared strength is not silently treated as high or as
                # nothing. It is recorded as informational — excluded from the
                # verdict, visible in the output — because guessing either way
                # would let a module change verdicts by forgetting a declaration.
                excluded.append(ContributingFlag(module, flag, "undeclared"))
                continue
            entry = ContributingFlag(module, flag, strength)
            if strength == "informational":
                excluded.append(entry)
            else:
                contributing.append(entry)

    return contributing, excluded


def _rationale(verdict: DocumentVerdict, worst: str,
               contributing: List[ContributingFlag]) -> str:
    """One line, naming the finding that decided it. Never a number."""
    deciding = [f for f in contributing if f.strength == worst]
    names = ", ".join("%s/%s" % (f.module, f.flag) for f in deciding[:3])
    if len(deciding) > 3:
        names += ", and others"

    if verdict is DocumentVerdict.TAMPER_SUSPECTED:
        return ("A high-strength structural finding was raised (%s); the "
                "document's own bookkeeping is inconsistent in a way ordinary "
                "editing does not produce." % names)
    if verdict is DocumentVerdict.FLAGGED_FOR_REVIEW:
        return ("A medium-strength finding was raised (%s). Real but not "
                "conclusive: benign causes exist for this, so it needs a human "
                "rather than a tampering call." % names)
    return ("A low-strength observation was recorded (%s). Noted for "
            "completeness; on its own it is not evidence of tampering." % names)


def _clean_rationale(report: Any, excluded: List[ContributingFlag]) -> str:
    modules = getattr(report, "modules_run", []) or []
    ran = ", ".join(modules) if modules else "the available modules"
    if excluded:
        return ("No contributing findings. %s ran and raised only "
                "informational observations, which never contribute to a "
                "verdict." % ran)
    return "No findings. %s ran and none of them raised anything." % ran


def _blocking_error(report: Any) -> Optional[str]:
    """A failure that means no verdict can honestly be formed.

    ONLY a whole-file failure blocks. A single module erroring does NOT — the
    other modules' findings are still real, and refusing a verdict because one
    module failed would throw away evidence the report deliberately preserved
    through its per-module failure isolation.

    EVERY MODULE ERRORING IS A WHOLE-FILE FAILURE, and that is the third branch
    below. Isolation makes a partial failure survivable; it does not make a
    total one into a clean result. A report whose every module failed has no
    finding for the same reason an unopened file has none, and returning CLEAN
    for it stated the opposite of what happened — with a rationale naming the
    modules that "ran and none of them raised anything".

    WHY `modules_run` ALONE CANNOT ANSWER THIS, and why the union below is not
    belt-and-braces. The PDF and OOXML aggregators both have a soft-error path:
    a module that parses far enough to return a result object, and then records
    its own error inside that object, is appended to `modules_run` FIRST and
    filed in `module_errors` afterwards. Such a module is in both. So
    `modules_run == []` — the original test — is true only when every module
    raised outright, and was never true for the truncated-container case where
    every module failed politely instead. `attempted` is the union, and
    membership of `module_errors` is the only reliable statement that a module
    did not produce a usable read.

    THE THREE AGGREGATORS ARE NOT UNIFORM HERE and this reads what each one
    actually returns rather than assuming a shared shape:
      legacy  has `container_error`. CORRECTED IN PHASE 25 — this entry used to
              say legacy "never had this bug", and a later session relied on
              that and had to re-measure it. It was true only for the
              not-a-CFBF path. `cfbf_parser` degrades gracefully by design and
              sets NO `parse_error` on a truncated container, so
              `container_error` stayed None, both modules ran and returned
              politely empty, and the file classified CLEAN — measured at
              twelve truncation points from 5% to 95%, and TAMPER_SUSPECTED at
              99%, where an empty directory left the whole file looking
              orphaned. Fixed in `legacy_forensic_report._directory_unreadable`,
              which sets `container_error` and short-circuits when the directory
              yields no entries or no root. Nothing changed HERE: the first
              branch below already handled it once the aggregator said so.
      ooxml   has no container_error; all three modules are attempted and fail
              individually. This is the case the third branch exists for.
      pdf     has no container_error either, and DOES reach the third branch on
              a truncated file. CORRECTED IN PHASE 26 — this entry used to say
              pdf "CANNOT reach the third branch", that incremental_update_chain
              "survives every corruption that defeats the other three", and that
              a truncated PDF is "a PARTIAL failure, 3 of 4, deliberately left
              classifying as it does today". Every clause of that is now wrong:
                - the count. There are SIX pdf modules, not four.
                  page_tree_audit was added after that note was written and
                  content_stream_audit after this one; both times the count in
                  a docstring outlived the code. MODULE_ORDER is the count and
                  is the only thing worth reading it from.
                - the survival claim, for truncation specifically. Module 1
                  needs a resolvable `startxref`, which lives in the LAST bytes
                  of the file, so truncation is the one corruption it cannot
                  read through: it records "no revision could be established"
                  and lands in `module_errors` like the rest.
                - therefore the conclusion. RE-MEASURED at eleven truncation
                  points from 5% to 99% of a reportlab base document: 6 of 6
                  modules error at every point, `set(errors) >= attempted`
                  holds, and all eleven reach UNDETERMINED through the third
                  branch. Nothing here changed to make that so — the branch
                  always covered it; the note just described a partial failure
                  that was not happening.
              WHAT IS STILL TRUE, so this is not over-corrected in the other
              direction: module 1 really is the resilient one for corruption
              that leaves the trailer intact. Measured on the same base document
              with 120 bytes of the object region zeroed, module 1 is the ONLY
              module that returns a usable read, the other five fail, and the
              file classifies CLEAN on 5-of-6 partial failure. That is the case
              the "survives corruption" observation came from; it was
              generalised to truncation, where it does not hold.
              THIS IS THE SECOND STALE ENTRY IN THIS DOCSTRING — the legacy note
              above was corrected in Phase 25 after a session trusted it and had
              to re-measure. Both went stale the same way: a true measurement,
              stated as a general property, left behind by a later change (a
              module added; a code path that was never in the measured draw). A
              future session should either trust the two accounts above or spend
              the two minutes it takes to re-run them — the sweep is eleven
              truncations of one fixture — and NOT read them as an open question.
    """
    container_error = getattr(report, "container_error", None)
    if container_error:
        return container_error

    errors = getattr(report, "module_errors", {}) or {}
    if getattr(report, "modules_run", None) == []:
        if errors:
            return "; ".join("%s: %s" % (k, v) for k, v in sorted(errors.items()))
        return "no module produced a result"

    attempted = set(getattr(report, "modules_run", []) or []) | set(errors)
    if attempted and set(errors) >= attempted:
        return ("every module failed to read this file — %s"
                % "; ".join("%s: %s" % (k, v) for k, v in sorted(errors.items())))
    return None


def _format_family(report: Any) -> Optional[str]:
    """Which pipeline produced this report, by the report's own type.

    By SHAPE, not by filename: the report is already the product of
    content-based routing, and re-deriving from an extension here would let a
    renamed file take two different paths through one pipeline.
    """
    return {
        "PdfForensicReport": "pdf",
        "OoxmlForensicReport": "ooxml",
        "LegacyForensicReport": "legacy_binary",
    }.get(type(report).__name__)
