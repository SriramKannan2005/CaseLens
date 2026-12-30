"""How the home screen is drawn: header, demo panel, cards, steps and recent cases.

A card's status comes from the same checks as the case page, run when the card is
drawn. All typed text goes through esc(), and nothing is loaded from anywhere.
"""

import re
from dataclasses import dataclass

import mysql.connector

from caselens import cases, importer
from caselens.custody import CustodyLog, ImportInProgress
from caselens.evidence import INGEST
from caselens.exhibitview import AMBER, esc, icon_rule
from caselens.review import NOT_VERIFIED, load_review

RECENT = 3  # cards on the home screen; the rest are under "See all cases"
LISTED = 30  # rows in the full list; typing part of a name finds the others

# (strong, pale). Each colour has one meaning on every screen. Amber is exhibitview.AMBER.
BLUE = ("#1D4ED8", "#E6EDFF")  # cases
TEAL = ("#0F766E", "#DDF5F1")  # exhibits
VIOLET = ("#6D28D9", "#F0E9FF")  # scenes
GREEN = ("#166534", "#DFF6E6")  # done
INK, SOFT = "#16252C", "#44575F"

# Our own drawings, in a 24 by 24 box.
ICONS = {
    "lens": "M10 3a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM15 15l6 6M7 10l2.200 2.200L13 8",
    "play": "M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20zM10 8l6 4-6 4z",
    "case": "M3 6h6l2 2h10v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM3 11h18",
    "scene": "M4 8h3l2-3h6l2 3h3v11H4zM12 10a3.500 3.500 0 1 1 0 7 3.500 3.500 0 0 1 0-7z",
    "exhibits": "M6 8h12l1 13H5zM9 8V6a3 3 0 0 1 6 0v2M9 14h6",
    "custody": "M10 14a4 4 0 0 1 0-5.600l2.500-2.500a4 4 0 0 1 5.600 5.600L17 12.600"
               "M14 10a4 4 0 0 1 0 5.600l-2.500 2.500a4 4 0 0 1-5.600-5.600L7 11.400",
    "report": "M6 2h9l4 4v16H6zM14 2v5h5M9 12h7M9 16h7",
    "passed": "M4 12.500l5 5L20 6.500",
    "explain": "M12 3l10 18H2zM12 10v5M12 17.500v1",
    "failed": "M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20zM12 7v6M12 16v1",
    "later": "M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20zM12 6v6l4 2",
}
STATES = ("passed", "explain", "failed", "later")  # each is always shown with its words


def _tint(name, colour):
    strong, pale = colour
    return (f".cl-t-{name} {{ --strong: {strong}; --pale: {pale}; }}\n"
            f".st-key-home_{name} {{ background: {pale}; border-top: 5px solid {strong};"
            " border-radius: 6px; padding: .8rem 1rem .9rem; height: 100%; }\n"
            f".st-key-home_{name} .stButton button {{ background: {strong}; border-color: {strong};"
            " color: #FFFFFF; font-weight: 600; }\n"
            f".st-key-home_{name} .stButton button:hover, .st-key-home_{name} .stButton button:focus {{"
            f" background: {INK}; border-color: {INK}; color: #FFFFFF; }}\n")


