"""How the lab workflow is drawn. This only draws. All typed text goes through esc()."""

from caselens import custodychecks, forms, lab
from caselens.caseview import esc_lines
from caselens.exhibits import SEAL_CHECKED
from caselens.exhibitview import _mark, esc
from caselens.homeview import INK, SOFT, TEAL
from caselens.labwords import flags_beside, numbers, statement, steps_of, when
from caselens.localtime import local

STYLE = f"""
.cl-lab {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(17rem, 1fr)); gap: .7rem; }}
.cl-lab > div {{ border: 1px solid #C3D0D5; border-top: 5px solid {TEAL[0]}; border-radius: 6px;
  padding: .6rem .8rem; color: {INK}; line-height: 1.4; overflow-wrap: anywhere; }}
.cl-lab h4 {{ margin: 0; padding: 0; font-size: 1.1rem; }}
.cl-lab dl, .cl-lab dd, .cl-lablist {{ margin: 0 !important; padding: 0 !important; }}
.cl-lab dt {{ color: {SOFT}; font-size: .85rem; margin-top: .35rem; }}
.cl-lablist {{ list-style: none; color: {INK}; display: grid; gap: .4rem; }}
.cl-lablist li {{ border-left: 4px solid {TEAL[0]}; margin: 0 !important; padding: .1rem 0 .1rem .7rem;
  overflow-wrap: anywhere; }}
.cl-typed {{ white-space: pre-wrap; background: #F4F7F8; border-radius: 6px; padding: .4rem .7rem;
  margin: .3rem 0; }}
.cl-form {{ display: grid; grid-template-columns: minmax(9rem, 15rem) 1fr; gap: .15rem .8rem;
  margin: .3rem 0 !important; padding: 0 !important; }}
.cl-form dt {{ color: {SOFT}; font-size: .9rem; }}
.cl-form dd {{ margin: 0 !important; padding: 0 !important; white-space: pre-wrap; overflow-wrap: anywhere; }}
.cl-lines {{ white-space: pre-wrap; }}
.cl-version {{ border-top: 1px solid #DCE5E9; padding-top: .35rem; margin-top: .35rem; }}
.cl-lab .cl-small, .cl-lablist .cl-small {{ color: {SOFT}; font-size: .85rem; display: block; }}
"""


def _held(review):
    return review.exhibits.exhibits if review.exhibits else []


def _card(exhibit, review):
    state, facts = review.lab or lab.State(), []
    asked = state.questions(exhibit.id)
    facts.append(("Questions", [f"{state.number(q)}. {q.data['text']}" for q in asked]
                  or [lab.NO_QUESTION]))
    facts.append(("Submission", [f"Number {state.number(s)}, {when(s)}"
                                 for s in state.submissions(exhibit.id)] or [lab.NOT_RECORDED]))
    events = custodychecks.in_order(exhibit.current())
    handed, checked = exhibit.handovers(), [e for e in events if e.kind == SEAL_CHECKED]
    handed = custodychecks.in_order(handed)
    facts.append(("Latest handover", [f"To {handed[-1].receiver}, entry {handed[-1].sequence}"
                                      if handed else lab.NOT_RECORDED]))
    facts.append(("Seal check", [f"Seal {checked[-1].seal or lab.NOT_RECORDED}, entry"
                                 f" {checked[-1].sequence}" if checked else lab.NOT_RECORDED]))
    made = state.decisions(exhibit.id)
    lines = [f"{d.data['choice'].capitalize()} by {lab.named(d.data['by'], review.exhibits)},"
             f" {when(d)}" + (f". Reason: {d.data['reason']}" if d.data["reason"] else "")
             for d in made]
    facts.append(("Decision of the desk", lines or [lab.NOT_RECORDED]))
    if made and made[-1].data["choice"] == lab.SENT_BACK:
        back = lab.trip_back(exhibit, made[-1])
        facts.append(("Trip back", [f"{back.kind.capitalize()} to {back.receiver}, entry"
                                    f" {back.sequence}" if back else lab.NOT_RECORDED]))
    if given := state.about(lab.ASSIGNMENT, exhibit.id):
        facts.append(("Assigned to", [f"{lab.named(a.data['by'], review.exhibits)}, {when(a)}"
                                      for a in given]))
    if results := state.about(lab.RESULT, exhibit.id):
        facts.append(("Results", [f"Result {state.number(r)}: {state.shown(r)[-1][1]}"
                                  for r in results]))
    return (f"<div><h4>{esc(exhibit.number)}</h4><span class=\"cl-small\">{esc(exhibit.type)}:"
            f" {esc(exhibit.description)}</span><dl>" + "".join(
                f"<dt>{name}</dt>" + "".join(f"<dd>{esc(line)}</dd>" for line in said)
                for name, said in facts) + "</dl></div>")


