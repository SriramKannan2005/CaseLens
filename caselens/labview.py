"""How the lab workflow is drawn. This only draws. All typed text goes through esc()."""

from caselens import custodychecks, lab
from caselens.exhibits import SEAL_CHECKED
from caselens.exhibitview import esc
from caselens.homeview import INK, SOFT, TEAL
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
.cl-lab .cl-small, .cl-lablist .cl-small {{ color: {SOFT}; font-size: .85rem; display: block; }}
"""


def when(entry):
    if entry.at is None:
        return "time not known"
    return f"{local(entry.at, entry.data['zone']).removesuffix(':00')} {entry.data['zone']}"


def numbers(ids, held):
    """Exhibit numbers for ids, in words."""
    return ", ".join(e.number for i in ids for e in held if e.id == i)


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
    return (f"{numbers([data['exhibit']], held)} {data['choice']} by"
            f" {lab.named(data['by'], review.exhibits)}, {when(entry)}"
            + (f". Reason: {data['reason']}" if data["reason"] else ""))


NAMES = {lab.QUESTION: "Question", lab.SUBMISSION: "Submission", lab.DECISION: "Decision"}


def _first_capital(text):
    return text[:1].upper() + text[1:]


def history_html(review):
    """Every entry, corrected ones included."""
    state = review.lab
    return '<ul class="cl-lablist">' + "".join(
        f"<li><strong>Entry {e.sequence}: {NAMES[e.kind]} {state.number(e)}</strong>"
        f"<br>{esc(words(e, review))}<span class=\"cl-small\">Entered by {esc(e.actor)},"
        f" {local(e.entered)} UTC. Role label: {lab.ROLES[e.kind]}. {esc(_first_capital(state.standing(e)))}</span></li>"
        for e in state.entries) + "</ul>"
