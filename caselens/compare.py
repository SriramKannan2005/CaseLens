"""The comparison register: what was compared with what, by whom, and what each examiner said.

Its entries are lab entries, kept and corrected like the others. Nothing here compares anything:
there is no matching, no score and no ranking. An outcome is only what an examiner typed.

The order matters, so the record keeps it. The questioned print is described before a reference
is shown, showing one is an entry, and a change made after that says so. Neither examiner's
outcome is shown until both are saved. There is no login, so all of this hides things on the
screens only.
"""

import random
import re
from dataclasses import dataclass

from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.exhibits import PERSON as HUMAN
from caselens.exhibits import ZONES, _checked_time, name_now, same_name
from caselens.forms import as_typed
from caselens.importer import LAB_PREFIX

PERSON, REFERENCE = LAB_PREFIX + "PERSON", LAB_PREFIX + "REFERENCE"
QUESTIONED, CANDIDATES = LAB_PREFIX + "QUESTIONED", LAB_PREFIX + "CANDIDATES"
SHOWN, COMPARISON = LAB_PREFIX + "SHOWN", LAB_PREFIX + "COMPARISON"
KINDS = {PERSON: "persons", REFERENCE: "references", QUESTIONED: "questioned",
         CANDIDATES: "candidates", SHOWN: "shown", COMPARISON: "comparisons"}
WORK = (QUESTIONED, CANDIDATES, SHOWN, COMPARISON)  # whoever is named in one cannot review the result
ROLE_LABELS = {PERSON: "Officer", REFERENCE: "Officer", QUESTIONED: "Examiner",
               CANDIDATES: "Examiner", SHOWN: "Examiner", COMPARISON: "Examiner"}
ROLES = ("complainant", "witness", "had lawful access", "person asked for a sample", "not stated")
FIRST, SECOND = "examiner", "second examiner"
PLACES = (FIRST, SECOND)
INCONCLUSIVE, NOT_COMPARED = "inconclusive", "not compared"


@dataclass(frozen=True)
class Discipline:
    name: str
    thing: str  # what is questioned
    outcomes: tuple
    label: str = ""  # stands beside every outcome


DISCIPLINES = {
    "fingerprint": Discipline("Fingerprint", "print",
                              ("identification", "exclusion", INCONCLUSIVE, NOT_COMPARED)),
    "face": Discipline("Face", "image", ("possible lead", "exclusion", INCONCLUSIVE, NOT_COMPARED),
                       "Investigative lead, not an identification"),
}

CODE = re.compile(r"(?=[A-Za-z0-9-]*[0-9])[A-Za-z][A-Za-z0-9-]{0,19}")
RANKED = re.compile(r"rank|score|percent|match", re.IGNORECASE)
MAX_CANDIDATES, MAX_WORDS = 50, 4000
SHUFFLE = random.SystemRandom()

NO_ALGORITHM = ("CaseLens compares nothing itself: no matching, no score and no ranking. Each outcome"
                " is what an examiner typed.")
SCREENS_ONLY = ("There is no login, so this hides things on the screens only. It cannot stop someone from"
                " looking elsewhere.")
HELP = ("Outcomes are hidden until both examiners have saved theirs.")
PLACEHOLDER = "PLACEHOLDER: no real print or face is shown"
HIDDEN = "Recorded, and hidden until an entry shows it"
WAITING = "One examiner's outcome is saved. It is hidden until the other one is saved."
AFTER = "after the reference was shown"
CHANGED = "changed after both outcomes were shown"
SHUFFLED = "Shown in a shuffled order, which means nothing. Ranks and scores are not accepted."
DIFFER = "The two outcomes differ"


@dataclass(frozen=True)
class Target:
    """What a questioned print can be compared with."""
    key: str
    entry: object  # the reference or the candidate list
    code: str  # of the person, or of the candidate
    number: int  # of the reference or the list, among its kind


