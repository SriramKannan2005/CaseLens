"""How a case is drawn: its header, its steps and what each step shows.

This only draws. Every number and state comes from a review that was just checked, and
a failed check withholds all of them. All typed text goes through esc().
"""

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from caselens import answers, cases, lab
from caselens import contradictions as pairs
from caselens.contradictions import NONE
from caselens.exhibitview import AMBER, esc, icon_rule
from caselens.homeview import BLUE, GREEN, INK, SOFT, TEAL, VIOLET, pic, title
from caselens.homeview import ICONS as HOME_ICONS
from caselens.knowledge import CURRENT
from caselens.localtime import local, span
from caselens.parse import OWN_EXPERIMENT
from caselens.report import ACTION as REPORT_ACTION
from caselens.report import SPEED_ACTION
from caselens.scene import COLLECTED, NOT_MARKED
from caselens.suggest import HEADING

OVERVIEW, SCENE, EXHIBITS, EVIDENCE = "Overview", "Scene", "Exhibits", "Evidence"
LAB = "Lab"
ADDED = "File checks"
TIMELINE, CONFLICTS, SPEED = "Timeline", "Conflicts", "Speed check"
REPORT, CUSTODY = "Report", "Custody log"
STEPS = (SCENE, EXHIBITS, LAB, ADDED, EVIDENCE, TIMELINE, CONFLICTS, SPEED, REPORT, CUSTODY)

# A step's state. "explain" is the only amber one: a flag without an explanation.
DONE, ATTENTION, EXPLAIN, NOT_STARTED = "done", "attention", "explain", "not_started"
UNUSED, WAITING, WITHHELD = "unused", "waiting", "withheld"
OPEN = (ATTENTION, EXPLAIN, NOT_STARTED)  # where "Next step" can lead
MEANS = {DONE: "Done", ATTENTION: "Needs attention", EXPLAIN: "Needs explanation",
         NOT_STARTED: "Not started", UNUSED: "Not used in this case",
         WAITING: "Not started: another step comes first",
         WITHHELD: "Withheld until the checks pass"}

ICONS = {
    "noted": "M5 12h14",
    "timeline": "M3 6h9M7 12h10M12 18h9",
    "conflicts": "M4 4h7v7H4zM13 13h7v7h-7zM14 4l6 6M20 4l-6 6",
    "speed": "M4 18a9 9 0 1 1 16 0M12 16l4-6",
    "file": "M6 2h9l4 4v16H6zM14 2v5h5",
    "book": "M4 4h7a2 2 0 0 1 2 2v14a2 2 0 0 0-2-2H4zM20 4h-5a2 2 0 0 0-2 2v14a2 2 0 0 1 2-2h5z",
}


HELD = f".cl-t-held {{ --strong: {INK}; --pale: #EDF2F4; }}\n"


def _step_rules():
    looks = {DONE: ("passed", GREEN[0], GREEN[1], GREEN[0]), ATTENTION: ("failed", INK, "#FFFFFF", INK),
             EXPLAIN: ("explain", AMBER[2], AMBER[0], AMBER[1]),
             NOT_STARTED: ("later", SOFT, "#FFFFFF", "#8FA3AB"),
             UNUSED: ("later", SOFT, "#F4F7F8", "#D5DEE2"), WAITING: ("later", SOFT, "#F4F7F8", "#8FA3AB"), WITHHELD: ("failed", INK, "#EDF2F4", INK)}
    rules = []
    for state, (icon, colour, back, line) in looks.items():
        mask = icon_rule(icon, HOME_ICONS[icon]).split("{", 1)[1]
        rules.append(f'[class*="st-key-step_{state}_"] button::before {{ content: ""; position: absolute;'
                     f" right: .15rem; top: .15rem; width: .8rem; height: .8rem; background: {colour};"
                     f"{mask}"
                     f'[class*="st-key-step_{state}_"] button {{ background: {back}; color: {colour};'
                     f" border: 1px solid {line}; border-top: 5px solid {line}; }}\n"
                     f'[class*="st-key-step_{state}_"] button p {{ color: {colour}; }}\n')
    return "".join(rules)


