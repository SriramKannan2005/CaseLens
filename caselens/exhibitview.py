"""How an exhibit is drawn on the screen: its card, its custody chain and its flags.

This only draws. Every gap, trip and flag comes from the custody checks, so the
drawing cannot say something else than they do. All typed text goes through esc()
before it is put in HTML, and nothing is loaded from anywhere.
"""

import html
from dataclasses import dataclass
from urllib.parse import quote

from caselens import custodychecks as checks
from caselens.exhibits import (COLLECTED, DISPOSED, HANDED_OVER, HELD, OPENED, RECEIVED, RESEALED,
                               RETURNED, SEAL_CHECKED, SEALED, same_name)
from caselens.localtime import local
from caselens.parse import safe

AMBER = ("#FFF1D6", "#B45F06", "#7A3E00")  # "needs explanation", and nothing else

# Our own drawings, in a 24 by 24 box. Streamlit takes SVG out of HTML, so the style draws them.
ICONS = {
    "phone": "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z"
             "M8 5v12h8V5zM11 19h2",
    "blood swab": "M4 20L14.5 9.5M14 7a3.5 3.5 0 1 1 3 3l-2 1-2-2zM4 5c0-1.500 2-3.500 2-3.500"
                  "S8 3.500 8 5a2 2 0 0 1-4 0z",
    "tool mark": "M3 21l7-7M9 12l3 3 2-2-3-3zM12.500 11.500L19 5l1-3-3 1-6.500 6.500M14 21h7M16 18h5",
    "drinking glass": "M6 3h12l-2 18H8zM7 10h10",
    "print lift": "M4 3h16v18H4zM8 17v-5a4 4 0 0 1 8 0v5M12 12v5",
    "reference sample": "M9 2h6M10 2v15a2 2 0 0 0 4 0V2M10 11h4M4 21h16",
    "tissue": "M5 8h14v13H5zM4 4h16v4H4zM9 14h6",
    "other": "M3 8l9-5 9 5v9l-9 5-9-5zM3 8l9 5 9-5M12 13v9",
}

WHY = {
    checks.HOLDER: "The record should say who had the exhibit at every moment. For this time it"
                   " does not.",
    checks.TRANSIT: "A trip counts as normal only if the named recipient gives the receipt, the seal"
                    " matches and it is within the limit you set.",
    checks.SEAL: "The seal number is how a reader can tell that this is the same closed package."
                 " Without a match, the record cannot show that.",
    checks.RECEIPT: "A handover is complete on record only when both sides say the same thing.",
    checks.ORDER: "These entries cannot all be right as they stand, so the order of events is not"
                  " certain.",
    checks.LATE: "You set this limit for the exhibit, and the record shows a longer time.",
    checks.DNA_LATE: "Direction 2 in paragraph 44 of 2025 INSC 845 gives 48 hours from collection to"
                     " the FSL, and says that the reason for a longer time is recorded in the case"
                     " diary. This is not a check of legal compliance.",
    checks.HELD_OPEN: "Direction 3 in paragraph 44 of 2025 INSC 845 says that no package is opened or"
                      " resealed in this time without the Trial Court's authorisation. This is not"
                      " a check of legal compliance.",
    checks.UNTIMED: "Without a time, gaps and order around this entry cannot be fully checked.",
}
TO_DO = {
    checks.HOLDER: "Look for a note, log or message about this time. If an event was left out,"
                   " record it. If an entry is wrong, correct it.",
    checks.TRANSIT: "Compare the handover, the receipt and the seal label. Correct an entry that is"
                    " wrong, or record what is known about the trip.",
    checks.SEAL: "Look at the label or a photo of it. Correct a misread number, or record the event"
                 " in which the seal was changed.",
    checks.RECEIPT: "Look for the missing form. Record the handover or receipt that was left out, or"
                    " correct a wrong name.",
    checks.ORDER: "Compare the times with the paper record. Correct the one that is wrong, or record"
                  " the event that is missing between them.",
    checks.LATE: "Check both times. If they are right, record why it took longer and how the exhibit"
                 " was stored.",
    checks.DNA_LATE: "Check both times. If they are right, find the reason in the case diary and"
                     " record its reference with the explanation.",
    checks.HELD_OPEN: "Look for the court's order. If there is one, correct this entry and give its"
                      " reference. If the time of an entry is wrong, correct that.",
    checks.UNTIMED: "Look for another record of the time. If there is one, correct the entry.",
}