def board_html(review):
    """What is recorded for each exhibit at each step, and what is not."""
    return f'<div class="cl-lab">{"".join(_card(e, review) for e in _held(review))}</div>'


def questions_html(review):
    state, held = review.lab, _held(review)
    return '<ul class="cl-lablist">' + "".join(
        f"<li><strong>{state.number(q)}. {esc(q.data['text'])}</strong><span class=\"cl-small\">"
        f"About: {esc(numbers(q.data['exhibits'], held) or 'no exhibit chosen yet')}."
        f" Entry {q.sequence}</span></li>" for q in state.current(lab.QUESTION)) + "</ul>"


NOTES_WAIT = ("Not released, so it stays out of the report. The next release of a result on this"
              " exhibit includes it.")


def notes_html(review):
    state, held = review.lab, _held(review)
    out = [n for e in held for n, _, _ in state.released_notes(e.id)]
    return '<ul class="cl-lablist">' + "".join(
        f"<li><strong>Note {state.number(n)}, {esc(numbers([n.data['exhibit']], held))}</strong>"
        f"<div class=\"cl-typed\">{esc_lines(n.data['text'])}</div><span class=\"cl-small\">"
        f"{esc(lab.named(n.data['by'], review.exhibits))}, {esc(when(n))}. Entry {n.sequence}. "
        f"{'Released with a result.' if n in out else NOTES_WAIT}</span></li>"
        for n in state.current(lab.NOTE)) + "</ul>"


def _values(form):
    return '<dl class="cl-form">' + "".join(
        f"<dt>{esc(label)}</dt><dd>{esc_lines(value)}</dd>"
        for label, value, _ in forms.lines(form)) + "</dl>"


def _form(version, review):
    """The examination form of a result, and what on it needs an explanation."""
    form, state = version.data.get("form"), review.lab
    if not form:
        return ""
    parts = [f'<span class="cl-small">{esc(forms.title(form))}. The conclusion above is typed by'
             " the examiner.</span>", _values(form)]
    for name, text in lab.form_flags(version).items():
        said = state.explained(version, name)
        parts.append(f"<div>{_mark(not said, text + ('. Explanation recorded' if said else '. Needs explanation'))}"
                     "</div>")
        parts += [f'<span class="cl-small">Explanation by {esc(lab.named(e.data["by"], review.exhibits))},'
                  f' {esc(when(e))}: {esc(e.data["text"])}. Entry {e.sequence}. The flag stays.</span>'
                  for e in said]
    notes = [f"{n}." for n in forms.unchecked(form, lab.examined_on(version))]
    if left := forms.missing(form):
        notes.append(f"Needed fields that are not recorded: {len(left)}.")
    return "".join(parts) + "".join(f'<span class="cl-small">{esc(n)}</span>' for n in notes)


def _replaced(result, review):
    """Versions never released that had a control that failed or was not recorded, or a hash mismatch.
    A rerun does not hide them."""
    versions = review.lab.versions(result)
    shown = [v for v, _ in review.lab.shown(result)]
    return [f"Version {i} (entry {v.sequence}) was replaced and never released: "
            + "; ".join(failed) + ". It stays in the history." for i, v in enumerate(versions, 1)
            if v not in shown and (failed := forms.held_back(v.data.get("form")))]


def fields_html(form):
    """Every field of a form, and where it comes from."""
    return '<dl class="cl-form">' + "".join(
        f"<dt>{esc(f['label'])}{' *' if f['required'] else ''}</dt><dd>{esc(forms.source_of(form, f))}</dd>"
        for f in form["fields"]) + "</dl>"


def _version(version, label, review):
    state, versions = review.lab, review.lab.versions(version)
    lines = [f"By {lab.named(version.data['by'], review.exhibits)}, {when(version)}."
             f" Entry {version.sequence}. {lab.AS_TYPED}"]
    lines += filter(None, [statement(version, review)])
    if label != lab.UNRELEASED and not version.data.get("form"):
        lines.append(lab.NO_FORM_USED)
    lines += [step for _, step in steps_of(version, review)]
    if state.release_of(version) or version is not versions[-1]:
        pass
    elif missing := lab.blocked(state, review.exhibits, version):
        lines.append(f"Cannot be released yet: {'; '.join(missing)}.")
    else:
        lines.append("Ready to be released.")
    return (f'<div class="cl-version"><strong>Version {versions.index(version) + 1}: {esc(label)}'
            f"</strong><div class=\"cl-typed\">{esc_lines(version.data['text'])}</div>"
            + _form(version, review)
            + "".join(f'<span class="cl-small">{esc(line)}</span>' for line in lines) + "</div>")