def items(state, exhibit_id=None):
    """The questioned prints and images as they stand now."""
    return [e for e in state.current(QUESTIONED)
            if exhibit_id is None or e.data["exhibit"] == exhibit_id]


def item(state, sequence):
    """The latest version of a questioned item, from the entry number of any version."""
    found = next((e for e in state.entries if e.sequence == sequence and e.kind == QUESTIONED), None)
    return found and next((e for e in items(state) if state.first(e) is state.first(found)), None)


def _of(state, kind, questioned):
    first = state.first(item(state, questioned)).sequence
    return [e for e in state.current(kind) if e.data["questioned"] == first]


def targets(state, questioned):
    """Every reference of the same discipline, and every candidate typed for this item."""
    kind = item(state, questioned).data["kind"]
    found = [Target(f"R{e.sequence}", e, e.data["person"], state.number(e))
             for e in state.current(REFERENCE) if e.data["kind"] == kind]
    return found + [Target(f"C{e.sequence}:{code}", e, code, state.number(e))
                    for e in _of(state, CANDIDATES, questioned) for code in e.data["candidates"]]


def shown(state, questioned):
    """{target key: the entry that showed it}"""
    return {e.data["target"]: e for e in _of(state, SHOWN, questioned)}


def outcomes(state, questioned, key):
    """{place: its outcome as it stands now}. Not for a screen, unless both are there."""
    return {e.data["place"]: e for e in _of(state, COMPARISON, questioned) if e.data["target"] == key}


def is_open(state, comparison):
    """Whether both examiners have saved an outcome, so that both can be shown."""
    return len(outcomes(state, comparison.data["questioned"], comparison.data["target"])) == 2


def differ(state, questioned, key):
    both = outcomes(state, questioned, key)
    return len(both) == 2 and both[FIRST].data["outcome"] != both[SECOND].data["outcome"]


def is_after(state, entry):
    """Whether a description of a questioned item was saved after a reference was shown."""
    return any(e.kind == SHOWN and e.sequence < entry.sequence and e.data["kind"] == entry.data["kind"]
               for e in state.entries)


def is_shown(state, entry):
    """Whether any entry showed this reference, or a candidate of this list."""
    return any(e.data["entry"] == entry.sequence for e in state.current(SHOWN))


def is_hidden(state, entry):
    """Whether a screen must not show what this entry says yet."""
    if entry.data is None:
        return False
    if entry.kind == COMPARISON:
        return not is_open(state, entry)
    return entry.kind in (REFERENCE, CANDIDATES) and not is_shown(state, entry)


def locked(state, entry, data):
    """Whether an entry can no longer be changed in this way. data None: taken back."""
    if entry.kind == SHOWN:
        return True
    if entry.kind in (REFERENCE, CANDIDATES):  # never changed; a wrong one is taken back before it is shown
        return data is not None or is_shown(state, entry)
    if entry.kind == PERSON:
        return data is None and any(e.data["person"] == entry.data["code"]
                                    for e in state.current(REFERENCE))
    if entry.kind == QUESTIONED:
        return data is None and any(_of(state, k, entry.sequence)
                                    for k in (CANDIDATES, SHOWN, COMPARISON))
    return entry.kind == COMPARISON and (data is None or not is_open(state, entry))


STAYS = ("stays as it is. A reference or a list can be taken back only before it is shown, and an outcome"
         " can be corrected only after both are saved")


def covered(state, version):
    """The comparison entries that a version of a result lists, as they were then."""
    wanted = version.data.get("covers", ())
    return [e for e in state.entries if e.sequence in wanted]


def unseen(state, exhibit_id, approval):
    """The descriptions that were changed since an approval, so that the reviewer did not see them."""
    return [f"the description of {e.data['item']} was changed after the approval, so it needs a new review"
            for e in items(state, exhibit_id) if approval and e.sequence > approval.sequence]


