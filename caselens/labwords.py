"""The lab record in plain words, for the screen and the report. Nothing here is escaped."""

from caselens import custodychecks, lab
from caselens.localtime import local


def when(entry):
    if entry.at is None:
        return "time not known"
    return f"{local(entry.at, entry.data['zone']).removesuffix(':00')} {entry.data['zone']}"


def numbers(ids, held):
    """Exhibit numbers for ids, in words."""
    return ", ".join(e.number for i in ids for e in held if e.id == i)


def flags_beside(exhibit):
    """The open flags of one exhibit, to stand beside its results. They block nothing."""
    flags = custodychecks.check(exhibit)
    waiting = sum(not exhibit.explained(f) for f in flags)
    missing = sum(bool(exhibit.explained(f))
                  and custodychecks.diary(exhibit, f) == custodychecks.NOT_RECORDED for f in flags)
    return (f"1 flag on {exhibit.number} needs explanation" if waiting == 1
            else f"{waiting} flags on {exhibit.number} need explanation") + (
        f", {missing} explained without a case diary reference" if missing else "")


def statement(version, review):
    """The examiner's statement that a version is not a DNA result, or "" if there is none."""
    if not version.data.get("not_dna"):
        return ""
    return (f"Statement by {lab.named(version.data['by'], review.exhibits)}: \"{lab.NOT_DNA}\"."
            f" {lab.CANNOT_CHECK}")


def steps_of(version, review):
    """(entry, words) for each review, release and withdrawal of a version, as entered."""
    state = review.lab
    made = [(r, r.data["choice"].capitalize()) for r in state.reviews(version)]
    for v, out, back in state.releases(version):
        if v is version:
            made += [(out, "Released")] + ([(back, "Withdrawn")] if back else [])
    return [(e, f"{what} by {lab.named(e.data['by'], review.exhibits)}, {when(e)}."
                f" Entry {e.sequence}." + (f" Reason: {e.data['reason']}" if e.data.get("reason")
                                           else ""))
            for e, what in sorted(made, key=lambda m: m[0].sequence)]
