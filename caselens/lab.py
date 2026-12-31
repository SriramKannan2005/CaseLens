"""The lab workflow: from the questions to the release of a result.

Every entry is in the case's own custody log, with its details in a file whose hash is in
that entry. Nothing is edited: a correction is a new entry that names the one it corrects.

Only a release needs earlier steps, and nothing here is needed before a custody event. What
happened can always be recorded, even out of order. Roles are labels: there is no login.

A review and a release name the exact version of a result. Once a version is released, it,
its approval and its release stay as they are. A correction becomes a new version. A withdrawal
is an entry of its own: the version stays in view, and needs a new review to be released again.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime

from caselens import compare, exhibits, forms, narrative
from caselens.caserecord import CaseRecord, read_files
from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.config import DATA
from caselens.custody import KNOWLEDGE_LOG
from caselens.custodychecks import in_order
from caselens.exhibits import (COLLECTED, HANDED_OVER, OPENED, PERSON, RESEALED, RETURNED,
                               SEALED, TIME, ZONES, State as ExhibitState, _checked_time, _optional,
                               _time, name_now, read_exhibits, same_name)
from caselens.importer import LAB_PREFIX
from caselens.ollama import MODEL
from caselens.parse import OWN_EXPERIMENT

LABS = DATA / "lab"
QUESTION, SUBMISSION, DECISION = (LAB_PREFIX + n for n in ("QUESTION", "SUBMISSION", "DECISION"))
ASSIGNMENT, NOTE, RESULT = (LAB_PREFIX + n for n in ("ASSIGNMENT", "NOTE", "RESULT"))
REVIEW, RELEASE, WITHDRAWAL = (LAB_PREFIX + n for n in ("REVIEW", "RELEASE", "WITHDRAWAL"))
EXPLANATION = LAB_PREFIX + "EXPLANATION"
DRAFT, NARRATIVE = LAB_PREFIX + "DRAFT", LAB_PREFIX + "NARRATIVE"
KINDS = {QUESTION: "questions", SUBMISSION: "submissions", DECISION: "decisions",
         ASSIGNMENT: "assignments", NOTE: "notes", RESULT: "results", REVIEW: "reviews",
         RELEASE: "releases", WITHDRAWAL: "withdrawals", EXPLANATION: "explanations",
         DRAFT: "drafts", NARRATIVE: "narratives", **compare.KINDS}
WORK = (ASSIGNMENT, NOTE, RESULT, DRAFT, NARRATIVE, *compare.WORK)  # whoever is named in one cannot review that exhibit
ACCEPTED, SENT_BACK = "accepted", "returned to the sender"
APPROVED, REJECTED = "approved", "sent back to the examiner"
ROLES = {QUESTION: "Officer", SUBMISSION: "Officer", DECISION: "Receiving desk",
         ASSIGNMENT: "Examiner", NOTE: "Examiner", RESULT: "Examiner", REVIEW: "Reviewer",
         RELEASE: "Reviewer", WITHDRAWAL: "Reviewer", EXPLANATION: "Examiner",
         DRAFT: "Examiner", NARRATIVE: "Examiner", **compare.ROLE_LABELS}
AS_TYPED = "Typed by the examiner. Not checked by CaseLens."
RELEASED, UNRELEASED, WITHDRAWN = "released", "not released", "withdrawn"
SUPERSEDED = "superseded, new version not yet released"
NOT_ACCEPTED = "the exhibit is not accepted by the receiving desk"
NO_APPROVAL = "there is no approval of this version"
NARRATIVE_NEWER = "its narrative was changed after the approval, so it needs a new review"
NEW_REVIEW = "it was withdrawn, so it needs a new review"
NOT_SECOND = "the approval is not by a second person"
NO_FORM = ("the exhibit is marked for DNA examination and this result has no examination form, so its"
           " controls are not recorded")
NO_FORM_USED = "No examination form was used."
DNA = "dna"
NOT_DNA = "This is not a DNA result"
NOT_SAID = ("the exhibit is marked for DNA examination and this version has another form, without the"
            " examiner's statement \"this is not a DNA result\"")
MARK_GONE = "the mark was taken back after a result was typed, so its rules still apply"
CANNOT_CHECK = "CaseLens cannot check whether this statement is true."
MAX_RESULT = 4000
NOT_VERIFIED = "Roles are labels. Identity is not verified."
NO_QUESTION = "no question recorded"
NOT_RECORDED = "not recorded"
LETTER_FIELDS = {"laboratory": "Laboratory", "memo": "Memo number",
                 "case_ref": "Case reference (FIR or DD entry)", "station": "Police station",
                 "officer": "Investigating officer", "authority": "Forwarding authority"}
# From the guidelines that letter.SOURCE names.
ENCLOSURES = ("Copy of the FIR or DD entry", "Copy of the seizure memo", "Sample seal",
              "Copy of the medico-legal examination, if any",
              "Copy of the post-mortem report, in a case of death",
              "Copy of the statements of relatives or witnesses",
              "Copy of the medical treatment given before death, if any", "Road certificate")


@dataclass(frozen=True)
class Entry:
    sequence: int  # its custody log entry
    kind: str  # one of KINDS
    data: dict | None  # None: the entry it corrects was made by mistake
    actor: str
    entered: datetime
    corrects: int | None
    why: str

    @property
    def at(self):
        """The time it is about, or None if that is not known."""
        return _time(self.data["at"], self.data["zone"]) if self.data else None


@dataclass
class State:
    entries: list = field(default_factory=list)  # every one, in the order entered
    problems: list = field(default_factory=list)  # any of these withholds the record

    @property
    def seen(self):
        """Its latest entry, so a change made elsewhere is noticed."""
        return self.entries[-1].sequence if self.entries else 0

    def corrected_by(self, entry):
        return next((e for e in self.entries if e.corrects == entry.sequence), None)

    def first(self, entry):
        """The first version of an entry that was corrected."""
        while entry.corrects:
            entry = next(e for e in self.entries if e.sequence == entry.corrects)
        return entry

    def number(self, entry):
        """Its number among its kind. A correction keeps it, and it is never used again."""
        firsts = [e for e in self.entries if e.kind == entry.kind and not e.corrects]
        return firsts.index(self.first(entry)) + 1

    def current(self, kind):
        """The entries that count, each in the place of the one it corrects."""
        latest = []
        for entry in (e for e in self.entries if e.kind == kind and not e.corrects):
            while newer := self.corrected_by(entry):
                entry = newer
            if entry.data is not None:
                latest.append(entry)
        return latest

    def standing(self, entry):
        newer = self.corrected_by(entry)
        return "; ".join(filter(None, (
            f"corrects entry {entry.corrects}: {entry.why}" if entry.corrects else "",
            f"corrected by entry {newer.sequence}" if newer else "")))

    def questions(self, exhibit_id):
        return [e for e in self.current(QUESTION) if exhibit_id in e.data["exhibits"]]

    def submissions(self, exhibit_id):
        return [e for e in self.current(SUBMISSION) if exhibit_id in e.data["exhibits"]]

    def decisions(self, exhibit_id):
        """By their times, so that one entered late takes its own place."""
        return in_order([e for e in self.current(DECISION) if e.data["exhibit"] == exhibit_id])

    def standing_decision(self, exhibit_id):
        made = self.decisions(exhibit_id)
        return made[-1] if made else None

    def about(self, kind, exhibit_id):
        return [e for e in self.current(kind) if e.data["exhibit"] == exhibit_id]

    def versions(self, result):
        """Every version of a result, first to last."""
        chain = [self.first(result)]
        while newer := self.corrected_by(chain[-1]):
            chain.append(newer)
        return [e for e in chain if e.data is not None]

    def reviews(self, version):
        """The reviews of exactly this version, by their times."""
        return in_order([e for e in self.current(REVIEW)
                         if e.data["result"] == version.sequence])

    def drafts(self, version):
        """The AI drafts made for exactly this version. None of them was checked."""
        return [e for e in self.current(DRAFT) if e.data["result"] == version.sequence]

    def narrative(self, version):
        """The text that the examiner edited and approved for exactly this version, or None."""
        return next((e for e in self.current(NARRATIVE) if e.data["result"] == version.sequence), None)

    def narrative_after(self, version, approval):
        """Whether its narrative was entered, changed or taken back after an approval."""
        return any(e.kind == NARRATIVE and self.first(e).data["result"] == version.sequence
                   and e.sequence > approval.sequence for e in self.entries)

    def explained(self, version, flag):
        """What was said about a flag on the form of this version. It never clears the flag."""
        return [e for e in self.current(EXPLANATION)
                if e.data["result"] == version.sequence and e.data["flag"] == flag]

    def explained_until(self, version, flag, last):
        """(what was said about a flag as it stood at entry last, how many were entered since)."""
        about = [e for e in self.entries if e.kind == EXPLANATION and e.data
                 and e.data["result"] == version.sequence and e.data["flag"] == flag]
        then = [e for e in about if e.sequence <= last
                and not ((newer := self.corrected_by(e)) and newer.sequence <= last)]
        return then, sum(e.sequence > last for e in about)

    def replaced(self, version):
        """(number, version, what was wrong) for the versions this one stands in for.

        Those are the ones before it, back to the last released one, that had a control that failed or
        was not recorded, or a hash mismatch. They were never released.
        """
        found = []
        for number, v in enumerate(self.versions(version), 1):
            if v is version:
                break
            if self.releases_of(v):
                found = []
            elif held := forms.held_back(v.data.get("form")):
                found.append((number, v, held))
        return found

    def taken_back(self, exhibit_id):
        """(result, version, entry, what was wrong, the entry that took it back) for results on this
        exhibit that were taken back as a mistake after such a run. Taking one back does not hide it."""
        found = []
        for first in (e for e in self.entries if e.kind == RESULT and not e.corrects):
            chain = [first]
            while newer := self.corrected_by(chain[-1]):
                chain.append(newer)
            if chain[-1].data is not None or first.data["exhibit"] != exhibit_id:
                continue
            found += [(self.number(first), number, v, held, chain[-1])
                      for number, v in enumerate(chain[:-1], 1)
                      if (held := forms.held_back(v.data.get("form")))]
        return found

    def releases_of(self, version):
        return [r for r in self.current(RELEASE) if r.data["result"] == version.sequence]

    def _withdrawn_by(self, release):
        return next((e for e in self.current(WITHDRAWAL)
                     if e.data["release"] == release.sequence), None)

    def withdrawn(self, version):
        """The latest withdrawal of this version, even if it was released again since, or None."""
        return next((e for e in reversed(self.current(WITHDRAWAL))
                     if e.data["result"] == version.sequence), None)

    def _counting(self, version):
        """Its reviews, without those from before a withdrawal."""
        gone = self.withdrawn(version)
        return [r for r in self.reviews(version) if not gone or r.sequence > gone.sequence]

    def sent_back(self, version):
        """Whether its latest review sent it back, by the times typed or by when it was entered.

        Both count, or a wrong time could hide it behind an older approval.
        """
        made = self._counting(version)
        return bool(made) and REJECTED in (made[-1].data["choice"],
                                           max(made, key=lambda r: r.sequence).data["choice"])

    def approval(self, version):
        """The approval that counts for exactly this version, or None."""
        made = self._counting(version)
        return made[-1] if made and not self.sent_back(version) else None

    def release_of(self, version):
        """The release of this version that was not withdrawn, or None."""
        return next((e for e in self.current(RELEASE) if e.data["result"] == version.sequence
                     and not self._withdrawn_by(e)), None)

    def releases(self, result):
        """The release history of a result: (version, release, its withdrawal or None)."""
        return [(v, r, self._withdrawn_by(r)) for v in self.versions(result)
                for r in self.current(RELEASE) if r.data["result"] == v.sequence]

    def released_now(self, result):
        """The version of a result whose release stands, or None. A later release replaces one."""
        history = self.releases(result)
        return history[-1][0] if history and not history[-1][2] else None

    def released_notes(self, exhibit_id):
        """(note, what to call it, the releases it was part of) for every released version.

        A release of a result takes the notes on its exhibit with it, as they stood then.
        """
        history = [r for result in self.about(RESULT, exhibit_id) for r in self.releases(result)]
        found = []
        for first in (e for e in self.entries if e.kind == NOTE and not e.corrects):
            chain = [first]
            while newer := self.corrected_by(chain[-1]):
                chain.append(newer)
            if first.data["exhibit"] != exhibit_id:
                continue
            for i, note in enumerate(chain):
                until = chain[i + 1].sequence if i + 1 < len(chain) else None
                part_of = [(out, back) for _, out, back in history if note.sequence < out.sequence
                           and (until is None or out.sequence < until)]
                if note.data is None or not part_of:
                    continue
                if all(back for _, back in part_of):
                    label = WITHDRAWN
                elif until is None:
                    label = RELEASED
                elif chain[-1].data is None:
                    label = f"{RELEASED}, taken back since"
                elif any(out.sequence > until for _, out, _ in history):
                    label = "superseded by a later released version"
                else:
                    label = SUPERSEDED
                found.append((note, label, [out for out, _ in part_of]))
        return found

    def shown(self, result):
        """(version, what to call it) for every released version and the latest one."""
        versions, history = self.versions(result), self.releases(result)
        out = [v for v in versions if any(v is r[0] for r in history)]
        found = []
        for v in versions:
            if v in out:
                newest = versions.index(out[-1]) + 1
                found.append((v, WITHDRAWN if not self.release_of(v)
                              else f"superseded by version {newest}" if v is not out[-1]
                              else RELEASED if v is versions[-1] else SUPERSEDED))
            elif v is versions[-1]:
                found.append((v, UNRELEASED))
        return found

    def last_step(self, version):
        """The entry of its last release or withdrawal. What was entered since is not released."""
        return max(e.sequence for v, out, back in self.releases(version) if v is version
                   for e in (out, back) if e)

    def last_release(self, version):
        """The entry of its last release. What was said about it since was not approved."""
        return max(out.sequence for v, out, _ in self.releases(version) if v is version)

    def locked(self, entry, data):
        """Whether an entry can no longer be corrected in this way. data None: taken back."""
        if entry.kind in compare.KINDS:
            return compare.locked(self, entry, data)
        if entry.kind in (RELEASE, WITHDRAWAL, DRAFT):
            return True
        if entry.kind == NARRATIVE:  # it was part of what was released
            return any(r.data["result"] == entry.data["result"] for r in self.current(RELEASE))
        if entry.kind == REVIEW:
            return any(e.data["result"] == entry.data["result"] and e.sequence > entry.sequence
                       for e in self.current(RELEASE))
        return entry.kind == RESULT and data is None and bool(self.releases(entry))

    def workers(self, exhibit_id):
        """Every name that was assigned to an exhibit, or gave or typed its notes, comparisons or results.

        Entries that were corrected count too, or a correction could make room for a review.
        """
        names = set()
        for e in self.entries:
            if e.kind in WORK and e.data and e.data["exhibit"] == exhibit_id:
                names |= {e.data["by"]} | ({e.actor} if e.kind != ASSIGNMENT else set())
        return names


def _known(state, ids):
    return all(any(e.id == i for e in state.exhibits) for i in ids)


def read_lab(entries, folder):
    """The lab record in a checked custody log, or None if there is none."""
    entries = [e for e in entries if e.action.startswith(LAB_PREFIX)]
    if not entries:
        return None
    state = State()

    def apply(entry, data):
        record = json.loads(data)
        if entry.action not in KINDS:
            raise ValueError("unknown lab entry")
        state.entries.append(Entry(entry.sequence, entry.action, record["data"], entry.actor,
                                   entry.timestamp, record["corrects"], record["why"]))

    read_files(entries, folder, "lab", state.problems, apply)
    return state


def seal_at(exhibit, moment):
    """The seal number that was on it at a time, going by the record. "" if there was none.

    moment None: as the record stands now.
    """
    seal = ""
    for event in in_order(exhibit.current()):
        if moment and event.at and event.at > moment:
            break
        if event.kind in (COLLECTED, SEALED, RESEALED):
            seal = event.seal
        elif event.kind == OPENED:
            seal = ""
    return seal


def trip_back(exhibit, decision):
    """The first handover or return recorded after an exhibit was sent back, or None."""
    return next((e for e in in_order(exhibit.current()) if e.kind in (HANDED_OVER, RETURNED)
                 and (e.at > decision.at if e.at and decision.at
                      else e.sequence > decision.sequence)), None)


def named(name, state):
    """A registered name as it was entered, with the one it was replaced with, if any."""
    now = name_now(name, state)
    return name if now == name else f"{name} (now {now})"


def second_person(name, exhibit_id, state, held):
    """Whether this name differs from everyone who worked on the exhibit. Only names are compared."""
    return not any(same_name(name_now(name, held), name_now(other, held))
                   for other in state.workers(exhibit_id))


def form_flags(version):
    """{name: words} for what needs an explanation: on the form of a result, or outcomes that differ."""
    form = version.data.get("form")  # results from before there were forms have none
    return (forms.flags(form, examined_on(version)) if form else {}) | version.data.get("differ", {})


def needs_reason(version):
    """Why an approval needs a written reason, or "": hashes or outcomes that do not agree."""
    form, found = version.data.get("form"), []
    if form and forms.mismatches(form):
        found.append("The hashes on this form do not match")
    if version.data.get("differ"):
        found.append("Two outcomes that this result covers differ")
    return ". ".join(found)


def examined_on(version):
    """The date as it was typed, in its own time zone, or None if it is not known."""
    return datetime.strptime(version.data["at"], TIME).date() if version.data["at"] else None


def blocked(state, held, version):
    """Why this version of a result cannot be released yet. Empty: it can."""
    exhibit = version.data["exhibit"]
    desk, approval = state.standing_decision(exhibit), state.approval(version)
    missing = [] if desk and desk.data["choice"] == ACCEPTED else [NOT_ACCEPTED]
    if approval is None:
        missing.append(NEW_REVIEW if state.withdrawn(version) else NO_APPROVAL)
    elif not all(second_person(n, exhibit, state, held)
                 for n in (approval.data["by"], approval.actor)):
        missing.append(NOT_SECOND)
    missing += compare.unseen(state, exhibit, approval)
    if approval and state.narrative_after(version, approval):
        missing.append(NARRATIVE_NEWER)
    form = version.data.get("form")
    if form:
        missing += forms.blocking(form)
    item = held.get(exhibit)
    if dna_rules(state, item):
        why = "" if item.dna else f" ({MARK_GONE})"
        if not form:
            missing.append(NO_FORM + why)
        elif form["definition"]["id"] != DNA and not version.data.get("not_dna"):
            missing.append(NOT_SAID + why)
    return missing + compare.missing(state, version)


def dna_rules(state, exhibit):
    """Whether the release rules of DNA apply: it is marked, or was at any time since its first result.

    Otherwise taking the mark back would open a release that its controls had blocked.
    """
    first = next((e.sequence for e in (state.entries if state else ())
                  if e.kind == RESULT and e.data and e.data["exhibit"] == exhibit.id), None)
    return exhibit.dna or first is not None and (
        exhibit.dna_at(first) or any(m.on and m.sequence > first for m in exhibit.marks))


def _exhibits(data, state, must):
    ids = list(dict.fromkeys(data["exhibits"]))
    if must and not ids:
        raise ValueError("exhibits: choose at least one")
    if not _known(state, ids):
        raise ValueError("exhibits: choose from the exhibits in this case")
    return ids


def _zone(data):
    if data["zone"] not in ZONES:
        raise ValueError("choose a time zone from the list")
    return data["zone"]


def _question(data, state, *_):
    return {"text": plain(data["text"], "the question", MAX_TEXT),
            "exhibits": _exhibits(data, state, must=False)}


def _submission(data, state, *_):
    if not set(data["enclosures"]) <= set(ENCLOSURES):
        raise ValueError("choose each enclosure from the list")
    return {**{name: _optional(data[name], label.lower())
               for name, label in LETTER_FIELDS.items()},
            "exhibits": _exhibits(data, state, must=True),
            "at": _checked_time(data["at"], "time of the submission"), "zone": _zone(data),
            "enclosures": [e for e in ENCLOSURES if e in data["enclosures"]]}


def _decision(data, state, *_):
    if data["choice"] not in (ACCEPTED, SENT_BACK):
        raise ValueError("choose whether to accept it or return it")
    if not _known(state, [data["exhibit"]]):
        raise ValueError("exhibit: choose one from this case")
    reason = data["reason"]
    return {"exhibit": data["exhibit"], "choice": data["choice"],
            "by": state.registered(data["by"], "who decided", (PERSON,)),
            "at": _checked_time(data["at"], "time of the decision"), "zone": _zone(data),
            "reason": plain(reason, "the reason", MAX_TEXT)
            if reason.strip() or data["choice"] == SENT_BACK else ""}


def _work(data, state, old, who, what):
    if not _known(state, [data["exhibit"]]):
        raise ValueError("exhibit: choose one from this case")
    if old and old.data["exhibit"] != data["exhibit"]:
        raise ValueError("exhibit: a correction stays with the same exhibit. Take the entry back"
                         " as a mistake and make a new one")
    return {"exhibit": data["exhibit"], "by": state.registered(data["by"], who, (PERSON,)),
            "at": _checked_time(data["at"], f"time of the {what}"), "zone": _zone(data)}


def _assignment(data, state, _, old, __):
    return _work(data, state, old, "who is assigned", "assignment")


def _note(data, state, _, old, __):
    return {**_work(data, state, old, "who examined it", "note"),
            "text": forms.as_typed(data["text"], "the note", MAX_RESULT)}


def _result(data, state, lab, old, _):
    made = {**_work(data, state, old, "who examined it", "result"),
            "text": forms.as_typed(data["text"], "the result", MAX_RESULT)}
    given, before = data.get("form"), old and old.data.get("form")
    if before and (not given or given["id"] != before["definition"]["id"]):
        raise ValueError("form: a correction keeps the examination form of the first version")
    if given:
        made["form"] = forms.filled(given["id"], given["values"])
    if said := data.get("not_dna"):  # never taken over from the version that is corrected
        if said is not True or not given or given["id"] == DNA or not dna_rules(
                lab, state.get(made["exhibit"])):
            raise ValueError(f"\"{NOT_DNA}\" is only for a result with another form, on an exhibit that"
                             " is marked for DNA examination")
        made["not_dna"] = True
    if covers := compare.checked_covers(data.get("covers") or [], made["exhibit"], lab):
        made |= {"covers": covers, "differ": compare.disagreements(lab, covers)}
    return made


def _explanation(data, state, lab, old, _):
    if old and (old.data["result"], old.data["flag"]) != (data["result"], data["flag"]):
        raise ValueError("flag: a correction stays with the same flag")
    version = (next(e for e in lab.entries if e.sequence == data["result"]) if old
               else _version(data, lab))
    if data["flag"] not in form_flags(version):
        raise ValueError("flag: choose one from the list")
    return {"result": version.sequence, "flag": data["flag"],
            "by": state.registered(data["by"], "who explained it", (PERSON,)),
            "at": _checked_time(data["at"], "time of the explanation"), "zone": _zone(data),
            "text": plain(data["text"], "the explanation", MAX_TEXT)}


def _to_narrate(data, lab):
    version = _version(data, lab)
    if not version.data.get("form"):
        raise ValueError("result: only a result with an examination form can have a narrative")
    if lab.releases_of(version):
        raise ValueError("result: this version was released, so nothing can be added to it. A correction"
                         " makes a new version")
    return version


def _draft(data, state, lab, _, actor):
    """The gaps are filled in here, from the record, so a draft cannot bring in a fact of its own."""
    version = _to_narrate(data, lab)
    if why := narrative.refused(data["template"], version.data["form"]["definition"]):
        raise ValueError(f"draft: {why}")
    if data["model"] != MODEL or not re.fullmatch(r"[0-9a-f]{64}", data["digest"]):
        raise ValueError(f"draft: it names no approved local model ({MODEL}) with its digest")
    exhibit = version.data["exhibit"]
    return {"result": version.sequence, "exhibit": exhibit, "by": version.data["by"], "at": "", "zone": "UTC",
            "template": data["template"], "text": narrative.fill(
                data["template"], narrative.recorded(version, state.get(exhibit).number)),
            "model": data["model"], "digest": data["digest"], "prompt_sha256": narrative.PROMPT_SHA256}


def _narrative(data, state, lab, old, _):
    version = _to_narrate(data, lab)
    if old and old.data["result"] != version.sequence:
        raise ValueError("result: this narrative belongs to another version. Make a new one")
    if not old and lab.narrative(version):
        raise ValueError("result: this version has a narrative. Correct that one")
    draft = next((d for d in lab.drafts(version) if d.sequence == data["draft"]), None)
    if draft is None:
        raise ValueError("draft: choose a draft of this version")
    if data["approved"] is not True:
        raise ValueError("approve: the examiner must say that every sentence was checked and is approved")
    text = forms.as_typed(data["text"], "the narrative", MAX_RESULT)
    if any(narrative.same_text(text, d.data["text"]) for d in lab.drafts(version)):
        raise ValueError(f"text: this is still the draft as the model wrote it ({narrative.MARK})."
                         " Edit it before you approve it")
    by = state.registered(data["by"], "who approved it", (PERSON,))
    if not same_name(name_now(by, state), name_now(version.data["by"], state)):
        raise ValueError("who approved it: only the examiner of this result can approve its narrative")
    made = {"result": version.sequence, "exhibit": version.data["exhibit"], "draft": draft.sequence,
            "by": by, "at": _checked_time(data["at"], "time of the approval"), "zone": _zone(data),
            "text": text, "approved": True}
    _not_before(made, version, "time of the approval: it is before the result")
    return made


def _version(data, lab):
    found = next((e for e in lab.current(RESULT) if e.sequence == data["result"]), None)
    if found is None:
        raise ValueError("result: choose the latest version of a result")
    return found


RULE = ("was assigned to this exhibit, or gave or typed its notes or results, so a second person"
        " is needed")


def _typed_by_second(version, lab, state, actor):
    if not second_person(actor, version.data["exhibit"], lab, state):
        raise ValueError(f"your name: {actor} {RULE}")


def _second(data, version, lab, state, actor, who):
    """The registered name, if it and the one who types this did not work on the exhibit."""
    name = state.registered(data["by"], who, (PERSON,))
    if not second_person(name, version.data["exhibit"], lab, state):
        raise ValueError(f"{who}: {name} {RULE}")
    _typed_by_second(version, lab, state, actor)
    return name


def _review(data, state, lab, old, actor):
    version = _version(data, lab)
    if old and old.data["result"] != version.sequence:
        raise ValueError("result: this review belongs to another result. Take it back, and make a new one")
    if lab.release_of(version):
        raise ValueError("result: this version is already released. A correction makes a new one")
    if data["choice"] not in (APPROVED, REJECTED):
        raise ValueError("choose whether to approve it or send it back")
    reason = data["reason"]
    made = {"result": version.sequence, "choice": data["choice"],
            "by": _second(data, version, lab, state, actor, "who reviewed it"),
            "at": _checked_time(data["at"], "time of the review"), "zone": _zone(data),
            "reason": plain(reason, "the reason", MAX_TEXT)
            if reason.strip() or data["choice"] == REJECTED or needs_reason(version) else ""}
    _not_before(made, lab.withdrawn(version), "time of the review: it is before the withdrawal")
    return made


def _not_before(made, earlier, message):
    """Refuse a time before that of an earlier entry. Unknown times are not compared."""
    at = _time(made["at"], made["zone"])
    if at and earlier and earlier.at and at < earlier.at:
        raise ValueError(message)


def _release(data, state, lab, _, actor):
    version = _version(data, lab)
    if lab.release_of(version):
        raise ValueError("result: this version is already released")
    if missing := blocked(lab, state, version):
        raise ValueError(f"result: it cannot be released yet: {'; '.join(missing)}")
    made = {"result": version.sequence,
            "by": _second(data, version, lab, state, actor, "who released it"),
            "at": _checked_time(data["at"], "time of the release"), "zone": _zone(data)}
    _not_before(made, lab.approval(version), "time of the release: it is before the approval")
    _not_before(made, lab.withdrawn(version), "time of the release: it is before the withdrawal")
    return made


def _withdrawal(data, state, lab, _, actor):
    version = next((v for r in lab.current(RESULT) if (v := lab.released_now(r))
                    and v.sequence == data["result"]), None)
    if version is None:
        raise ValueError("result: choose one that is released now")
    release = lab.release_of(version)
    made = {"result": version.sequence, "release": release.sequence,
            "by": _second(data, version, lab, state, actor, "who withdrew it"),
            "at": _checked_time(data["at"], "time of the withdrawal"), "zone": _zone(data),
            "reason": plain(data["reason"], "the reason", MAX_TEXT)}
    _not_before(made, release, "time of the withdrawal: it is before the release")
    return made


CHECKED = {QUESTION: _question, SUBMISSION: _submission, DECISION: _decision,
           ASSIGNMENT: _assignment, NOTE: _note, RESULT: _result, REVIEW: _review,
           RELEASE: _release, WITHDRAWAL: _withdrawal, EXPLANATION: _explanation,
           DRAFT: _draft, NARRATIVE: _narrative, **compare.CHECKED}


class Lab(CaseRecord):
    def __init__(self, log):
        super().__init__(log, LABS / log.case_id)

    def read(self):
        return read_lab(self.log.entries(), self.folder) or State()

    def record(self, review, kind, data, actor, seen, simulated, corrects=None, why=""):
        """Make one entry and return its number. review: the checked case that was on screen.

        corrects: the entry it replaces. data None: that one was entered by mistake.
        """
        if data is None and corrects is None:
            raise ValueError("only a correction can say that an entry was made by mistake")
        if not simulated:
            raise ValueError("confirm that this is made-up, simulated text")
        actor = plain(actor, "your name", MAX_NAME)
        why = plain(why, "why this is corrected", MAX_TEXT) if corrects is not None else ""
        with self._alone():
            state, held = self._ready(review)
            if state.seen != seen:
                raise ValueError("the lab record has changed since it was shown; look at it again")
            if corrects is not None and corrects not in {e.sequence for e in state.current(kind)}:
                raise ValueError(f"entry {corrects} cannot be corrected here")
            old = next((e for e in state.entries if e.sequence == corrects), None)
            if old and state.locked(old, data):
                if kind in compare.KINDS:
                    raise ValueError(f"entry {corrects} {compare.STAYS}")
                if kind == DRAFT:
                    raise ValueError(f"entry {corrects} is a draft, which stays as it was made. Ask for a new one")
                raise ValueError(f"entry {corrects} belongs to a released result, so it stays as it"
                                 " is. Correct the result, which makes a new version, or withdraw it")
            if data is None and kind == REVIEW and old.data["choice"] == REJECTED:
                # An older approval could count again.
                _typed_by_second(next(e for e in state.entries if e.sequence == old.data["result"]),
                                 state, held, actor)
            if data is not None:
                data = CHECKED[kind](data, held, state, old, actor)
            self._keep(kind, KINDS[kind], actor, {
                "simulated": True, "role_label": ROLES[kind], "data": data, "corrects": corrects,
                "why": why})
            return self.log.entries()[-1].sequence

    def _ready(self, review):
        """(lab record, exhibits), read again, if something new can be put in this case."""
        if self.log.case_id.lower() == KNOWLEDGE_LOG.lower():
            raise ValueError(f"the case id {KNOWLEDGE_LOG} is reserved for the knowledge base")
        if review.problems and not review.empty:
            raise ValueError("nothing can be added while the case's checks fail")
        if review.data_label == OWN_EXPERIMENT:
            raise ValueError("the lab workflow is for simulated cases only")
        entries = self.log.entries()
        state = read_lab(entries, self.folder) or State()
        held = read_exhibits(entries, exhibits.EXHIBITS / self.log.case_id) or ExhibitState()
        if state.problems or held.problems:
            raise ValueError("; ".join(state.problems + held.problems))
        return state, held