def missing(state, version):
    """What stops the release of a result on an exhibit with a questioned print or image."""
    found, needed, covers = [], [], version.data.get("covers", [])
    for entry in items(state, version.data["exhibit"]):
        name, opened = entry.data["item"], shown(state, entry.sequence)
        to_do = [t for t in targets(state, entry.sequence)
                 if t.key in opened or t.entry.kind == CANDIDATES]
        if not to_do:
            found.append(f"{name}: nothing was compared with it")
        for t in to_do:
            both = outcomes(state, entry.sequence, t.key)
            if len(both) < 2:
                found.append(f"{name}: {label(t)} has no outcome of both examiners")
            needed += [e.sequence for e in both.values() if len(both) == 2]
    if left := sorted(set(needed) - set(covers)):
        found.append("this version does not list comparison "
                     + ("entry " if len(left) == 1 else "entries ") + ", ".join(map(str, left)))
    return found


def label(target):
    """What a target is called before it is shown: no code of a person."""
    if target.entry.kind == REFERENCE:
        return f"reference sample {target.number}"
    return f"candidate {target.entry.data['candidates'].index(target.code) + 1} of list {target.number}"


def disagreements(state, covers):
    """{name of the flag: words} for outcomes that a result covers and that differ."""
    found = {}
    for e in (e for e in state.entries if e.sequence in covers and e.data["place"] == FIRST):
        q, key = e.data["questioned"], e.data["target"]
        if differ(state, q, key):
            t = next(t for t in targets(state, q) if t.key == key)
            found[f"differ_{q}_{key}"] = f"{item(state, q).data['item']}, {label(t)}: {DIFFER.lower()}"
    return found


# What can be recorded

def _made(data, state, who, what):
    if data["zone"] not in ZONES:
        raise ValueError("choose a time zone from the list")
    return {"by": state.registered(data["by"], who, (HUMAN,)),
            "at": _checked_time(data["at"], f"time of the {what}"), "zone": data["zone"]}


def _kind(data):
    if data["kind"] not in DISCIPLINES:
        raise ValueError("kind: choose one from the list")
    return data["kind"]


def _exhibit(data, state):
    if not any(e.id == data["exhibit"] for e in state.exhibits):
        raise ValueError("exhibit: choose one from this case")
    return data["exhibit"]


def _code(text, what):
    text = text.strip()
    if not CODE.fullmatch(text):
        raise ValueError(f"{what} must be a code of 1 to 20 letters, digits and dashes, starting with a"
                         " letter and with a digit in it, such as P-1. Never a name")
    return text


def _person(data, _, lab, old, __):
    code = _code(data["code"], "the case code")
    if old and code != old.data["code"]:
        raise ValueError("the case code stays with its person. Add another person instead")
    if not old and any(e.data["code"].casefold() == code.casefold() for e in lab.entries
                       if e.kind == PERSON and e.data):
        raise ValueError(f"the case code {code} is already used in this case")
    if data["role"] not in ROLES:
        raise ValueError("role: choose one from the list")
    return {"code": code, "role": data["role"]}


def _reference(data, state, lab, _, __):
    if data["person"] not in [e.data["code"] for e in lab.current(PERSON)]:
        raise ValueError("person: choose a case code from the list")
    return {"kind": _kind(data), "exhibit": _exhibit(data, state), "person": data["person"],
            "authority": plain(data["authority"], "the authority reference", MAX_NAME)}


def _questioned(data, state, _, old, __):
    kind, exhibit = _kind(data), _exhibit(data, state)
    if old and (kind, exhibit) != (old.data["kind"], old.data["exhibit"]):
        raise ValueError("exhibit: a correction stays with the same exhibit and kind")
    return {**_made(data, state, "who examined it", "examination"), "kind": kind, "exhibit": exhibit,
            "item": plain(data["item"], "the name of the print or image", MAX_NAME),
            "text": as_typed(data["text"], "the description", MAX_WORDS)}


def _item(data, lab):
    found = item(lab, data["questioned"])
    if found is None:
        raise ValueError("questioned: record the questioned print or image first, then choose it")
    return found, {"questioned": lab.first(found).sequence, "exhibit": found.data["exhibit"],
                   "kind": found.data["kind"]}