STYLE = f"""
.stMainBlockContainer:has(.st-key-home) {{ padding: 1rem 2rem 2rem; max-width: 84rem; }}
/* Streamlit's own bar would cover the header; only its menu is kept. */
.stApp:has(.st-key-home) [data-testid="stHeader"] {{ background: transparent; pointer-events: none; }}
.stApp:has(.st-key-home) [data-testid="stHeader"] button {{ pointer-events: auto; }}
.stApp:has(.st-key-home) [data-testid="stMainMenu"] button {{ background: #FFFFFF; }}
.stApp:has(.st-key-home) div:has(> .st-key-data_label), .stApp:has(.st-key-home) .st-key-data_label {{
  top: 0; }}
.st-key-home_scene [data-baseweb="input"], .st-key-home_scene [data-baseweb="base-input"],
.st-key-home_scene input {{ background: #FFFFFF; }}
.stMainBlockContainer:has(.st-key-home) > [data-testid="stVerticalBlock"] {{ gap: .6rem; }}
.st-key-home, .st-key-home [data-testid="stVerticalBlock"] {{ gap: .6rem; }}
.stMainBlockContainer:has(.st-key-home) .st-key-data_label [data-testid="stAlertContainer"] {{
  padding-top: .4rem; padding-bottom: .4rem; }}
.cl-top {{ background: linear-gradient(100deg, {BLUE[0]} 0 58%, {VIOLET[0]} 100%); color: #FFFFFF;
  border-radius: 6px; display: flex; align-items: center; gap: 1rem; padding: .7rem 3.5rem .7rem 1.2rem; }}
.cl-top h1 {{ color: #FFFFFF; margin: 0; padding: 0; font-size: 1.9rem; line-height: 1.1; }}
.cl-top p {{ margin: 0; font-size: 1.05rem; }}
.cl-top .cl-pic {{ background: #FFFFFF; width: 2.6rem; height: 2.6rem; }}
.cl-pic {{ display: block; flex: none; width: 1.5rem; height: 1.5rem; background: var(--strong); }}
.cl-tile {{ display: grid; place-items: center; flex: none; width: 2.5rem; height: 2.5rem;
  border-radius: 6px; background: var(--strong); }}
.cl-tile .cl-pic {{ background: #FFFFFF; }}
.cl-panel, .cl-row, .cl-steps, .cl-recent {{ color: {INK}; line-height: 1.4; }}
.cl-panel h2, .cl-recent h2 {{ margin: 0; padding: 0; font-size: 1.3rem; line-height: 1.2;
  color: var(--strong, {INK}); }}
.cl-panel header {{ display: flex; align-items: center; gap: .75rem; margin-bottom: .45rem; }}
.cl-panel p {{ margin: 0 0 .15rem; }}
.st-key-home_demo {{ background: {BLUE[1]}; border-left: 8px solid {BLUE[0]}; border-radius: 6px;
  padding: .8rem 1.2rem .9rem; }}
.st-key-home_demo button {{ background: {BLUE[0]}; border-color: {BLUE[0]}; color: #FFFFFF;
  min-height: 3.1rem; padding: 0 2.4rem; }}
.st-key-home_demo button p {{ font-size: 1.25rem; font-weight: 600; }}
.st-key-home_demo button:hover, .st-key-home_demo button:focus {{ background: {INK};
  border-color: {INK}; }}
{_tint("open", BLUE)}{_tint("scene", VIOLET)}{_tint("exhibits", TEAL)}{_tint("done", GREEN)}
.cl-steps {{ display: grid; grid-template-columns: max-content repeat(3, 1fr); gap: .5rem 1.2rem;
  align-items: center; border-top: 1px solid #C3D0D5; padding-top: .6rem; }}
.cl-steps h2 {{ margin: 0; padding: 0; font-size: 1.1rem; }}
.cl-steps ol {{ display: contents; list-style: none; }}
.cl-steps li {{ display: flex; gap: .7rem; align-items: center; margin: 0; padding: 0; }}
.cl-steps strong {{ color: var(--strong); display: block; }}
.cl-steps span {{ font-size: .9rem; }}
[class*="st-key-case_card_"] {{ border: 1px solid #C3D0D5; border-radius: 6px; padding: .5rem .7rem; }}
/* The button says "Open" and the case name. The name is beside it already, so it is only for
   screen readers and the tooltip. */
[class*="st-key-recent_"] button p span {{ position: absolute; width: 1px; height: 1px;
  overflow: hidden; clip-path: inset(50%); }}
.cl-row {{ display: flex; gap: .7rem; align-items: flex-start; }}
.cl-row > div:last-child {{ min-width: 0; }}
.cl-row strong, .cl-row span {{ overflow-wrap: anywhere; }}
.cl-row .cl-small {{ display: block; color: {SOFT}; font-size: .85rem; }}
.cl-state {{ display: inline-flex; align-items: center; gap: .35rem; border-radius: 3px; margin-top: .2rem;
  padding: .05rem .5rem; font-size: .9rem; font-weight: 600; border: 1px solid; }}
.cl-state .cl-pic {{ width: 1rem; height: 1rem; background: currentColor; }}
.cl-s-passed {{ background: {GREEN[1]}; color: {GREEN[0]}; }}
.cl-s-explain {{ background: {AMBER[0]}; color: {AMBER[2]}; border-color: {AMBER[1]}; }}
.cl-s-failed {{ background: {INK}; color: #FFFFFF; }}
.cl-s-later {{ background: #FFFFFF; color: {SOFT}; }}
@media (max-width: 700px) {{ .cl-steps {{ grid-template-columns: 1fr; }}
  .cl-top {{ align-items: flex-start; }} }}
""" + "".join(icon_rule(f"home-{name}", path) for name, path in ICONS.items())


