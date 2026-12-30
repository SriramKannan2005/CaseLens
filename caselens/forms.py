"""Examination forms. One engine: each discipline is a data file in formdata.

Every field names a published source, or its form cannot be loaded. The rules here belong to
types of field, not to a discipline. That a failed or missing control stops a release is this
project's own rule: the source leaves the handling of a failed control to each laboratory.

A form is kept inside its result, with the definition it was filled in with, so a later
change to a data file never changes an old result. Nothing here reads or scores a value.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from caselens.checklist import MAX_NAME, MAX_TEXT, plain
from caselens.parse import has_control_characters

FOLDER = Path(__file__).with_name("formdata")
DISCIPLINES = {"dna": "DNA", "fingerprint": "Fingerprint", "digital": "Digital",
               "post-mortem": "Post-mortem", "toxicology": "Toxicology",
               "ballistics": "Ballistics"}
NOT_SUPPORTED = "not yet supported"
TEXT, LINES, DATE, DUE, CONTROL, MATCH = "text", "lines", "date", "due", "control", "match"
TYPES = (TEXT, LINES, DATE, DUE, CONTROL, MATCH)
NOT_RECORDED = "not recorded"
PASSED, FAILED, NOT_APPLICABLE = "passed", "failed", "not applicable"
OUTCOMES = (NOT_RECORDED, PASSED, FAILED, NOT_APPLICABLE)
MATCHED, MISMATCH = "match", "mismatch"
MATCHES = (NOT_RECORDED, MATCHED, MISMATCH)
MAX_LINES = 4000
CONTROL_RULE = ("A control that failed or is not recorded stops the release of this result. That is"
                " a rule of this project, not a quote from the source.")
HASH_RULE = ("Hashes are typed by the examiner. CaseLens computes hashes only for files it is given, so it"
             " has not checked these. A mismatch needs an explanation and does not stop the release, but"
             " the reviewer must give a written reason to approve it. That is a rule of this project.")


def as_typed(text, name, limit=MAX_LINES):
    """Kept with its spaces and lines. Only hidden characters are refused."""
    text = text.replace("\r\n", "\n")
    if (not text.strip() or len(text) > limit
            or has_control_characters(text.replace("\n", "").replace("\t", ""))):
        raise ValueError(f"{name} must be 1 to {limit} ordinary characters")
    return text


def supported():
    return [i for i in DISCIPLINES if (FOLDER / f"{i}.json").is_file()]


@lru_cache
def _read(folder, discipline):
    own, common = (json.loads((folder / f"{n}.json").read_text("utf-8"))
                   for n in (discipline, "common"))
    form = {**own, "sources": {**common["sources"], **own["sources"]},
            "fields": common["fields"] + own["fields"]}
    names = [f["name"] for f in form["fields"]]
    if form["id"] != discipline or len(set(names)) != len(names):
        raise ValueError(f"form {discipline}: its id or a field name is wrong")
    for f in form["fields"]:
        source = form["sources"].get(f.get("source"), {})
        if not (source.get("title") and source.get("url") and f.get("where")):
            raise ValueError(f"form {discipline}: the field {f['name']} has no source")
        if f["type"] not in TYPES or not isinstance(f["required"], bool):
            raise ValueError(f"form {discipline}: the field {f['name']} has a wrong type")
        if f["type"] == MATCH and not (len(f["compares"]) == 2 and set(f["compares"]) <= set(names)):
            raise ValueError(f"form {discipline}: the field {f['name']} compares no two fields")
    return form


def definition(discipline):
    if discipline not in supported():
        raise ValueError(f"form: {DISCIPLINES.get(discipline, 'this form')} is {NOT_SUPPORTED}")
    return _read(FOLDER, discipline)


def source_of(form, f):
    return f"{form['sources'][f['source']]['title']}, {f['where']}"


def rules(form):
    """The project's own rules that hold for a form definition, in words."""
    types = {f["type"] for f in form["fields"]}
    return [rule for kind, rule in ((CONTROL, CONTROL_RULE), (MATCH, HASH_RULE)) if kind in types]


def _date(value, label):
    if not value:
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f"{label}: give a date") from None