STYLE = f"""
.stMainBlockContainer {{ padding: 1rem 2rem 2rem; max-width: 84rem; }}
.stApp [data-testid="stHeader"] {{ background: transparent; pointer-events: none; }}
.stApp [data-testid="stToolbar"] {{ pointer-events: none; }}
.stApp [data-testid="stHeader"] button {{ pointer-events: auto; }}
.stApp [data-testid="stMainMenu"] button {{ background: #FFFFFF; }}
/* Name, status, way back and data label stay in view. */
div:has(> .st-key-case_top), .st-key-case_top {{ position: sticky; top: 0; z-index: 95; }}
.st-key-case_top {{ background: #FFFFFF; gap: .4rem; padding-top: .3rem; padding-bottom: .3rem; }}
.st-key-case_top .st-key-data_label, .st-key-case_top div:has(> .st-key-data_label) {{ position: static; }}
.st-key-data_label [data-testid="stAlertContainer"] {{ padding-top: .4rem; padding-bottom: .4rem; }}
.st-key-casebar, .st-key-librarybar {{ border-radius: 6px; padding: .55rem 3.2rem .55rem 1rem;
  background: linear-gradient(100deg, {BLUE[0]} 0 58%, {VIOLET[0]} 100%); }}
.st-key-casebar button, .st-key-librarybar button {{ background: #FFFFFF; color: {BLUE[0]};
  border-color: #FFFFFF; font-weight: 600; }}
.st-key-casebar button:hover, .st-key-librarybar button:hover {{ background: {INK}; color: #FFFFFF; }}
.cl-bar {{ display: flex; align-items: center; gap: .8rem; color: #FFFFFF; flex-wrap: wrap; }}
.cl-bar h1 {{ color: #FFFFFF; font-size: 1.5rem; line-height: 1.15; margin: 0; padding: 0;
  overflow-wrap: anywhere; }}
.cl-bar .cl-pic {{ background: #FFFFFF; width: 2rem; height: 2rem; }}
.cl-bar .cl-state {{ margin: 0; }} .cl-bar .cl-state .cl-pic {{ width: 1rem; height: 1rem;
  background: currentColor; }}
.cl-chip {{ border: 1px solid #FFFFFF; border-radius: 3px; padding: .05rem .5rem; font-size: .9rem; }}
/* The step bar takes the place of the tab row. */
.st-key-step [role="tablist"], .st-key-step [data-baseweb="tab-border"],
.st-key-step [data-baseweb="tab-highlight"] {{ display: none; }}
.st-key-steps {{ gap: .35rem; }}
.st-key-steps [data-testid="stHorizontalBlock"] {{ gap: .4rem; }}
.st-key-steps button {{ min-height: 3.9rem; padding: .25rem .3rem; position: relative; }}
.st-key-steps button p {{ font-weight: 600; font-size: .88rem; line-height: 1.2; white-space: normal; }}
.st-key-steps button p span {{ display: block; font-weight: 400; font-size: .8rem !important; }}
.st-key-steps button:hover {{ box-shadow: 0 0 0 2px {BLUE[0]}; }}
{_step_rules()}{HELD}
.st-key-step_overview button {{ background: {BLUE[1]}; color: {BLUE[0]}; border: 1px solid {BLUE[0]};
  border-top: 5px solid {BLUE[0]}; }}
[class*="st-key-step_"][class*="_here"] button {{ box-shadow: 0 0 0 3px {BLUE[0]}; }}
.st-key-next_step button {{ background: {BLUE[0]}; border-color: {BLUE[0]}; }}
.cl-head {{ display: flex; gap: .7rem; align-items: center; color: {INK}; }}
.cl-head h2 {{ margin: 0; padding: 0; font-size: 1.45rem; color: var(--strong); }}
.cl-head p {{ margin: 0; color: {SOFT}; }}
.cl-empty {{ border: 2px dashed var(--strong); background: var(--pale); color: {INK}; border-radius: 6px;
  padding: 1rem 1.2rem; display: flex; gap: .9rem; align-items: center; }}
.cl-empty strong {{ display: block; font-size: 1.1rem; }}
[class*="st-key-tile_"] {{ border: 1px solid #C3D0D5; border-top: 5px solid {BLUE[0]}; border-radius: 6px;
  padding: .55rem .8rem .7rem; height: 100%; gap: .2rem; }}
[class*="st-key-tile_exhibits"] {{ border-top-color: {TEAL[0]}; }}
[class*="st-key-tile_scene"] {{ border-top-color: {VIOLET[0]}; }}
[class*="st-key-tile_done"] {{ border-top-color: {GREEN[0]}; }}
[class*="st-key-tile_failed"] {{ border-top-color: {INK}; background: #EDF2F4; }}
/* A failed check is dark with words, not red. A warning is not amber, which has one meaning. */
.st-key-checks_failed {{ border: 2px solid {INK}; border-radius: 6px; padding: .6rem .9rem; }}
.st-key-checks_failed [data-testid="stAlertContainer"] {{ background: {INK}; color: #FFFFFF; }}
.st-key-checks_failed [data-testid="stAlertContainer"] p {{ color: #FFFFFF; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{ background: #DCE5E9;
  color: {INK}; border-left: 5px solid {INK}; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) p {{ color: {INK}; }}
.cl-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: .7rem; }}
.cl-item {{ border: 1px solid #C3D0D5; border-radius: 6px; padding: .6rem .75rem; color: {INK}; display: flex;
  gap: .7rem; align-items: flex-start; background: #FFFFFF; }}
.cl-item > div {{ min-width: 0; }} .cl-item strong {{ display: block; overflow-wrap: anywhere; }}
.cl-item .cl-small {{ display: block; color: {SOFT}; font-size: .85rem; overflow-wrap: anywhere; }}
.cl-item .cl-state {{ font-size: .85rem; }}
[class*="st-key-conflict_"] {{ border: 1px solid #C3D0D5; border-left: 6px solid {BLUE[0]}; border-radius: 6px;
  padding: .7rem .9rem; gap: .5rem; }}
.cl-conflict, .cl-help {{ color: {INK}; line-height: 1.4; }}
.cl-conflict header {{ display: flex; gap: .7rem; align-items: baseline; flex-wrap: wrap; margin-bottom: .5rem; }}
.cl-conflict header strong {{ font-size: 1.1rem; }}
.cl-label {{ background: {BLUE[1]}; color: {BLUE[0]}; border: 1px solid {BLUE[0]}; border-radius: 3px;
  padding: 0 .5rem; font-weight: 600; font-size: .85rem; }}
.cl-pair {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); gap: .7rem; }}
.cl-record {{ background: #F4F7F8; border-radius: 6px; padding: .5rem .75rem; overflow-wrap: anywhere; }}
.cl-record strong {{ display: block; }}
.cl-conflict .cl-small, .cl-help .cl-small, .cl-facts .cl-small {{ color: {SOFT}; font-size: .85rem; display: block; }}
.cl-conflict p {{ margin: .5rem 0 0; }} .cl-help {{ margin-top: .5rem; }}
.cl-help ul {{ margin: .2rem 0 0 !important; padding-left: 1.2rem !important; }}
.cl-facts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); gap: .7rem; color: {INK}; }}
.cl-facts > div {{ background: var(--pale); border-radius: 6px; padding: .4rem .75rem; overflow-wrap: anywhere; }}
.cl-facts strong {{ display: block; }}
.st-key-speed_result {{ border: 1px solid #C3D0D5; border-left: 6px solid {BLUE[0]}; border-radius: 6px;
  padding: .7rem .9rem; gap: .3rem; }}
.st-key-speed_result h3, .st-key-scene_form h3, .st-key-scene_mark_form h3,
.st-key-confirm_form h3, .st-key-approve_form h3 {{ padding: 0; color: {INK}; font-family: inherit; font-size: 1.3rem; font-weight: 700; }}
.cl-entries {{ list-style: none; margin: 0 !important; padding: 0 !important; color: {INK};
  display: grid; grid-template-columns: repeat(auto-fill, minmax(min(24rem, 100%), 1fr)); gap: .5rem; }}
.cl-entries li {{ display: flex; gap: .7rem; align-items: center; margin: 0 !important; border: 1px solid #C3D0D5;
  border-radius: 6px; padding: .4rem .7rem; }}
.cl-entries .cl-count {{ background: {BLUE[1]}; color: {BLUE[0]}; border-radius: 6px; padding: .3rem .5rem;
  font-weight: 700; min-width: 2.4rem; text-align: center; }}
.cl-table {{ width: 100%; border-collapse: collapse; margin: .5rem 0; }}
.cl-table th, .cl-table td {{ text-align: left; vertical-align: top; padding: .4rem .6rem .4rem 0; border-bottom: 1px solid #D9E1E5; }}
.cl-entries li > div {{ min-width: 0; overflow-wrap: anywhere; }} .cl-entries strong {{ display: block; }} .cl-entries .cl-small {{ color: {SOFT}; font-size: .85rem; }}
.cl-s-noted {{ color: {INK}; }}
.st-key-scene_form, .st-key-scene_mark_form, .st-key-confirm_form {{ border: 1px solid #C3D0D5; border-top: 4px solid {VIOLET[0]}; border-radius: 6px;
  padding: .8rem 1rem 1rem; }}
.cl-source {{ border: 1px solid #C3D0D5; border-left: 6px solid {BLUE[0]}; border-radius: 6px; color: {INK};
  padding: .6rem .9rem; margin-bottom: .6rem; line-height: 1.45; overflow-wrap: anywhere; }}
.cl-source p {{ margin: .3rem 0 0; white-space: pre-line; }}
.cl-source .cl-small {{ color: {SOFT}; font-size: .85rem; display: block; }}
.cl-source.cl-model {{ border-left: 6px dashed #8FA3AB; background: #F4F7F8; }}
.cl-chart {{ border: 1px solid #C3D0D5; border-radius: 6px; padding: .5rem .8rem .3rem; color: {INK};
  container-type: inline-size; overflow-x: auto; }}
.cl-lane {{ --lane: calc(max(100cqw, 44rem) - 8.5rem); min-width: 44rem; display: grid; grid-template-columns: 8rem 1fr; gap: .5rem; border-top: 1px solid #DCE5E9;
  padding: .3rem 0; }}
.cl-lane > strong {{ font-size: .85rem; overflow-wrap: anywhere; }}
.cl-lane ol {{ position: relative; margin: 0 !important; padding: 0 !important; list-style: none; }}
.cl-lane li {{ position: absolute; display: flex; align-items: center; gap: .2rem; margin: 0; padding: 0;
  white-space: nowrap; line-height: 1.2rem; }}
.cl-lane li b {{ font-size: .75rem; font-weight: 600; }}
.cl-chart i {{ display: inline-block; box-sizing: border-box; height: .9rem; border-radius: 2px;
  border: 2px solid {BLUE[0]}; background: #FFFFFF; }}
.cl-chart i.cl-throughout {{ background: {BLUE[0]}; }}
.cl-chart i.cl-unknown {{ border-style: dashed; border-color: {INK}; }}
.cl-axis {{ border-top: 0; }} .cl-axis > div {{ position: relative; height: 1.2rem; }}
.cl-axis span {{ position: absolute; font-size: .75rem; color: {SOFT}; border-left: 1px solid #8FA3AB;
  padding-left: .2rem; }}
.cl-chart p {{ font-size: .85rem; margin: .3rem 0 0; }} .cl-chart p i {{ width: 1.6rem; vertical-align: -.15rem;
  margin: 0 .4rem 0 0; }} .cl-chart p i + i, .cl-chart p i:nth-of-type(2) {{ margin-left: 1.2rem; }}
.st-key-import_card {{ background: {BLUE[1]}; border-left: 8px solid {BLUE[0]}; border-radius: 6px;
  padding: .8rem 1.2rem .9rem; }}
.st-key-import_card [data-baseweb="input"], .st-key-import_card [data-baseweb="base-input"],
.st-key-import_card input {{ background: #FFFFFF; }}
@media (max-width: 1150px) {{
  :is(.st-key-steps, .st-key-casebar, .st-key-librarybar) [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; }}
  .st-key-steps [data-testid="stColumn"] {{ min-width: 15%; flex: 1 1 15%; }}
  .st-key-steps button {{ min-height: 3.2rem; padding: .25rem 1rem; }}
  :is(.st-key-casebar, .st-key-librarybar) [data-testid="stColumn"] {{ min-width: 9rem; flex: 1 1 9rem; }}
  :is(.st-key-casebar, .st-key-librarybar) [data-testid="stColumn"]:first-child {{ min-width: 100%; }} }}
@media (max-width: 700px) {{ .st-key-steps [data-testid="stColumn"] {{ min-width: 30%; flex: 1 1 30%; }}
  :is(.st-key-casebar, .st-key-librarybar) {{ padding-right: 1rem; }}
  :is(.st-key-casebar, .st-key-librarybar) [data-testid="stColumn"] {{ min-width: 7.5rem; flex: 1 1 7.5rem; }}
  .st-key-steps button {{ padding: .25rem .8rem .25rem .4rem; }} }}
""" + "".join(icon_rule(f"home-{name}", path) for name, path in ICONS.items())