# How a refusal starts, and the field it is about. The longer ones come first.
MESSAGES = (
    ("the name of the print", "item"), ("the case code", "code"), ("role:", "role"),
    ("person:", "person"), ("kind:", "kind"), ("the authority", "authority"), ("questioned:", "questioned"),
    ("candidates:", "candidates"), ("the source of the list", "source"), ("where the list", "held"),
    ("target:", "target"), ("place:", "place"), ("outcome:", "outcome"), ("the examiner and", "decider"),
    ("who typed the list", "decider"), ("who looked at it", "decider"), ("who compared", "decider"),
    ("exhibit number", "number"), ("the exhibit number", "number"),
    ("choose an exhibit type", "type"), ("taken from:", "taken_from"), ("the description", "description"),
    ("where it was collected", "place"), ("time collected", "at"), ("time of the event", "at"),
    ("who collected it", "collected_by"), ("the packaging", "packaging"),
    ("the seal number", "seal"), ("from (who had it)", "giver"), ("to (who took it)", "receiver"),
    ("who confirmed it", "by_receiver"), ("time of the confirmation", "at"),
    ("the carrier", "carrier"), ("the reason", "reason"), ("why it is taken", "why"), ("the case diary", "diary"),
    ("the court permission", "permission"),
    ("why it is marked", "mark"), ("why the mark", "mark"), ("why this", "why"),
    ("the limit must", "hours"), ("the explanation", "text"), ("the new name", "replacement"),
    ("the name to retire", "old"), ("the name", "name"), ("your name", "by"),
    ("form:", "form"), ("flag:", "flag"), ("who explained it", "decider"),
    ("the question", "question"), ("exhibits:", "exhibits"), ("exhibit:", "exhibit"),
    ("time of the submission", "at"), ("time of the decision", "at"),
    ("choose whether to accept", "choice"), ("who decided", "decider"),
    ("who is assigned", "decider"), ("who examined it", "decider"), ("who reviewed it", "decider"),
    ("who released it", "decider"), ("who withdrew it", "decider"), ("the note", "text"), ("the result", "text"),
    ("result:", "result"), ("choose whether to approve", "choice"),
    ("time of the", "at"),
    ("the narrative", "text"), ("text:", "text"), ("draft:", "draft"), ("approve:", "approve"),
    ("who approved it", "decider"),
    ("choose a person or a place", "kind"), ("confirm that", "simulated"))