def pic(name):
    return f'<span class="cl-pic cl-icon-home-{name}"></span>'


def header_html():
    return (f'<div class="cl-top">{pic("lens")}<div><h1>CaseLens</h1><p>Keeps track of evidence and'
            " who had it, and shows where the records do not fit together.</p></div></div>")


def panel_html(tint, icon, heading, text, following):
    """Fixed words only."""
    return (f'<div class="cl-panel cl-t-{tint}"><header><span class="cl-tile">{pic(icon)}</span>'
            f"<h2>{heading}</h2></header><p>{text}</p>"
            f"<p><strong>What happens next:</strong> {following}</p></div>")


def steps_html():
    steps = (("scene", "scene", "1. Collect", "Record the scene and each exhibit."),
             ("exhibits", "custody", "2. Check custody", "See who had it, and what is missing."),
             ("open", "report", "3. Report", "Read it on screen, then save a PDF."))
    return ('<div class="cl-steps"><h2>How it works</h2><ol>' + "".join(
        f'<li class="cl-t-{tint}"><span class="cl-tile">{pic(icon)}</span><div><strong>{name}</strong>'
        f"<span>{text}</span></div></li>" for tint, icon, name, text in steps) + "</ol></div>")


def recent_html(heading, text=""):
    return f'<div class="cl-recent"><h2>{heading}</h2>' + (f"<span>{text}</span>" if text else "") + "</div>"


@dataclass(frozen=True)
class CaseCard:
    name: str
    kind: str  # case, scene or exhibits: its icon and colour
    detail: str
    state: str  # one of STATES
    words: str


def title(case_id):
    """The case id, but a short name for a demo case, whose id is mostly its date."""
    made = re.fullmatch(r"(demo|exhibits)-\d{8}-\d{6}-([0-9a-f]{4})", case_id)
    if not made:
        return case_id
    return f"{'Demo' if made[1] == 'demo' else 'Exhibits demo'} {made[2]}"


def needs_folder(entries, case_id):
    """Evidence was imported, but nobody has said where its files are."""
    return any(e.action == INGEST for e in entries) and not cases.usual_folder(case_id)


def look(conn, log_conn, case_id):
    """(card, whether its folder has to be asked for), from checks run now."""
    name = title(case_id)
    log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
    try:
        entries, problems = log.inspect()
        ask = needs_folder(entries, case_id)
        if ask and not problems:
            return CaseCard(name, "case", "Its files are not in the usual place", "later",
                            "Checked when you open it"), True
        review = load_review(conn, log, cases.usual_folder(case_id))
    except ImportInProgress:
        return CaseCard(name, "case", "", "later", "Being saved now"), False
    except (ValueError, OSError, mysql.connector.Error):
        return CaseCard(name, "case", "", "later", "Could not be checked just now"), False
    label = "" if review.data_label == NOT_VERIFIED else review.data_label
    if review.empty and not problems:
        return CaseCard(name, "case", "Nothing entered yet", "later", "Not started"), False
    if review.problems:
        return CaseCard(name, "case", label, "failed", "Checks failed. Open it to see why"), False
    held = review.exhibits.exhibits if review.exhibits else []
    parts = [label] + [text for text in (
        f"{len(review.events)} events" if review.events else "",
        f"{len(held)} exhibit{'' if len(held) == 1 else 's'}" if held else "",
        "scene record" if review.scene else "", "lab record" if review.lab else "",
        f"{len(review.added.files)} added file{'' if len(review.added.files) == 1 else 's'}"
        if review.added else "") if text]
    kind = "case" if review.imported else "exhibits" if held else "scene" if review.scene else "case"
    waiting = cases.flags_waiting(review)
    if waiting or cases.diary_missing(review):
        return CaseCard(name, kind, ", ".join(parts), "explain" if waiting else "later",
                        f"{cases.PASSED}, {cases.open_flags(review)}"), False
    return CaseCard(name, kind, ", ".join(parts), "passed", cases.PASSED), False


def case_card_html(card, when=""):
    tint = {"scene": "scene", "exhibits": "exhibits"}.get(card.kind, "open")
    small = "".join(f'<span class="cl-small">{esc(t)}</span>' for t in (card.detail, when) if t)
    return (f'<div class="cl-row cl-t-{tint}"><span class="cl-tile">{pic(card.kind)}</span><div>'
            f"<strong>{esc(card.name)}</strong>{small}"
            f'<span class="cl-state cl-s-{card.state}">{pic(card.state)}{esc(card.words)}</span>'
            "</div></div>")