@dataclass(frozen=True)
class Step:
    name: str
    state: str
    words: str


def _count(number, one, many=None):
    return f"{number} {one if number == 1 else many or one + 's'}"


def steps(review):
    """Every step with its state. After a failed check, only that is said."""
    if review.problems:
        return [Step(name, ATTENTION, "Checks failed") if name == CUSTODY
                else Step(name, WITHHELD, "Withheld") for name in STEPS]
    own = review.data_label == OWN_EXPERIMENT
    made = {name: Step(name, UNUSED, "Not used here") for name in STEPS}

    def put(name, state, words):
        made[name] = Step(name, state, words)

    if not own:
        rows = review.scene.rows if review.scene else []
        unmarked = sum(r.status == NOT_MARKED for r in rows)
        if review.scene is None:
            put(SCENE, NOT_STARTED, "Not started")
        elif not rows:
            put(SCENE, ATTENTION, "No items listed")
        elif unmarked:
            put(SCENE, ATTENTION, f"{unmarked} of {len(rows)} not marked")
        else:
            put(SCENE, DONE, "All items marked")
        held = review.exhibits.exhibits if review.exhibits else []
        waiting = cases.flags_waiting(review)
        if not held:
            put(EXHIBITS, NOT_STARTED, "Not started")
        elif waiting:
            put(EXHIBITS, EXPLAIN, f"{_count(waiting, 'flag')} to explain")
        elif missing := cases.diary_missing(review):
            put(EXHIBITS, ATTENTION, f"{_count(missing, 'diary reference')} missing")
        else:
            put(EXHIBITS, DONE, _count(len(held), "exhibit"))
        put(LAB, *_lab_step(review.lab))
        counts = Counter(f.label for f in review.findings)
        look = sum(n for label, n in counts.items() if label != NONE)
        for name in (TIMELINE, CONFLICTS):
            put(name, WAITING, "Needs evidence")
        if review.imported:
            put(TIMELINE, DONE, _count(len(review.events), "event"))
            put(CONFLICTS, *((ATTENTION, f"{look} to look at") if look else (DONE, "None found")))
    put(ADDED, UNUSED, "Not used")
    if review.added:
        put(ADDED, DONE, _count(len(review.added.files), "file"))
    put(EVIDENCE, *((DONE, f"{_count(len(review.files), 'file')} match" + (
        "es" if len(review.files) == 1 else "")) if review.imported else (NOT_STARTED, "Not imported")))
    claim = review.case is not None and review.case.speed_check is not None
    if not review.imported:
        put(SPEED, WAITING, "Needs evidence")
    elif claim:
        checked = any(SPEED_ACTION.fullmatch(e.action) for e in review.custody)
        put(SPEED, *((DONE, "Checked") if checked else (NOT_STARTED, "Not checked yet")))
    else:
        put(SPEED, UNUSED, "No speed claim")
    built = [n for n, e in enumerate(review.custody) if e.action == REPORT_ACTION]
    if not (review.imported or review.entered_here):
        put(REPORT, WAITING, "Nothing to report")
    elif not built:
        put(REPORT, NOT_STARTED, "Not built yet")
    elif built[-1] < len(review.custody) - 1:
        put(REPORT, ATTENTION, "Case changed since")
    else:
        put(REPORT, DONE, "Built")
    put(CUSTODY, *((DONE, cases.PASSED) if review.custody else (WAITING, "Nothing recorded")))
    return [made[name] for name in STEPS]