STYLE = """
.cl-card, .cl-chain, .cl-flag, .cl-facts { color: #16252C; line-height: 1.45; }
.cl-card { display: grid; grid-template-columns: 2.75rem 1fr; gap: .1rem .75rem; min-height: 9.5rem;
  align-content: start; }
.cl-icon { width: 2.75rem; height: 2.75rem; grid-row: 1 / span 2; background: #0F766E; }
.cl-number { font-family: Bahnschrift, 'DIN Alternate', 'Segoe UI', sans-serif; font-size: 1.35rem;
  font-weight: 600; line-height: 1.2; overflow-wrap: anywhere; }
.cl-soft { color: #44575F; font-size: .9rem; overflow-wrap: anywhere; }
.cl-wide { grid-column: 1 / -1; margin-top: .45rem; overflow-wrap: anywhere; }
.cl-mark { display: inline-block; padding: .1rem .5rem; border: 1px solid #8FA3AB;
  border-radius: 3px; font-size: .9rem; }
.cl-mark.cl-open { background: #FFF1D6; border-color: #B45F06; color: #7A3E00; font-weight: 600; }
/* Streamlit indents lists of its own accord. */
.cl-chain, .cl-flag dl, .cl-flag dd, .cl-facts dl, .cl-facts dd { margin: 0 !important;
  padding: 0 !important; }
.cl-chain { list-style: none; }
.cl-chain li { position: relative; margin: 0; padding: 0 0 .9rem 2.5rem; overflow-wrap: anywhere; }
.cl-chain li::before { content: ""; position: absolute; left: .8rem; top: 0; bottom: 0;
  border-left: 4px solid #0F766E; }
.cl-chain li::after { content: ""; position: absolute; left: .45rem; top: .45rem; width: 1rem;
  height: 4px; background: #0F766E; }
.cl-chain .cl-holder { padding-top: .1rem; padding-bottom: .55rem; }
.cl-chain .cl-holder::after { left: .2rem; top: .15rem; width: 1.45rem; height: 1.45rem;
  border-radius: 50%; box-sizing: border-box; border: 4px solid #0F766E; background: #FFFFFF; }
.cl-chain .cl-holder:first-child::before { top: .5rem; }
.cl-chain .cl-carry::before { border-left: 8px double #0F766E; left: .67rem; }
.cl-chain .cl-carry::after { display: none; }
.cl-chain .cl-now { padding-bottom: 0; }
.cl-chain .cl-now::before { bottom: auto; height: .6rem; }
.cl-chain .cl-now::after { left: .2rem; top: .2rem; width: 1.45rem; height: 1.45rem;
  background: #0F766E; border-radius: 50%; }
.cl-chain .cl-break { padding-top: .35rem; padding-bottom: 1.25rem; }
.cl-chain .cl-break::before, .cl-chain .cl-loose::before { border-left: 4px dotted #8FA3AB; }
.cl-chain .cl-break::after, .cl-chain .cl-loose::after { display: none; }
.cl-box { display: block; border: 2px dashed #8FA3AB; padding: .5rem .75rem; }
.cl-box.cl-open { border-color: #B45F06; background: #FFF1D6; color: #7A3E00; }
.cl-box strong { font-size: 1.1rem; }
.cl-seal { display: inline-block; border: 1px solid #0F766E; border-radius: 3px 10px 10px 3px;
  padding: 0 .65rem 0 .45rem; font-size: .9rem; margin-left: .35rem; }
.cl-none { border-style: dashed; border-color: #8FA3AB; }
.cl-flag { border-left: 6px solid #8FA3AB; padding: .1rem 0 .1rem .9rem; }
.cl-flag.cl-open { border-left-color: #B45F06; }
.cl-flag h4 { margin: .35rem 0 .2rem; padding: 0; font-size: 1.1rem; }
.cl-flag dt { font-weight: 600; margin-top: .45rem; }
.cl-flag dd { overflow-wrap: anywhere; }
.cl-facts dl { display: grid; grid-template-columns: max-content 1fr; gap: .1rem 1rem; }
.cl-facts dt { color: #44575F; } .cl-facts dd { overflow-wrap: anywhere; }
.cl-error { color: #9B1C1C; margin: -.6rem 0 .4rem; font-size: .9rem; overflow-wrap: anywhere; }
"""


def _icon_class(kind):
    return "cl-icon-" + kind.replace(" ", "-")


def icon_rule(kind, path):
    drawing = quote(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none"'
                    f' stroke="black" stroke-width="1.5" stroke-linejoin="round"'
                    f' stroke-linecap="round"><path d="{path}"/></svg>')
    return (f'.{_icon_class(kind)} {{ mask: url("data:image/svg+xml,{drawing}") center / contain'
            " no-repeat; }\n")


STYLE += "".join(icon_rule(kind, path) for kind, path in ICONS.items())


def esc(value):
    """Typed text as plain characters inside HTML, with hidden characters made visible."""
    return html.escape(safe(value), quote=True)


@dataclass(frozen=True)
class Row:
    kind: str  # holder, event, break, carry, loose (no receipt) or now
    text: str
    event: object = None
    flag: object = None
    detail: str = ""


def _apart(a, b):
    if not (a.at and b.at):
        return "length not known"
    return checks.length(b.at - a.at) if b.at > a.at else "no time between the two entries"


def _event_text(e):
    return {COLLECTED: "Collected", SEALED: "Sealed", HANDED_OVER: f"Handed over to {e.receiver}",
            RECEIVED: f"Received from {e.giver}" + (" at the FSL" if e.at_lab else ""),
            SEAL_CHECKED: "Seal checked", OPENED: "Opened", RESEALED: "Resealed",
            RETURNED: f"Returned to {e.receiver}", DISPOSED: "Disposed of",
            HELD: "Held pending trial or appeal, from here on"}[e.kind]