def results_html(review):
    """Each result: every released version, then the latest one if it is not released."""
    state, parts = review.lab, []
    for result in state.current(lab.RESULT):
        exhibit = next(e for e in _held(review) if e.id == result.data["exhibit"])
        parts.append(f"<li><strong>Result {state.number(result)}, {esc(exhibit.number)}</strong>"
                     f'<span class="cl-small">{esc(flags_beside(exhibit))}. Custody flags do not block a'
                     " release.</span>" + "".join(
                             f'<span class="cl-small">{esc(line)}</span>'
                             for line in _replaced(result, review)) + "".join(
                         _version(v, label, review) for v, label in state.shown(result)) + "</li>")
    return f'<ul class="cl-lablist">{"".join(parts)}</ul>'


def _of_result(entry, review):
    """Which version of which result a review or a release is about."""
    state = review.lab
    version = next(e for e in state.entries if e.sequence == entry.data["result"])
    return (f"Result {state.number(version)}, version {state.versions(version).index(version) + 1}"
            f" (entry {version.sequence})")


def words(entry, review):
    """One entry in a line, for the lists and the history."""
    held, data = _held(review), entry.data
    if data is None:
        return "Entered by mistake"
    if entry.kind == lab.QUESTION:
        return f"{data['text']} (about: {numbers(data['exhibits'], held) or 'no exhibit'})"
    if entry.kind == lab.SUBMISSION:
        given = "; ".join(f"{label}: {data[name] or lab.NOT_RECORDED}"
                          for name, label in lab.LETTER_FIELDS.items())
        return (f"{numbers(data['exhibits'], held)}, {when(entry)}. {given}. Enclosures ticked: "
                + (", ".join(data["enclosures"]) or "none"))
    who = f"{lab.named(data['by'], review.exhibits)}, {when(entry)}"
    if entry.kind == lab.ASSIGNMENT:
        return f"{numbers([data['exhibit']], held)} to {who}"
    if entry.kind in (lab.NOTE, lab.RESULT):
        said = statement(entry, review)
        return f"{numbers([data['exhibit']], held)} by {who}: {data['text']}" + (f"\n{said}" if said else "")
    if entry.kind == lab.RELEASE:
        return f"{_of_result(entry, review)} released by {who}"
    if entry.kind == lab.WITHDRAWAL:
        return f"{_of_result(entry, review)} withdrawn by {who}. Reason: {data['reason']}"
    if entry.kind == lab.EXPLANATION:
        return f"{_of_result(entry, review)}, about its form, by {who}: {data['text']}"
    if entry.kind == lab.REVIEW:
        return (f"{_of_result(entry, review)} {data['choice']} by {who}"
                + (f". Reason: {data['reason']}" if data["reason"] else ""))
    return (f"{numbers([data['exhibit']], held)} {data['choice']} by"
            f" {lab.named(data['by'], review.exhibits)}, {when(entry)}"
            + (f". Reason: {data['reason']}" if data["reason"] else ""))


NAMES = {lab.QUESTION: "Question", lab.SUBMISSION: "Submission", lab.DECISION: "Decision",
         lab.ASSIGNMENT: "Assignment", lab.NOTE: "Note", lab.RESULT: "Result",
         lab.REVIEW: "Review", lab.RELEASE: "Release", lab.WITHDRAWAL: "Withdrawal",
         lab.EXPLANATION: "Explanation"}


def _first_capital(text):
    return text[:1].upper() + text[1:]


def history_html(review):
    """Every entry, corrected ones included."""
    state = review.lab
    return '<ul class="cl-lablist">' + "".join(
        f"<li><strong>Entry {e.sequence}: {NAMES[e.kind]} {state.number(e)}</strong>"
        f"<div class=\"cl-lines\">{esc_lines(words(e, review))}</div>"
        + (_values(e.data["form"]) if e.data and e.data.get("form") else "") + f"<span class=\"cl-small\">Entered by {esc(e.actor)},"
        f" {local(e.entered)} UTC. Role label: {lab.ROLES[e.kind]}. {esc(_first_capital(state.standing(e)))}</span></li>"
        for e in state.entries) + "</ul>"