def _lab_step(record):
    """Not used is not open: many cases have no lab work. Nothing here holds up another step."""
    if record is None:
        return UNUSED, "Not used"
    sent = {i for e in record.current(lab.SUBMISSION) for i in e.data["exhibits"]}
    sent |= {e.data["exhibit"] for e in record.current(lab.DECISION)}
    if not sent:
        return ATTENTION, "Not submitted"
    choices = [d and d.data["choice"] for d in map(record.standing_decision, sent)]
    if None in choices:
        return ATTENTION, f"{choices.count(None)} to check in"
    results = record.current(lab.RESULT)
    waiting = [r for r in results if not record.release_of(r)]
    if to_correct := sum(record.sent_back(r) for r in waiting):
        return ATTENTION, f"{to_correct} to correct"
    unapproved = [r for r in waiting if record.approval(r) is None]
    withdrawn = sum(record.withdrawn(r) is not None for r in unapproved)
    if to_review := len(unapproved) - withdrawn:
        return ATTENTION, f"{to_review} to review"
    if to_release := len(waiting) - len(unapproved):
        return ATTENTION, f"{to_release} to release"
    if withdrawn:
        return ATTENTION, f"{withdrawn} withdrawn"
    if back := choices.count(lab.SENT_BACK):
        return ATTENTION, f"{back} sent back"
    if empty := len(sent - {r.data["exhibit"] for r in results}):
        return ATTENTION, f"{empty} without a result"
    return DONE, f"{len(results)} released"