def rows(exhibit):
    """The chain from top to bottom, going by the entries that count."""
    events = checks.in_order(exhibit.current())
    place = {e.sequence: i for i, e in enumerate(events)}
    receipt = checks._Checker(exhibit).pairs  # the same pairs as the checks use
    handover = {r.sequence: e for e in events if (r := receipt.get(e.sequence))}
    trips = _trips(exhibit)
    gaps = {}  # the later entry of each gap: the flags about it
    for flag in checks.check(exhibit):
        if flag.kind == checks.HOLDER:
            first, last = sorted(flag.events, key=place.get)
            gaps.setdefault(last, []).append((events[place[first]], flag))
    made, holder, shown = [], None, set()

    def have(name):
        nonlocal holder
        if holder is None or not same_name(holder, name):
            made.append(Row("holder", name))
        holder = name

    def show(e):
        shown.add(e.sequence)
        made.append(Row("event", _event_text(e), e))

    def breaks(e):
        nonlocal holder
        for first, flag in gaps.get(e.sequence, ()):
            made.append(Row("break", f"Break in the record: {_apart(first, e)}", e, flag))
            holder = None

    for e in events:
        if e.sequence in shown:
            continue
        breaks(e)
        if e.kind == RECEIVED:
            sent = handover.get(e.sequence)
            if sent and sent.sequence not in shown:  # entered with a later time than its receipt
                breaks(sent)
                have(sent.giver)
                show(sent)
            holder = None  # a receipt always starts a new part of the chain
            have(e.receiver)
            show(e)
            continue
        have(e.giver)
        show(e)
        if e.kind == HANDED_OVER:
            if e.carrier:
                made.append(Row("carry", f"Carried by {e.carrier}", e, detail=trips[e.sequence]))
            elif e.sequence not in receipt:
                made.append(Row("loose", "No receipt recorded", e))
            holder = None
        elif e.kind == RETURNED:
            holder = None
            have(e.receiver)
    made.append(Row("now", checks.holder_now(exhibit)))
    return made


def _trips(exhibit):
    """What the checks say about each trip with a named carrier, by handover entry."""
    found = {}
    for (h, _), note in zip(checks._Checker(exhibit).trips(), checks.transit_notes(exhibit)):
        start = f"{h.carrier} named as carrier from {h.giver} to {h.receiver}. "
        found[h.sequence] = note.split(start, 1)[-1]
    return found


def _numbered(exhibit):
    return {f: n for n, f in enumerate(checks.check(exhibit), start=1)}


def _mark(is_open, text):
    """Shape and words carry the meaning. The colour only repeats it."""
    return (f'<span class="cl-mark{" cl-open" if is_open else ""}">'
            f'{"&#9650;" if is_open else "&#9651;"} {esc(text)}</span>')


def _seal(e):
    return (f'<span class="cl-seal">Seal {esc(e.seal)}</span>' if e.seal
            else '<span class="cl-seal cl-none">No seal number</span>')


def chain_html(exhibit):
    numbers, parts = _numbered(exhibit), []

    def about(row):
        """The other flags that name this entry."""
        return " ".join(_mark(not exhibit.explained(f), f"Flag {n}") for f, n in numbers.items()
                        if row.event.sequence in f.events and f.kind != checks.HOLDER)

    for row in rows(exhibit):
        if row.kind == "holder":
            parts.append(f'<li class="cl-holder"><strong>{esc(row.text)}</strong></li>')
        elif row.kind == "now":
            parts.append('<li class="cl-now"><span class="cl-soft">Has it now, going by the record:'
                         f'</span> <strong>{esc(row.text)}</strong></li>')
        elif row.kind == "break":
            is_open = not exhibit.explained(row.flag)
            parts.append(f'<li class="cl-break"><span class="cl-box{" cl-open" if is_open else ""}">'
                         f'<strong>{esc(row.text)}</strong> '
                         f'{_mark(is_open, f"Flag {numbers[row.flag]}")}</span></li>')
        elif row.kind == "loose":
            parts.append(f'<li class="cl-loose">{esc(row.text)}</li>')
        elif row.kind == "carry":
            parts.append(f'<li class="cl-carry">{esc(row.text)}'
                         f'<div class="cl-soft">{esc(row.detail)}</div></li>')
        else:
            e = row.event
            when = (local(e.at, exhibit.zone).removesuffix(":00") if e.at else "Time not known")
            reason = f'<div class="cl-soft">{esc(e.reason)}</div>' if e.reason else ""
            if e.permission:
                reason += ('<div class="cl-soft">Court permission reference:'
                           f' {esc(e.permission)}</div>')
            if e.kind == HANDED_OVER:
                reason += f'<div class="cl-soft">{esc(checks.confirmed(exhibit, e))}</div>'
            parts.append(f'<li>{esc(row.text)} {_seal(e)} {about(row)}<div class="cl-soft">'
                         f'{esc(when)}, entry {e.sequence}</div>{reason}</li>')
    return f'<ol class="cl-chain">{"".join(parts)}</ol>'