def _value(f, value):
    label = f["label"]
    if f["type"] == CONTROL:
        outcome, reason = value["outcome"], value["reason"]
        if outcome not in OUTCOMES:
            raise ValueError(f"{label}: choose a result from the list")
        if outcome != NOT_APPLICABLE:
            if reason.strip():
                raise ValueError(f"{label}: a reason is only for {NOT_APPLICABLE}")
            return {"outcome": outcome, "reason": ""}
        return {"outcome": outcome,
                "reason": plain(reason, f"{label}: the reason why it is {NOT_APPLICABLE}", MAX_TEXT)}
    if f["type"] == MATCH:
        if value not in MATCHES:
            raise ValueError(f"{label}: choose a result from the list")
        return value
    if f["type"] in (DATE, DUE):
        return _date(value, label)
    if not value.strip():
        return ""
    return as_typed(value, label) if f["type"] == LINES else plain(value, label, MAX_NAME)


def empty(f):
    if f["type"] == CONTROL:
        return {"outcome": NOT_RECORDED, "reason": ""}
    return NOT_RECORDED if f["type"] == MATCH else ""


def filled(discipline, values):
    """A checked form, to be kept in a result. A field that is left out is not recorded."""
    form = definition(discipline)
    if unknown := set(values) - {f["name"] for f in form["fields"]}:
        raise ValueError(f"form: no such field: {', '.join(sorted(unknown))}")
    return {"definition": form, "values": {
        f["name"]: _value(f, values.get(f["name"], empty(f))) for f in form["fields"]}}


def title(form):
    d = form["definition"]
    return f"{d['title']} examination form, version {d['version']}"


def _said(f, value):
    if f["type"] != CONTROL:
        return value or NOT_RECORDED
    return value["outcome"] + (f". Reason: {value['reason']}" if value["reason"] else "")


def lines(form):
    """(label, what was recorded, source) for every field, in the order of the form."""
    d = form["definition"]
    return [(f["label"], _said(f, form["values"][f["name"]]), source_of(d, f))
            for f in d["fields"]]


def missing(form):
    """The labels of the needed fields that are not recorded."""
    return [f["label"] for f in form["definition"]["fields"]
            if f["required"] and form["values"][f["name"]] == empty(f)]


def _controls(form, *outcomes):
    return [(f, o) for f in form["definition"]["fields"] if f["type"] == CONTROL
            and (o := form["values"][f["name"]]["outcome"]) in outcomes]


def blocking(form):
    """Why the result with this form cannot be released: each control that stops it."""
    return [f"{f['label']}: {o}" for f, o in _controls(form, FAILED, NOT_RECORDED)]


def mismatches(form):
    """{field name: words} for hashes that do not match, as recorded or as typed.

    Only the typed text is compared, without spaces and capitals. No hash is computed.
    """
    found, values = {}, form["values"]
    for f in form["definition"]["fields"]:
        if f["type"] != MATCH:
            continue
        said = values[f["name"]]
        one, two = ("".join(values[n].split()).casefold() for n in f["compares"])
        if said == MISMATCH:
            found[f["name"]] = f"{f['label']}: {said}"
        elif one and two and one != two:
            found[f["name"]] = f"{f['label']}: {said}, but the two hashes typed are not the same"
    return found


def failed(form):
    """The failed controls and hash mismatches of a form, in words."""
    if not form:
        return []
    return [f"{f['label']}: {o}" for f, o in _controls(form, FAILED)] + [*mismatches(form).values()]


def flags(form, examined):
    """{field name: words} for what needs an explanation. examined: the date, or None."""
    found = {f["name"]: f"{f['label']}: {o}" for f, o in _controls(form, FAILED)} | mismatches(form)
    for f in form["definition"]["fields"]:
        due = form["values"][f["name"]]
        if f["type"] == DUE and due and examined and date.fromisoformat(due) < examined:
            found[f["name"]] = (f"{f['label']}: {due}, which is before the examination on"
                                f" {examined.isoformat()}")
    return found


def unchecked(form, examined):
    """Why a due date was not checked, in words."""
    return [f"{f['label']} was not checked: "
            + ("the time of the examination is not known" if form["values"][f["name"]]
               else "it is not recorded")
            for f in form["definition"]["fields"] if f["type"] == DUE
            and not (form["values"][f["name"]] and examined)]