def next_step(made, here):
    """The first open step after this one, going round once. None if nothing is open."""
    start = STEPS.index(here) + 1 if here in STEPS else 0
    order = made[start:] + made[:start]
    return next((s for s in order if s.state in OPEN and s.name != here), None)


def status(review, made):
    """(look, words) for the header: one of the looks of a home screen card."""
    if review.problems:
        return "failed", "Checks failed"
    if any(s.state == EXPLAIN for s in made):
        return "explain", f"{cases.PASSED}, {cases.open_flags(review)}"
    if review.empty:
        return "later", "Not started"
    if cases.diary_missing(review):
        return "later", f"{cases.PASSED}, {cases.open_flags(review)}"
    waiting = sum(s.state in (ATTENTION, NOT_STARTED) for s in made)
    if waiting:
        return "later", f"{cases.PASSED}, {_count(waiting, 'step')} open"
    return "passed", "Every step is done"


def bar_html(case_id, label, look, words):
    return (f'<div class="cl-bar">{pic("case")}<h1>{esc(title(case_id))}</h1>'
            f'<span class="cl-chip">{esc(label)}</span>'
            f'<span class="cl-state cl-s-{look}">{pic(look)}{esc(words)}</span></div>')


def library_html():
    return (f'<div class="cl-bar">{pic("book")}<h1>Knowledge base</h1>'
            '<span class="cl-chip">Reference documents</span></div>')


