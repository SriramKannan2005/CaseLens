"""The lab record in plain words, for the screen and the report. Nothing here is escaped."""

from caselens import compare, custodychecks, lab, narrative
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


def narrated(entry, review):
    """Who approved a narrative, when, and which draft and model it began from."""
    draft = next(e for e in review.lab.entries if e.sequence == entry.data["draft"])
    return (f"{narrative.EDITED} Approved by {lab.named(entry.data['by'], review.exhibits)}, {when(entry)}."
            f" Entry {entry.sequence}, from the draft in entry {draft.sequence}. Model {draft.data['model']},"
            f" digest {draft.data['digest']}. {lab.AS_TYPED}")


def not_approved(version, review):
    """That a draft of a version was not approved, or "". The draft itself is not repeated."""
    if review.lab.narrative(version) or not review.lab.drafts(version):
        return ""
    return "An AI draft was made for this version. The examiner did not approve one, so none is part of the result."


def left_out(version, state):
    """For the release form: that a draft of this version goes nowhere, or "". The draft is not repeated."""
    if state.narrative(version) or not state.drafts(version):
        return ""
    return ("An AI draft was made for this version, and the examiner did not approve one. It will not be included"
            " in the release or the report. This does not stop the release.")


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


def target_name(target, review):
    """What a shown reference or candidate is, by its code. Never a role, which an examiner need not know."""
    data = target.entry.data
    if target.entry.kind == compare.REFERENCE:
        return (f"Person {target.code}, reference sample {numbers([data['exhibit']], review.exhibits.exhibits)}."
                f" Authority: {data['authority']}")
    return f"Candidate {target.code}, from list {target.number}"


def outcome(entry, review):
    """(who, what they said, why and when) for one outcome. Only for one that both examiners have saved."""
    data = entry.data
    marks = [compare.DISCIPLINES[data["kind"]].label,
             f"Corrects entry {entry.corrects}, {compare.CHANGED}: {entry.why}" if entry.corrects else "",
             f"Reason: {data['reason']}" if data["reason"] else "",
             f"{when(entry)}. Entry {entry.sequence}"]
    return (f"{data['place'].capitalize()}: {lab.named(data['by'], review.exhibits)}",
            data["outcome"].capitalize(), ". ".join(filter(None, marks)) + ".")


def described(entry, review):
    """Who described a questioned item, when, and whether that was after a reference was shown."""
    state = review.lab
    return (f"By {lab.named(entry.data['by'], review.exhibits)}, {when(entry)}. Entry {entry.sequence}."
            + (f" Corrects entry {entry.corrects}: {entry.why}." if entry.corrects else "")
            + (f" Saved {compare.AFTER}." if compare.is_after(state, entry) else ""))


def list_source(entry, review):
    count = len(entry.data["candidates"])
    return (f"Candidate list {review.lab.number(entry)}: {count} candidate{'' if count == 1 else 's'} from"
            f" {entry.data['source']}, held at {entry.data['held']}. {compare.SHUFFLED}")


def labels(version, review):
    """What has to stand beside a result, because of what it covers."""
    return ". ".join(dict.fromkeys(filter(None, (
        compare.DISCIPLINES[e.data["kind"]].label for e in compare.covered(review.lab, version)))))


def taken_back(number, version, entry, wrong, by):
    """A result that was taken back after a control failed or was not recorded, or hashes did not match."""
    return (f"Result {number}, version {version} (entry {entry.sequence}) was taken back in entry"
            f" {by.sequence} and never released. {'; '.join(wrong)}. Its results are not shown here.")


def covers(version):
    """Which comparison entries a result lists, or "" if there are none."""
    listed = version.data.get("covers")
    return (f"Covers comparison {'entry' if len(listed) == 1 else 'entries'} {', '.join(map(str, listed))}."
            if listed else "")