def _candidates(data, state, lab, _, __):
    _, of = _item(data, lab)
    codes = [line.strip() for line in data["candidates"].splitlines() if line.strip()]
    if not 1 <= len(codes) <= MAX_CANDIDATES:
        raise ValueError(f"candidates: type 1 to {MAX_CANDIDATES}, one code on each line")
    for code in codes:
        if not CODE.fullmatch(code) or RANKED.search(code):
            raise ValueError("candidates: only a code on each line, such as AB-7. Ranks and scores are not"
                             " accepted")
    if len({c.casefold() for c in codes}) != len(codes):
        raise ValueError("candidates: each code only once")
    SHUFFLE.shuffle(codes)
    return {**_made(data, state, "who typed the list", "list"), **of, "candidates": codes,
            "source": plain(data["source"], "the source of the list", MAX_NAME),
            "held": plain(data["held"], "where the list is held", MAX_NAME)}


def _target(data, lab):
    found = next((t for t in targets(lab, data["questioned"]) if t.key == data["target"]), None)
    if found is None:
        raise ValueError("target: choose a reference or a candidate from the list")
    return found


def _shown(data, state, lab, _, __):
    _, of = _item(data, lab)
    target = _target(data, lab)
    if target.key in shown(lab, data["questioned"]):
        raise ValueError("target: this one was already shown")
    return {**_made(data, state, "who looked at it", "showing"), **of, "target": target.key,
            "entry": target.entry.sequence}


def _names(lab, first, place):
    """Everyone who described this item or worked in the other place, corrected entries included."""
    names = set()
    for e in lab.entries:
        if e.data and (e.kind == COMPARISON and e.data["questioned"] == first.sequence
                       and e.data["place"] != place
                       or place == SECOND and e.kind == QUESTIONED and lab.first(e) is first):
            names |= {e.data["by"], e.actor}
    return names


def _comparison(data, state, lab, old, actor):
    entry, of = _item(data, lab)
    target, place = _target(data, lab), data["place"]
    if place not in PLACES:
        raise ValueError("place: choose the examiner or the second examiner")
    if old and any(old.data[n] != v for n, v in (("questioned", of["questioned"]), ("place", place),
                                                 ("target", target.key))):
        raise ValueError("target: a correction stays with the same comparison and examiner")
    if target.key not in shown(lab, data["questioned"]):
        raise ValueError("target: it has to be shown first, and that is an entry of its own")
    if not old and place in outcomes(lab, data["questioned"], target.key):
        raise ValueError(f"place: an outcome of the {place} is already saved")
    if data["outcome"] not in DISCIPLINES[of["kind"]].outcomes:
        raise ValueError("outcome: choose one from the list")
    made = {**_made(data, state, "who compared them", "comparison"), **of, "target": target.key,
            "place": place, "outcome": data["outcome"],
            "reason": plain(data["reason"], "the reason", MAX_TEXT)
            if data["reason"].strip() or data["outcome"] == INCONCLUSIVE else ""}
    others = [name_now(n, state) for n in _names(lab, lab.first(entry), place)]
    if any(same_name(name_now(mine, state), n) for mine in (made["by"], actor) for n in others):
        raise ValueError("the examiner and the second examiner must have different names, and neither can"
                         " type the other's outcome")
    return made


def checked_covers(covers, exhibit, lab):
    """The entries that a result covers: outcomes on its exhibit that both examiners have saved."""
    covers = sorted(set(covers))
    allowed = {e.sequence for e in lab.current(COMPARISON)
               if e.data["exhibit"] == exhibit and is_open(lab, e)}
    if not set(covers) <= allowed:
        raise ValueError("covers: choose outcomes on this exhibit that both examiners have saved")
    return covers


CHECKED = {PERSON: _person, REFERENCE: _reference, QUESTIONED: _questioned, CANDIDATES: _candidates,
           SHOWN: _shown, COMPARISON: _comparison}