def head_html(tint, icon, heading, text=""):
    """The heading of a step. Fixed words only."""
    return (f'<div class="cl-head cl-t-{tint}"><span class="cl-tile">{pic(icon)}</span><div>'
            f"<h2>{heading}</h2>" + (f"<p>{text}</p>" if text else "") + "</div></div>")


def empty_html(tint, icon, heading, text):
    """Nothing here yet, and what to do about it. Fixed words only."""
    return (f'<div class="cl-empty cl-t-{tint}"><span class="cl-tile">{pic(icon)}</span>'
            f"<div><strong>{heading}</strong>{text}</div></div>")


def withheld_html():
    return empty_html("held", "failed", "Withheld until the checks pass.",
                      "The reasons are listed above. Nothing here can be relied on until then.")


def item_html(tint, icon, name, lines, look, words):
    """One card of a grid. Everything but the tint, icon and look may be typed text."""
    small = "".join(f'<span class="cl-small">{esc(line)}</span>' for line in lines if line)
    state = f'<span class="cl-state cl-s-{look}">{pic(look)}{esc(words)}</span>' if words else ""
    return (f'<div class="cl-item cl-t-{tint}"><span class="cl-tile">{pic(icon)}</span><div>'
            f"<strong>{esc(name)}</strong>{small}{state}</div></div>")


def grid_html(cards):
    return f'<div class="cl-grid">{"".join(cards)}</div>'


KINDS = {"json": "Case description", "csv": "Table of records", "txt": "Statements"}


def files_html(files):
    """A card per evidence file. The hashes are in the table under Details."""
    cards = []
    for path, _, status in files:
        ending = path.rsplit(".", 1)[-1].lower()
        same = status == "matches"
        cards.append(item_html("open", "file" if ending in KINDS else "scene", path,
                               [KINDS.get(ending, "Video")], "passed" if same else "failed",
                               "Same as when imported" if same else status))
    return grid_html(cards)


STEPS_IN_MINUTES = (1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440, 2880, 10080, 43200, 525600)