def flag_count(exhibit):
    """(all flags, those without an explanation)"""
    flags = checks.check(exhibit)
    return len(flags), sum(not exhibit.explained(f) for f in flags)


def _icon(kind):
    return f'<div class="cl-icon {_icon_class(kind)}"></div>'


def card_html(exhibit):
    total, is_open = flag_count(exhibit)
    count = f"{total} flag{'' if total == 1 else 's'}"
    if is_open:
        state = _mark(True, f"{count}. Needs explanation" + (
            f": {is_open} of {total}" if is_open < total else ""))
    elif total:
        state = _mark(False, f"{count}. Explanation recorded")
    else:
        state = '<span class="cl-mark">No flags</span>'
    return (f'<div class="cl-card">{_icon(exhibit.type)}'
            f'<div class="cl-number">{esc(exhibit.number)}</div>'
            f'<div class="cl-soft">{esc(exhibit.type)}: {esc(exhibit.description)}</div>'
            + (f'<div class="cl-soft">Taken from {esc(exhibit.taken_from)}</div>'
               if exhibit.taken_from else "")
            + f'<div class="cl-wide"><span class="cl-soft">Has it now:</span>'
            f' <strong>{esc(checks.holder_now(exhibit))}</strong></div>'
            f'<div class="cl-wide">{state}</div></div>')


def facts_html(exhibit):
    facts = (("Type", exhibit.type), ("Description", exhibit.description),
             ("Taken from", exhibit.taken_from or "no exhibit recorded"),
             ("Collected at", exhibit.place), ("Packaging", exhibit.packaging),
             ("Times are in", exhibit.zone))
    return ('<div class="cl-facts"><dl>' + "".join(
        f"<dt>{name}</dt><dd>{esc(value)}</dd>" for name, value in facts) + "</dl></div>")


def notes_html(notes):
    return "".join(f'<p class="cl-soft">{esc(note)}</p>' for note in notes)


def flag_html(exhibit, flag, number):
    given = exhibit.explained(flag)
    entries = ("entry " if len(flag.events) == 1 else "entries ") + ", ".join(map(str, flag.events))
    said = "".join(
        f"<dt>Explanation by {esc(e.actor)}, {local(e.entered)} UTC (entry {e.sequence})</dt>"
        f"<dd>{esc(e.text)}</dd>" for e in given)
    if given:
        said += ('<dd class="cl-soft">In that person\'s own words, not checked. The flag stays.</dd>')
    diary = checks.diary(exhibit, flag)
    if diary is not None:
        said += (f"<dt>Case diary reference</dt><dd>{esc(diary)}</dd>"
                 f'<dd class="cl-soft">{checks.NOT_THE_DIARY}</dd>')
    return (f'<div class="cl-flag{"" if given else " cl-open"}">'
            f'<h4>Flag {number}: {esc(flag.kind)}</h4>'
            f'{_mark(not given, "Explanation recorded" if given else "Needs explanation")}'
            f"<dl><dt>What is missing or does not agree</dt><dd>{esc(flag.text)}</dd>"
            f"<dt>Why it matters</dt><dd>{WHY[flag.kind]}</dd>"
            f"<dt>What to do</dt><dd>{TO_DO[flag.kind]} {esc(flag.ask)}</dd>{said}</dl>"
            f'<p class="cl-soft">From custody log {entries}.</p></div>')


def field_of(message):
    """The field a refusal is about, or None."""
    return next((field for start, field in MESSAGES if str(message).startswith(start)), None)


def error_html(message):
    return f'<p class="cl-error">Error: {esc(message)}</p>'