def _ticks(start, end, zone):
    """At most 12 round times between two moments, in the zone they are shown in."""
    minutes = (end - start).total_seconds() / 60
    step = next((s for s in STEPS_IN_MINUTES if minutes / s <= 12), STEPS_IN_MINUTES[-1])
    day = start.astimezone(ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
    first = int((start - day).total_seconds() // (step * 60)) + 1
    at = [day + timedelta(minutes=step * n) for n in range(first, first + 14)]
    form = "%H:%M" if step < 1440 else "%Y-%m-%d"
    return [(t, t.strftime(form)) for t in at if start <= t <= end]


def timeline_html(events, zone):
    """One row per source. Each record is drawn as its whole range, never as a point."""
    timed = [e for e in events if e.start_time]
    if not timed:
        return empty_html("open", "timeline", "No record has a known time.",
                          "Every record is in the table under Details.")
    first, last = min(e.start_time for e in timed), max(e.end_time for e in timed)
    spare = max((last - first) * 0.02, timedelta(seconds=30))
    first, whole = first - spare, (last - first + 2 * spare).total_seconds()

    def place(moment):
        return 100 * (moment - first).total_seconds() / whole

    ticks = "".join(f'<span style="left:{place(t):.2f}%">{words}</span>'
                    for t, words in _ticks(first, first + timedelta(seconds=whole), zone))
    rows = []
    for source in sorted({e.source_file for e in timed}):
        ends, bars = [], []  # ends: where each line of this row is free again
        for e in sorted((e for e in timed if e.source_file == source),
                        key=lambda e: (e.start_time, e.source_line)):
            left, width = place(e.start_time), place(e.end_time) - place(e.start_time)
            needs = max(width, 0.4) + 0.7 * min(len(e.subject), 12) + 1  # room for its name
            line = next((n for n, free in enumerate(ends) if free <= left), len(ends))
            ends[line:line + 1] = [left + needs]
            kind = e.time_kind if e.time_kind in ("within", "throughout") else "unknown"
            about = (f"{e.subject}, {e.location or 'unknown place'}, {e.time_kind or 'kind not recorded'}"
                     f" {span(e.start_time, e.end_time, zone)}, line {e.source_line}")
            bars.append(f'<li style="left:{left:.2f}%;top:{line * 1.35:.2f}rem" title="{esc(about)}">'
                        f'<i class="cl-{kind}" style="width:max(5px,{width * 0.01:.5f} * var(--lane))"></i>'
                        f"<b>{esc(e.subject[:12])}</b></li>")
        rows.append(f'<div class="cl-lane"><strong>{esc(source)}</strong>'
                    f'<ol style="height:{len(ends) * 1.35 + .2:.2f}rem">{"".join(bars)}</ol></div>')
    return (f'<div class="cl-chart"><div class="cl-lane cl-axis"><strong>{esc(local(first, zone)[:10])} {esc(zone)}</strong>'
            f'<div>{ticks}</div></div>{"".join(rows)}'
            '<p><i class="cl-within"></i> one moment, somewhere in this range'
            '<i class="cl-throughout"></i> the whole of this range. Very short ranges are drawn a little wider, so that they can'
            ' be seen.</p></div>')


def untimed_html(events):
    """Records without a time. They are never placed on the chart."""
    return grid_html(item_html("open", "timeline", f"{e.subject}, {e.location or 'unknown place'}",
                               [f"{e.source_file} line {e.source_line}", e.description],
                               "later", "Time not known") for e in events if not e.start_time)


# What each label means, without saying which record is wrong or why.
MEANING = {pairs.HARD: "Cannot both be correct", pairs.SOFT: "Fit for only some of the possible times",
           pairs.GAP: "Could not be compared", NONE: "Consistent"}


def _record_html(name, event, zone):
    when = ("Time not known" if event.start_time is None else
            f"{event.time_kind or 'kind not recorded'} {span(event.start_time, event.end_time, zone)}")
    return (f'<div class="cl-record"><span class="cl-small">Record {name}</span>'
            f"<strong>{esc(event.location or 'Unknown place')}</strong><div>{esc(when)}</div>"
            f"<div>{esc(event.description)}</div>"
            f'<span class="cl-small">{esc(event.source_file)} line {event.source_line}</span></div>')


def help_html(advice):
    if not advice:
        return ""
    return (f'<div class="cl-help"><strong>{esc(HEADING)}</strong><ul>' + "".join(
        f'<li>{esc(s.what)} <span class="cl-small">Why: {esc(s.why)}</span></li>'
        for s in advice) + "</ul></div>")


def conflict_html(finding, advice, zone):
    """Two records side by side, in the order of their sources. Both are drawn alike."""
    travel = "" if finding.travel is None else f" Travel time used: {finding.travel} s."
    return (f'<div class="cl-conflict"><header><span class="cl-label">{finding.label}</span>'
            f"<strong>{MEANING[finding.label]}</strong><span>Subject {esc(finding.a.subject)}</span>"
            f'</header><div class="cl-pair">{_record_html("A", finding.a, zone)}'
            f'{_record_html("B", finding.b, zone)}</div>'
            f"<p><strong>Why:</strong> {esc(finding.rule)}{travel}</p>{help_html(advice)}</div>")


def facts_html(facts, tint="open"):
    """(name, value) pairs in a row. The values may be typed text."""
    return (f'<div class="cl-facts cl-t-{tint}">' + "".join(
        f'<div><span class="cl-small">{esc(name)}</span><strong>{esc(value)}</strong></div>'
        for name, value in facts) + "</div>")


# Custody log actions in plain words. A speed entry's result is not repeated here, and an
# action that is not listed is shown as recorded.
WORDS = {"INGEST": "Evidence file recorded", "IMPORT_COMPLETE": "Import finished",
         "IMPORT_FAILED": "Import stopped before it finished",
         "TAMPER_DETECTED": "A file did not match its recorded hash",
         "REPORT": "Report built", "RECOVERED": "A save that was cut off was finished",
         "ENTRY_NOT_SAVED": "A save was cut off and its entry is not in the log",
         "EXHIBIT_ADD": "Exhibit added", "EXHIBIT_CORRECT": "Exhibit entry corrected",
         "EXHIBIT_EVENT": "Exhibit custody event recorded",
         "EXHIBIT_LIMIT": "Exhibit time limit set",
         "EXHIBIT_HOLDER": "Person or place registered",
         "EXHIBIT_RETIRE": "Registered name retired or replaced",
         "EXHIBIT_EXPLAIN": "Explanation recorded",
         "EXHIBIT_MARK": "Exhibit marked for DNA examination, or not",
         "EXHIBIT_CONFIRM": "Receiver confirmation recorded",
         "LAB_QUESTION": "Question to the lab recorded",
         "LAB_SUBMISSION": "Submission to the lab recorded",
         "LAB_DECISION": "Exhibit accepted or returned by the lab",
         "LAB_ASSIGNMENT": "Exhibit assigned to an examiner",
         "LAB_NOTE": "Examination note recorded", "LAB_RESULT": "Result typed by the examiner",
         "LAB_REVIEW": "Result reviewed", "LAB_RELEASE": "Result released",
         "LAB_WITHDRAWAL": "Release withdrawn", "LAB_EXPLANATION": "Flag on a form explained",
         "LAB_DRAFT": "AI draft written, not checked",
         "LAB_NARRATIVE": "Narrative edited and approved by the examiner",
         "LAB_PERSON": "Person added by case code", "LAB_REFERENCE": "Reference sample registered",
         "LAB_QUESTIONED": "Questioned print or image described",
         "LAB_CANDIDATES": "Candidate list typed", "LAB_SHOWN": "Reference or candidate shown",
         "LAB_COMPARISON": "Outcome of an examiner recorded",
         "LETTER": "Draft forwarding letter built",
         "VEHICLE_LIMIT": "Speed limit for vehicle records set",
         "FILE_KEPT": "File or frame kept", "FILE_ADD": "File added for analysis",
         "FILE_CHECK": "File check recorded", "FILE_BOOKMARK": "Bookmark on a video recorded",
         "FILE_UNMARK": "Bookmark taken back", "FILE_FRAME": "Frame extracted from a video",
         "SCENE_LIST": "Scene checklist recorded", "SCENE_MARK": "Scene item marked",
         "SCENE_PHOTO": "Staged photo recorded", "SCENE_PHOTO_WITHDRAW": "Staged photo withdrawn",
         "KB_APPROVE": "Document approved", "KB_ANSWER": "Answer recorded",
         "KB_EVALUATION": "Test questions run", "KB_ITEM_ADD": "Checklist item added",
         "KB_ITEM_CONFIRM": "Checklist item confirmed",
         "KB_ITEM_WITHDRAW": "Checklist item withdrawn"}
LATEST = 9


def action_words(action):
    first = action.split(" ", 1)[0]
    if REPORT_ACTION != action and SPEED_ACTION.fullmatch(action):
        return "Speed check recorded"
    return WORDS.get(first, action)


def entries_html(entries, zone):
    """The latest entries, newest first."""
    rows = "".join(
        f'<li><span class="cl-count">{e.sequence}</span><div><strong>'
        f"{esc(action_words(e.action))}</strong>"
        f'<span class="cl-small">{esc(local(e.timestamp, zone))} by {esc(e.actor)}</span></div></li>'
        for e in reversed(entries[-LATEST:]))
    return f'<ol class="cl-entries">{rows}</ol>'


def scene_html(rows):
    """One card per checklist item. Green is for collected only; the other marks are plain."""
    cards = []
    for row in rows:
        look = {NOT_MARKED: "later", COLLECTED: "passed"}.get(row.status, "noted")
        reason = row.marks[-1].reason if row.marks else ""
        cards.append(item_html("scene", "scene", row.item["text"], [
            row.device, reason and f"Reason, in the officer's words: {reason}",
            f"{row.item['title']}, version {row.item['version']}, page {row.item['page']}",
            "" if row.listed else "no longer on the list"], look, row.status))
    return grid_html(cards)


def passage_html(result):
    """One page found by the search."""
    return (f'<div class="cl-source"><strong>{esc(answers.cite(result))}</strong>'
            f"<p>{esc_lines(result.passage)}</p></div>")


def esc_lines(text):
    return "\n".join("\t".join(map(esc, line.split("\t"))) for line in text.splitlines())


def answer_html(answer):
    """The checked quotes first. The model's own words come last, apart and labelled."""
    drawing = "".join(
        f'<div class="cl-source"><strong>"{esc(q.text)}"</strong>'
        f'<span class="cl-small">Checked word for word: {esc(answers.cite(q.result))}</span></div>'
        for q in answer.quotes) or empty_html("open", "book", answers.NOT_FOUND,
                                              "Try other words, or read the pages found below.")
    if answer.summary:
        drawing += (f'<div class="cl-source cl-model"><span class="cl-small">'
                    f"{esc(answers.SUMMARY_LABEL)}</span><p>{esc_lines(answer.summary)}</p></div>")
    return drawing


def documents_html(documents):
    return grid_html([item_html(
        "open", "book", d.title, [f"{d.document}, version {d.version}, {d.date}",
                                  f"{_count(d.pages, 'page')}. Source: {d.source}"],
        "failed" if d.problem else "passed" if d.status == CURRENT else "later",
        "Cannot be used" if d.problem else
        "In use" if d.status == CURRENT else "Replaced, kept for audit") for d in documents])


def checklist_html(items):
    """Every item with its state. Only a verified one is green."""
    return grid_html([item_html(
        "scene", "scene", i.text, [f"Case type: {i.case_type}. Device type: {i.device_type}",
                                   f"{i.title}, version {i.version}, page {i.page}",
                                   f"Confirmed by {i.confirmed_by}" if i.verified else i.why],
        "passed" if i.verified else "later", "Verified" if i.verified else "Not verified")
        for i in items])
