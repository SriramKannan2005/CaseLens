"""CaseLens screen. Start with:  streamlit run app.py

Text that came from case files is shown with st.text or in tables, never as
Markdown, so it cannot change how the page looks.
"""

import hashlib
import re
from datetime import date
from zoneinfo import ZoneInfo

import mysql.connector
import streamlit as st
from streamlit.errors import StreamlitAPIException

from caselens import (answers, cases, caseview, compare, config, custodychecks, documentchecks,
                      exhibitdemo, exhibits, exhibitview, filechecks, filesview, forensix, forms,
                      homeview, imagechecks, importer, knowledge, lab, labview, labwords, letter, narrative,
                      ollama, procedures, scene, vehicles, vehicleview, video, videofacts, videoscores)
from caselens.checklist import (ANY, CASE_TYPES, DEVICE_TYPES, INCOMPLETE, NONE_VERIFIED,
                                NOT_NOTHING, Checklist, format_checklist, type_problem)
from caselens.contradictions import GAP, HARD, NONE, SOFT, format_finding
from caselens.custody import CustodyLog, TamperError, interruption
from caselens.db import connect
from caselens.evidence import read_evidence
from caselens.localtime import UTC, local
from caselens.parse import OWN_EXPERIMENT, SIMULATED, CaseError, safe
from caselens.report import HASH_COVERS, build_report, file_name
from caselens.review import NO_EVIDENCE, NOT_VERIFIED, load_review
from caselens.speed import (MARK_ERROR_FRAMES, OWN_MARK_ERROR_FRAMES, action_text,
                            check_speed, check_timed_speed)
from caselens.suggest import (CASE_NOTES, SPEED_NOTES, format_suggestions, suggest_pair,
                              suggest_speed)
from caselens.video import read_frames, read_timed_frames

ADDRESS = "127.0.0.1"
LIBRARY = "Knowledge base"  # the view that is not a case
REPORT_HEIGHT = 900  # pixels, most of an A4 page at a readable size
# Fixed text only: nothing from a case file may ever be put in here.
STYLE = """<style>
div:has(> .st-key-data_label), .st-key-data_label {
  position: sticky; top: 3.75rem; z-index: 90;
}
.st-key-data_label [data-testid="stAlertContainer"] {
  color: #16252C; background: #DCE5E9; border-radius: 0; padding-left: 2.5rem;
  border-left: 0; position: relative;
}
.st-key-data_label [data-testid="stAlertContainer"]::before {
  content: ""; position: absolute; inset: 0 auto 0 0; width: 1.5rem;
  background: repeating-linear-gradient(135deg, #16252C 0 8px, #FFFFFF 8px 16px);
}
[data-testid="stCaptionContainer"] { color: #44575F; opacity: 1; }
[data-testid="stCaptionContainer"] p { color: #44575F; }
.st-key-data_label p { color: #16252C; }
""" + exhibitview.STYLE + homeview.STYLE + caseview.STYLE + labview.STYLE + vehicleview.STYLE + "</style>"
CLIP_ONLY = "This case holds only a speed clip, so there are no events."


def note(kind, *lines):
    """Keep a message for the next run, which shows the state after the change."""
    st.session_state["notes"] = (kind, lines)


def show_notes():
    """The container is there even when it is empty, here and in the two below. Streamlit knows a block
    by its place: if a message came and went above the steps' page, the browser would build that page
    again, and could stay on the old step while the step bar shows the new one."""
    kind, lines = st.session_state.pop("notes", (None, ()))
    with st.container(key="notes_shown"):
        if kind:
            getattr(st, kind)(lines[0])  # fixed words; the rest may hold text from files
            for line in lines[1:]:
                st.text(safe(line))


def open_case(case_id, case_dir):
    close_case()
    st.session_state["case"] = (case_id, str(case_dir))


def close_case():
    for key in ("case", "speed", "report", "exhibit_open", "explaining", "field_errors",
                "form_error", "exhibit_saved", "ask_folder", "step", "home_list"):
        st.session_state.pop(key, None)


def importing(action, *args):
    """Run an import. Return its result, or None after noting why it failed."""
    try:
        with st.spinner("Checking every file, then storing the events"):
            return action(*args)
    except CaseError as error:
        note("error", "Nothing was imported. Problems found:", *map(str, error.problems))
    except (importer.AlreadyImported, importer.ImportInProgress, TamperError,
            ValueError, OSError) as error:
        note("error", "Nothing was imported.", str(error))
    return None


def last_entry(moment):  # in UTC, as known_cases gives it
    return f"Last entry {moment:%d %b %Y, %H:%M} UTC"


def open_chosen(log_conn):
    """Open the case that was picked, or ask where its files are if nobody has said."""
    case_id = st.session_state.pop("chosen_case", None)
    if case_id is None:
        return
    log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
    if homeview.needs_folder(log.inspect()[0], case_id):
        st.session_state["open_id"] = st.session_state["ask_folder"] = case_id
    else:
        open_case(case_id, cases.usual_folder(case_id))
        st.rerun()


def show_all_cases(known):
    st.html(homeview.recent_html("All cases", "Latest first"))
    part = st.text_input("Part of the case name", key="find_case").strip().casefold()
    found = [(i, at) for i, at in known if part in i.casefold()
             or part in homeview.title(i).casefold()]
    if found:
        with st.container(height=170, border=False):
            for case_id, at in found[:homeview.LISTED]:
                st.button(as_text(homeview.title(case_id)), key=f"listed_{case_id}",
                          help=last_entry(at), width="stretch", on_click=remember,
                          args=("chosen_case", case_id))
            if len(found) > homeview.LISTED:
                st.caption(f"{len(found) - homeview.LISTED} more. Type part of a name to find"
                           " them.")
    else:
        st.write("No case has that in its name. Try a shorter part of it." if known
                 else "No cases yet. Press Try the demo to make one.")
    st.button("Show recent cases only", key="see_recent", on_click=remember,
              args=("home_list", False))


def show_recent(conn, log_conn, known):
    """The latest cases as cards. Each one is checked as it is drawn."""
    st.html(homeview.recent_html("Recent cases"))
    if not known:
        st.html(homeview.recent_html("No cases yet", "Press Try the demo to make one, or name a"
                                     " scene and start it."))
    for case_id, at in known[:homeview.RECENT]:
        card, _ = homeview.look(conn, log_conn, case_id)
        with st.container(key=f"case_card_{case_id}"):
            words, button = st.columns([4, 1], vertical_alignment="center")
            words.html(homeview.case_card_html(card, last_entry(at)))
            button.button(f"Open :small[{as_text(card.name)}]", key=f"recent_{case_id}",
                          width="stretch", on_click=remember, args=("chosen_case", case_id))


def show_advanced(conn, log_conn, known):
    asked = st.session_state.get("ask_folder")
    with st.expander("Advanced", expanded=bool(asked)):
        folders, more = st.columns(2, gap="large")
        with folders:
            st.markdown("**Open a case from its folder**")
            if not known:
                st.write("There are no cases yet.")
            else:
                latest = dict(known)
                chosen = st.selectbox("Case id, latest first", list(latest), key="open_id",
                                      format_func=safe)
                st.caption(last_entry(latest[chosen]))
                folder = st.text_input("Case folder", cases.usual_folder(chosen),
                                       key=f"open_dir_{chosen}",
                                       help="The folder its evidence was imported from. Leave it"
                                            " empty for a case without imported evidence.")
                if st.button("Open this case", key="open_case"):
                    open_case(chosen, folder)
                    st.rerun()
        with more:
            st.markdown("**Exhibits demo**")
            st.write("Eight made-up exhibits. Some custody records are complete and some have gaps to"
                     " look at. Four exhibits have made-up lab forms or comparisons.")
            if st.button("Load exhibits demo", key="load_exhibit_demo"):
                try:
                    with st.spinner("Entering eight made-up exhibits"):
                        open_case(exhibitdemo.load_exhibit_demo(conn, log_conn), "")
                except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
                    note("error", "The exhibits demo was not loaded.", str(error))
                st.rerun()
            st.markdown("**Knowledge base**")
            st.write("Approved reference documents and the scene checklist made from them.")
            st.button("Open the knowledge base", key="open_library", on_click=remember,
                      args=("view", LIBRARY))
        st.caption("DEMO DATABASE: kept apart from your own cases" if config.DEMO_MODE else
                   "Demo cases cannot be deleted. To keep them in a separate database, start"
                   " CaseLens with: python -m caselens.demo")


def show_home(conn, log_conn):
    open_chosen(log_conn)
    known = cases.known_cases(conn)
    if st.session_state.get("ask_folder"):
        st.info("CaseLens does not know where this case's files are. Fill in the folder under"
                " Advanced, below.")
    with st.container(key="home"):
        left, right = st.columns([8, 5], gap="medium")
        with left:
            with st.container(key="home_demo"):
                words, button = st.columns([5, 3], vertical_alignment="center")
                words.html(homeview.panel_html(
                    "open", "play", "See it work on a made-up case",
                    "Camera, gate and phone records, a vehicle video and eight exhibits.",
                    "it is made, checked and opened for you, in about 15 seconds."))
                if button.button("Try the demo", key="load_demo", type="primary",
                                 width="stretch"):
                    try:
                        made = importing(cases.load_demo, conn, log_conn, "analyst")
                        if made:
                            open_case(*made[:2])
                            note("success", f"Imported {made[2].events} events and entered"
                                            " eight exhibits.")
                    except cases.DemoIncomplete as error:
                        open_case(*error.made[:2])
                        note("error", "The records were imported, but not every exhibit was"
                                      " entered.", str(error))
                    st.rerun()
            to_open, to_start = st.columns(2, gap="small")
            with to_open.container(key="home_open", height="stretch"):
                st.html(homeview.panel_html(
                    "open", "case", "Open a case", "Go on with a case that was started here.",
                    "you pick one from the list. Its records are checked again as it opens."))
                st.button("See all cases", key="see_cases", on_click=remember,
                          args=("home_list", True))
            with to_start.container(key="home_scene", height="stretch"):
                st.html(homeview.panel_html(
                    "scene", "scene", "Start a scene", "Record a made-up scene from the beginning.",
                    "a new case opens, ready for the scene and its exhibits."))
                name, button = st.columns([3, 2], vertical_alignment="bottom", gap="small")
                case_id = name.text_input("Name for the new case", key="new_id",
                                          help="Letters, digits, '-' and '_'.").strip()
                if button.button("Start", key="new_scene", width="stretch"):
                    try:
                        cases.check_new(log_conn, case_id)
                    except ValueError as error:
                        note("error", "This name cannot be used.", str(error))
                    else:
                        open_case(case_id, "")
                        st.session_state["step"] = caseview.SCENE
                    st.rerun()
        with right:
            if st.session_state.get("home_list"):
                show_all_cases(known)
            else:
                show_recent(conn, log_conn, known)
        st.html(homeview.steps_html())
    show_advanced(conn, log_conn, known)


def show_import(conn, log):
    with st.container(key="import_card"):
        st.html(homeview.panel_html(
            "open", "file", "Import evidence",
            "Choose the folder that holds case.json and the files it lists. Simulated cases and"
            " your own speed clips only.",
            "every file is checked first. If one has a problem, nothing is imported and the"
            " problems are listed."))
        folder, button = st.columns([5, 2], vertical_alignment="bottom")
        case_dir = folder.text_input("Case folder", st.session_state["case"][1], key="case_dir",
                                     help="The folder that holds case.json.")
        if button.button("Import this folder", key="import", type="primary", width="stretch"):
            result = importing(importer.import_case, conn, log, case_dir, "analyst")
            if result:
                open_case(log.case_id, case_dir)
                note("success", f"Imported {result.events} events.")
            st.rerun()


TILES = {"Unmarked scene items": "scene", "Exhibit flags": "exhibits"}  # the others are blue


def show_overview(review, case_id, case_dir):
    st.html(caseview.head_html("open", "case", "Overview",
                               "What this case holds, from checks that were run just now."))
    if review.empty:
        st.html(caseview.empty_html(
            "scene", "scene", "This case is empty.",
            "Start with the scene, or go to Exhibits to add one, or to Evidence to import records."
            " The steps above lead there."))
    else:
        facts = cases.overview(review)
        *counts, unmarked, checked = facts
        row = [*counts, unmarked, cases.exhibit_fact(review), checked]
        for start in range(0, len(row), 4):
            for n, (column, fact) in enumerate(zip(st.columns(4), row[start:start + 4]), start):
                look = TILES.get(fact.label, "open")
                if fact is checked:
                    look = "failed" if review.problems else "done"
                with column.container(key=f"tile_{look}_{n}", height="stretch"):
                    st.metric(fact.label, fact.value)
                    st.caption(fact.note)
    with st.expander("Details"):
        st.caption("Case id")
        st.text(safe(case_id))
        if case_dir:
            st.caption("Case folder")
            st.text(safe(case_dir))


def show_evidence(conn, log, review):
    st.html(caseview.head_html("open", "file", "Evidence",
                               "The files this case rests on. Each one is compared with the"
                               " fingerprint recorded at import, every time the case is shown."))
    if review.files:
        st.html(caseview.files_html(review.files))
        with st.expander("Details: SHA-256 of every file"):
            st.dataframe([{"file": safe(path), "SHA-256 recorded on load": digest,
                           "check now": safe(status)} for path, digest, status in review.files],
                         hide_index=True)
        if review.imported:
            st.caption("Evidence is imported once per case. New or changed files need a new case.")
    elif not review.imported:
        st.html(caseview.empty_html("open", "file", "No evidence imported.",
                                    "This case holds only what was entered here. Import a folder"
                                    " below to get a timeline, conflicts and the speed check."))
    if not review.imported:
        show_import(conn, log)


def show_timeline(log, review):
    st.html(caseview.head_html("open", "timeline", "Timeline",
                               "What each source recorded, after its clock was corrected."))
    if review.problems:
        st.html(caseview.withheld_html())
    elif not review.imported:
        st.html(caseview.empty_html("open", "timeline", "There is no timeline yet.",
                                    "Import evidence first. The Evidence step shows how."))
        return
    if review.data_label == OWN_EXPERIMENT and not review.events:
        st.html(caseview.empty_html("open", "speed", CLIP_ONLY, " Go to the speed check."))
        return
    zone = review.zone
    if not review.problems:
        st.html(caseview.timeline_html(review.events, zone))
        unknown = [e for e in review.events if not e.start_time]
        if unknown:
            st.html(caseview.untimed_html(unknown))
    with st.expander("Details: every record and how each clock was corrected"):
        show_records(review, zone)
    if not review.problems and review.case and review.case.vehicles:
        show_vehicles(log, review, zone)


def show_vehicles(log, review, zone):
    """Each vehicle's records in order, with every gap named, and the speed check if a limit is set."""
    st.subheader("Vehicle records")
    saved, place = st.session_state.pop("vehicle_saved", None), st.empty()
    if saved:
        place.success(saved)  # fixed words and a number
    st.write(f"{vehicles.NOT_DRIVER} {vehicles.NO_ROUTE}")
    fleet, limit = review.case.vehicles, vehicles.limit_of(review.vehicles)
    code = st.selectbox("Vehicle", fleet.codes, key="vehicle_code")
    records = vehicles.records_of(review.events, code)
    if not records:
        st.write("No record names this vehicle.")
    else:
        st.html(vehicleview.map_html(fleet.places, records))
        st.caption(vehicles.MAP_NOTE)
        st.html(vehicleview.journey_html(records, zone))
    st.markdown("**Speed check**")
    if limit is None:
        st.write(vehicles.NOT_RUN)
    else:
        st.text(safe(vehicles.limit_words(limit)))
        found = vehicles.speeds(records, fleet.distances, limit.kmh)
        st.write(f"Pairs of records at different or unknown places: {vehicles.counted(found)}.")
        st.caption(vehicles.SPEED_MEANING)
        if found:
            st.dataframe([{"records": f"{s.a} and {s.b}", "result": s.result, "road (m)": s.metres,
                           "why": s.why} for s in found], hide_index=True)
    with st.expander("Set the speed limit"):
        st.caption("CaseLens does not suggest a limit. It applies to every vehicle in this case. Leave it"
                   " empty to stop checking.")
        key = f"vehicle_limit_{review.vehicles.seen if review.vehicles else 0}"
        kmh = beside(key, st.number_input("Speed limit in km/h", 0.0, None, None, key=key))
        reason = typed("Reason for this limit *", f"{key}_reason")
        name = typed("Your name *", "vehicle_by")
        if st.button("Record this limit", key="vehicle_limit", type="primary"):
            book = vehicles.VehicleBook(log, vehicles.VEHICLES / log.case_id)
            save(key, "Limit recorded", [
                ("hours", key, "Speed limit in km/h", kmh, False),
                ("reason", f"{key}_reason", "Reason for this limit", reason, True),
                ("by", "vehicle_by", "Your name", name, True)],
                book, book.set_limit, review, kmh, reason, name, note="vehicle_saved")
        form_end(key, "Not recorded")


def show_records(review, zone):
    st.caption(f"All times are {zone}; they are stored in UTC. 'within' is one moment "
               "in the range; 'throughout' is the whole of it.")
    if review.problems:
        st.warning("NOT VERIFIED: stored events shown as they are in the database.")
    ordered = sorted(review.events, key=lambda e: (
        e.start_time is None, e.start_time.timestamp() if e.start_time else 0,
        e.source_file, e.source_line))
    st.dataframe([{
        f"from ({zone})": local(e.start_time, zone), f"to ({zone})": local(e.end_time, zone),
        "kind": e.time_kind or "",
        "subject": safe(e.subject), "place": safe(e.location or "unknown place"),
        "source file": safe(e.source_file), "line": e.source_line, "module": safe(e.module),
        "description": safe(e.description)} for e in ordered], hide_index=True)
    if review.offsets:
        st.caption("Clock offsets (source clock minus reference clock).")
        st.dataframe([{
            "source": safe(o.source), "status": o.status,
            "offset from (s)": o.low, "offset to (s)": o.high,
            "shared events": ", ".join(
                f"{safe(s.ref)} {s.difference:+d} s" for s in o.shared),
            "how": safe(o.message)} for o in review.offsets], hide_index=True)


def show_conflicts(review):
    st.html(caseview.head_html("open", "conflicts", "Conflicts",
                               "Two records about one subject that do not fit together. It does"
                               " not say which is wrong."))
    if review.problems:
        st.html(caseview.withheld_html())
        return
    if not review.imported:
        st.html(caseview.empty_html("open", "conflicts", "There is nothing to compare yet.",
                                    "Import evidence first. The Evidence step shows how."))
        return
    if review.data_label == OWN_EXPERIMENT:
        st.html(caseview.empty_html("open", "speed", CLIP_ONLY, " Go to the speed check."))
        return
    show_all = st.checkbox("Show consistent pairs too", key="show_all")
    order = {HARD: 0, SOFT: 1, GAP: 2, NONE: 3}
    shown = [f for f in sorted(review.findings, key=lambda f: order[f.label])
             if show_all or f.label != NONE]
    if not shown:
        st.html(caseview.empty_html("done", "passed", "No conflicts or gaps among the compared"
                                    " pairs.", "Tick the box above to see the pairs that fit."))
    for n, finding in enumerate(shown):
        advice = suggest_pair(finding, review.offsets)
        with st.container(key=f"conflict_{n}"):
            st.html(caseview.conflict_html(finding, advice, review.zone))
            with st.expander("Details"):
                words = format_suggestions(advice)
                st.text(format_finding(finding, review.zone) + (f"\n\n{words}" if words else ""))
    with st.expander("How pairs are compared"):
        st.caption("HARD means the two records cannot both be correct. It does not say "
                   "which is wrong. Statement times are treated as exact, and a device "
                   "record places the device, not necessarily the person.")
        if any(f.label in (GAP, SOFT) for f in shown):
            st.caption(" ".join(CASE_NOTES))


@st.cache_data(show_spinner=False, max_entries=2)
def decode(data, timed):
    return read_timed_frames(data) if timed else read_frames(data)


def show_speed(review, log, case_dir):
    st.html(caseview.head_html("open", "speed", "Speed check",
                               "Does the video fit the claimed speed? Pick the frame at each"
                               " mark."))
    if review.problems:
        st.html(caseview.withheld_html())
        return
    if not review.imported:
        st.html(caseview.empty_html("open", "speed", "There is no video to check yet.",
                                    "Import evidence first. The Evidence step shows how."))
        return
    check = review.case.speed_check
    if check is None:
        st.html(caseview.empty_html("open", "speed", "This case has no speed claim.",
                                    "There is nothing to do here. Go on to the report."))
        return
    try:  # hash checked again on this read
        data = read_evidence(log, case_dir, check.video)
        own = review.data_label == OWN_EXPERIMENT
        timing, frames = decode(data, own)  # frame times if own, else frames per second
    except (TamperError, ValueError, OSError) as error:
        st.error("The video could not be used.")
        st.text(safe(error))
        return
    if own:
        gaps = [(b - a) * 1000 for a, b in zip(timing, timing[1:])]
        rate = ("each frame's own time is used"
                + (f", {min(gaps):.0f} to {max(gaps):.0f} ms apart" if gaps else ""))
        rule = f"+/- {OWN_MARK_ERROR_FRAMES} frames"
    else:
        rate, rule = f"{timing:g} frames/s", f"+/- {MARK_ERROR_FRAMES} frame"
    st.html(caseview.facts_html([
        ("Claimed speed", f"{check.claim_kmh_low:.1f} to {check.claim_kmh_high:.1f} km/h"),
        ("Distance between the marks", f"{check.distance_m} m, +/- {check.distance_error_m} m"),
        (f"Video: {check.video}", rate), ("Allowed error in each picked frame", rule)]))
    last = len(frames) - 1
    columns = st.columns(2)
    picked = []
    for column, key, label in zip(columns, ("start_frame", "end_frame"), (
            "First frame at the left mark", "First frame at the right mark")):
        with column:
            number = st.slider(label, 0, last, 0, key=key)
            st.image(frames[number], channels="BGR", width="stretch")
            picked.append(number)
    # A verdict is shown only once it is in the custody log.
    picks = (log.case_id, hashlib.sha256(data).hexdigest(), *picked)
    if st.button("Check speed", key="check_speed", type="primary"):
        st.session_state.pop("speed", None)
        result = (check_timed_speed if own else check_speed)(
            *picked, timing, check.distance_m, check.distance_error_m,
            check.claim_kmh_low, check.claim_kmh_high)
        try:
            log.append("analyst", action_text(*picked, result, own), check.video,
                       picks[1])
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("The result could not be recorded in the custody log, "
                     "so it is not shown.")
            st.text(safe(error))
            return
        st.session_state["speed"] = (picks, result)
        st.rerun()  # the step bar above is drawn before this
    recorded = st.session_state.get("speed")
    if recorded is None or recorded[0] != picks:
        st.caption("Pick both frames, then press Check speed. Each result is recorded in the"
                   " custody log.")
        return
    advice = suggest_speed(recorded[1], check)
    with st.container(key="speed_result"):
        st.subheader(recorded[1].verdict)
        st.text(recorded[1].reason)
        if advice:
            st.html(caseview.help_html(advice))
        with st.expander("Details"):
            st.text(f"Frames {picked[0]} and {picked[1]}, recorded in the custody log.")
            if advice:
                st.text(format_suggestions(advice))
                st.caption(" ".join(SPEED_NOTES))


def show_report(conn, log, case_dir, review):
    """Build a report and show it, only while the case is as it was when built."""
    def state():
        return (log.case_id, case_dir, review.custody[-1].entry_hash if review.custody else "",
                tuple(review.problems))

    st.html(caseview.head_html("open", "report", "Report",
                               "A PDF of this case. You see it here first, then you can download"
                               " it."))
    if not (review.imported or review.entered_here or review.problems):
        st.html(caseview.empty_html(
            "open", "report", "There is nothing to report yet.",
            "Record the scene, add an exhibit or import evidence first. The steps above lead there."))
        return
    if review.problems:
        st.caption("The checks failed, so a report built now says so and has no findings.")
    if st.button("Build report", key="build_report", type="primary"):
        st.session_state.pop("report", None)
        try:
            with st.spinner("Checking everything again, then making the PDF"):
                made = build_report(conn, log, case_dir, "analyst")
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("No report was built.")
            st.text(safe(error))
        else:
            review.custody = log.inspect()[0]  # include the REPORT entry
            st.session_state["report"] = (state(), made)
            st.rerun()  # the step bar above is drawn before this
    offered = st.session_state.get("report")
    if offered is None or offered[0] != state():
        st.html(caseview.empty_html(
            "open", "report", "No report is open.",
            "Press Build report. Everything is checked again, then the pages appear here. Each"
            " report is recorded in the custody log."))
        return
    made = offered[1]
    if not made.passed:
        st.warning("CHECKS FAILED: this report has no findings.")
    if not made.recorded:
        st.warning("NOT RECORDED: the custody log is damaged.")
    show_pdf("report", made, file_name(log.case_id, made))


def show_pdf(what, made, name):
    """The pages, then the download of the same bytes above them."""
    with st.container(border=True, key=f"{what}_panel"):
        above = st.container()  # filled only once the pages are shown
        try:
            st.pdf(made.data, height=REPORT_HEIGHT, key=f"{what}_pages",
                   alt=f"Preview of the {what}")
        except StreamlitAPIException as error:
            st.error(f"The {what} cannot be shown, so it is not offered for download.")
            st.text(safe(error))
            return
        above.download_button("Download this PDF", made.data, name,
                              "application/pdf", key=f"download_{what}", on_click="ignore")
        with above.expander("Details"):
            st.caption(f"SHA-256 {made.sha256}. {HASH_COVERS}")


def show_custody(review):
    st.html(caseview.head_html("open", "custody", "Custody log",
                               "Every change to this case, in order. Entries are only ever"
                               " added."))
    show_entries(review.custody, review.zone, bool(review.problems))


def settle(log):
    """Finish or note a save that was cut off, before the log is checked."""
    with st.container(key="settled"):  # always there: see show_notes
        try:
            entry = log.recover()
        except (OSError, mysql.connector.Error) as error:
            st.warning("A save was cut off, and it could not be settled yet.")
            st.text(safe(error))
        else:
            if entry:
                st.warning(interruption(entry))


def show_entries(entries, zone, failed=False):
    """failed: the checks failed, so the entries are only listed as they were read."""
    if not entries:
        st.html(caseview.empty_html("open", "custody", "No entries yet.",
                                    "The first thing you record or import appears here."))
        return
    for entry in entries:
        if about := interruption(entry):
            st.text(f"Entry {entry.sequence}: {about}")
    if failed:
        st.html(caseview.empty_html("held", "failed", "NOT VERIFIED",
                                    "The checks failed, so these entries cannot be relied on."
                                    " They are listed below as they were read."))
    else:
        st.html(caseview.facts_html([
            ("Entries", len(entries)), ("First", local(entries[0].timestamp, zone)),
            ("Latest", local(entries[-1].timestamp, zone)), ("Times shown in", zone)]))
        st.caption(f"The latest {caseview.LATEST}, newest first" if len(entries) > caseview.LATEST
                   else "Newest first")
        st.html(caseview.entries_html(entries, zone))
    with st.expander("Details: every entry with its hashes", expanded=failed):
        st.caption("Append-only and hash-chained: tamper-evident, not tamper-proof.")
        st.dataframe([{
            "#": e.sequence, f"time ({zone})": local(e.timestamp, zone),
            "actor": safe(e.actor),
            "action": safe(e.action), "file": safe(e.file_path or ""),
            "file hash": e.file_hash or "", "entry hash": e.entry_hash}
            for e in entries], hide_index=True)


@st.cache_data(show_spinner=False, max_entries=5)
def preview(_base, folder, name, sha256):
    return _base.preview(name)


def show_sources(base):
    """Approve a new PDF. Nothing is searched until this is done."""
    waiting = base.pending()
    if not waiting:
        st.html(caseview.empty_html(
            "open", "file", "No PDF is waiting for approval.",
            "To add one, put it in the project's docs/sources folder, then reload this page."))
        return
    files = {p.file: p for p in waiting}
    name = st.selectbox("PDF waiting for approval", list(files), format_func=safe,
                        key="kb_file")
    try:
        seen = preview(base, str(base.folder), name, files[name].sha256)
    except (ValueError, OSError) as error:
        st.error("This PDF cannot be used.")
        st.text(safe(error))
        return
    st.subheader("Approve a PDF")
    missing = ", ".join(map(str, seen.without_text)) or "none"
    st.text(f"SHA-256: {seen.sha256}\nPages: {seen.pages}\n"
            f"Pages without text, which cannot be searched: {missing}")
    st.caption("A new version of a document needs the same short name and another version."
               " It then replaces the old one in search; the old one is kept.")
    details = {key: st.text_input(label, key=f"kb_{key}") for key, label in (
        ("document", "Short name (small letters, digits, '-' and '_')"), ("title", "Title"),
        ("source", "Source: who published it, or where it came from"), ("version", "Version"),
        ("date", "Date (YYYY, YYYY-MM or YYYY-MM-DD)"), ("licence", "Licence"))}
    if st.button("Approve this PDF", key="kb_approve", type="primary"):
        try:
            base.approve(name, seen.sha256, "owner", **details)
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("Not approved.")
            st.text(safe(error))
        else:
            st.rerun()


def warn_not_searched(found):
    for document in found.not_searched:
        st.warning("NOT SEARCHED: an approved document failed its check.")
        st.text(safe(f"{document.document}: {document.problem}"))


def show_answer(base, question, found, key="kb_ask"):
    """Ask the local model. An answer is shown only once it is recorded."""
    # It belongs to this question and these documents only.
    state = (question, tuple(d.sha256 for d in base.documents()), len(found.not_searched))
    if st.button("Answer with quotes (local model)", key=key):
        st.session_state.pop("answer", None)
        try:
            with st.spinner("Asking the model on this computer"):
                answer = answers.make_answer(base, ollama.Ollama(), question, found)
            answers.AnswerLog(base.log, answers.KEPT_ANSWERS).record(answer, "analyst")
        except (ollama.Unavailable, ollama.BadReply, TamperError, ValueError, OSError,
                mysql.connector.Error) as error:
            st.error("No answer. The pages found are still shown below.")
            st.text(safe(error))
            return
        st.session_state["answer"] = (state, answer)
    recorded = st.session_state.get("answer")
    if recorded and recorded[0] == state:
        st.html(caseview.answer_html(recorded[1]))
        with st.expander("Details: passages, model and what was left out"):
            st.text(answers.format_answer(recorded[1]))
        st.caption("Each quote was checked word for word against its page. That does not show"
                   " that it answers the question: read the page.")


def show_search(base):
    question = st.text_input("Search the approved sources", key="kb_question")
    st.caption("This matches words, not meaning. Quotes and operators are read as plain words."
               " A match is not an answer: read the page.")
    if not question.strip():
        if not any(d.status == knowledge.CURRENT for d in base.documents()):
            st.html(caseview.empty_html("open", "book", "There is nothing to search yet.",
                                        "Approve a PDF under Sources first."))
        return
    found = base.search(question)
    warn_not_searched(found)
    if not found.results:
        st.text(answers.NOT_FOUND)
        return
    show_answer(base, question, found)
    st.caption("Pages found by the search:")
    for result in found.results:
        st.html(caseview.passage_html(result))


def attempt(done, action, *args, **kwargs):
    """Run a change to the checklist or a scene, then show the new state, or say why it failed."""
    try:
        action(*args, **kwargs)
    except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
        st.error(f"Not {done}.")
        st.text(safe(error))
    else:
        st.rerun()


def show_checklist(book):
    state = book.read()
    for problem in state.problems:
        st.warning("A checklist record failed its check.")
        st.text(safe(problem))
    st.caption(INCOMPLETE)
    if not any(i.verified for i in state.items):
        st.html(caseview.empty_html("scene", "scene", f"{NONE_VERIFIED}.",
                                    f"{NOT_NOTHING} Add an item below, then confirm it against"
                                    " its page."))
    if state.items:
        st.html(caseview.checklist_html(state.items))
    with st.expander("Details: the verified items as text"):
        st.text(format_checklist(state.items))
    documents = {d.document: d for d in book.base.documents()
                 if d.status == knowledge.CURRENT and not d.problem}
    waiting = {i.id: i for i in state.items if not i.verified}
    if waiting:
        with st.container(key="confirm_form"):
            show_confirm(book, waiting, documents)
        with st.expander("Details: unverified items"):
            st.dataframe([{"item": safe(i.text), "why": safe(i.why),
                           "case type": safe(i.case_type), "device type": safe(i.device_type),
                           "document": i.document, "page": i.page, "added by": safe(i.added_by),
                           "added (UTC)": local(i.added_at)} for i in waiting.values()],
                         hide_index=True)
    with st.expander("Add an item", expanded=not state.items):
        show_add(book, documents)
    if state.items:
        with st.expander("Withdraw an item"):
            st.caption("It leaves the list. Its records stay in the log.")
            texts = {i.id: i.text for i in state.items}
            chosen = st.selectbox("Item to withdraw", list(texts), key="withdraw_item",
                                  format_func=lambda k: safe(texts[k]))
            name = st.text_input("Withdrawn by (your name)", key="withdraw_by")
            if st.button("Withdraw", key="item_withdraw"):
                attempt("withdrawn", book.withdraw, chosen, name)


def show_confirm(book, waiting, documents):
    st.subheader("Confirm an item against the page")
    chosen = st.selectbox("Item to check", list(waiting), key="confirm_item",
                          format_func=lambda k: safe(waiting[k].text))
    item, document = waiting[chosen], documents.get(waiting[chosen].document)
    if document is None:
        st.text("Its document failed its check, so it cannot be confirmed.")
        return
    # New keys for each version, so the fields start from what was last recorded.
    key = f"{item.id}_{document.sha256[:8]}"
    page = st.number_input("Page, counted from the start of the PDF", 1, document.pages,
                           min(item.page, document.pages), key=f"confirm_page_{key}")
    quote = st.text_area("Quote", item.quote, key=f"confirm_quote_{key}")
    problem = (type_problem(item.case_type, item.device_type)
               or book.quote_problem(document, page, quote))
    words, source = st.columns(2)
    with words:
        st.caption("The item, in its author's own words")
        st.text(safe(item.text))
    with source:
        st.caption("The quote and its page")
        st.text(safe(f"{document.title}, version {document.version}, page {page}") + "\n\n"
                + "\n".join(safe(line) for line in quote.splitlines()))
    st.caption("The whole page, as extracted. Check the PDF itself too.")
    st.text("\n".join(safe(line) for line in book.page_text(document, page).splitlines()))
    if problem:
        st.warning("This item cannot be confirmed.")
        st.text(safe(problem))
        return
    st.text("CaseLens found the quote on this page. Whether the item says the same as the page"
            " is for you to judge.")
    name = st.text_input("Confirmed by (your name)", key="confirm_by")
    if st.button("I checked this item against the page: confirm", key="item_confirm"):
        attempt("confirmed", book.confirm, item.id, page, quote, document.sha256, name)


def show_add(book, documents):
    if not documents:
        st.text("Approve a document first.")
        return
    document = st.selectbox("Document", list(documents), key="item_document")
    page = st.number_input("Page, counted from the start of the PDF", 1,
                           documents[document].pages, 1, key=f"item_page_{document}")
    quote = st.text_area("Quote from that page, word for word, 8 words or more",
                         key="item_quote")
    text = st.text_input("The item, in your own words", key="item_text")
    st.caption("Case type and device type are for the scene screen. 'any' is for an item that"
               " always applies.")
    case_type = st.selectbox("Case type", (*CASE_TYPES, ANY), index=None, key="item_case_type")
    device_type = st.selectbox("Device type", (*DEVICE_TYPES, ANY), index=None,
                               key="item_device_type")
    name = st.text_input("Added by (your name)", key="item_by")
    if st.button("Add as unverified", key="item_add"):
        attempt("added", book.add, text=text, document=document, page=page, quote=quote,
                case_type=case_type or "", device_type=device_type or "", actor=name)


def knowledge_base(log_conn):
    return knowledge.KnowledgeBase(
        CustodyLog(log_conn, knowledge.KNOWLEDGE_LOG, importer.ANCHOR_DIR), knowledge.SOURCES)


def show_table(table):
    columns, rows = table
    st.dataframe([{c: safe(v) for c, v in zip(columns, row)} for row in rows], hide_index=True)


def pick_devices(key, start):
    """Device types and how many of each. start: what is already recorded."""
    kinds = st.multiselect("Devices at the scene", DEVICE_TYPES, list(start), key=f"{key}_devices")
    return {kind: st.number_input(f"How many: {kind}", 1, scene.MAX_DEVICES, start.get(kind, 1),
                                  key=f"{key}_count_{kind}") for kind in kinds}


def made_up(review, things):
    """The word is never used for an own experiment, which is not simulated."""
    return "" if review.data_label == OWN_EXPERIMENT else f" Simulated {things} only."


def show_scene(log, review):
    st.html(caseview.head_html("scene", "scene", "Scene",
                               "What to look for at the scene, and what was done about each"
                               " item." + made_up(review, "scenes")))
    if review.problems and not review.empty:
        st.html(caseview.withheld_html())
        return
    if review.data_label == OWN_EXPERIMENT:
        st.html(caseview.empty_html(
            "scene", "scene", "This case has no scene record.",
            "An own experiment holds only a speed clip. Go to the speed check."))
        return
    try:
        checklist = Checklist(knowledge_base(log.conn), answers.KEPT_ANSWERS).read()
    except TamperError as error:
        st.error("The knowledge base log failed its check, so no checklist item can be used.")
        st.text(safe(error))
        items = []
    else:
        items = checklist.items
        if checklist.problems:
            st.warning("A checklist record failed its check, so an item may be missing.")
            st.text("\n".join(safe(p) for p in checklist.problems))
    book, state = scene.Scene(log), review.scene
    if state is None:
        with st.container(key="scene_form"):
            st.subheader("Start a scene record")
            st.caption("Evidence can be imported into the same case later.")
            left, right = st.columns(2)
            name = left.text_input("Officer (your name)", key="scene_by")
            case_type = right.selectbox("Case type", CASE_TYPES, index=None, key="scene_case_type")
            devices = pick_devices("scene", {})
            simulated = st.checkbox("This is a made-up, simulated scene", key="scene_simulated")
            if st.button("Start and record the list of items", key="scene_start", type="primary"):
                attempt("started", book.start, review, case_type, devices, name, simulated, items)
        return
    latest = state.lists[-1]
    st.html(caseview.facts_html([
        ("Case type", latest.case_type),
        ("Devices", ", ".join(f"{kind} {n}" for kind, n in latest.devices.items()) or "none"),
        ("Started by", state.lists[0].actor)], "scene"))
    st.text(scene.count_unmarked(state))
    st.caption(f"{INCOMPLETE} {scene.ENTRY_TIMES}")
    if scene.outdated(state, items):
        st.warning("The checklist has changed since this list was recorded. Items that are no"
                   " longer verified as listed cannot be marked. Update the list below.")
    if state.rows:
        st.html(caseview.scene_html(state.rows))
    else:
        st.html(caseview.empty_html(
            "scene", "scene", f"{NONE_VERIFIED}.",
            f"{NOT_NOTHING} Confirm items in the knowledge base, then update the list here."))
    name = st.text_input("Officer (your name)", key="scene_by")
    with st.container(key="scene_mark_form"):
        show_mark(book, state, items, name)
    with st.expander("Add or withdraw a staged photo"):
        show_photos(book, state, name)
    with st.expander("Update the list"):
        st.caption("This records the list again with the items verified now. Devices can be added,"
                   " not removed. Earlier marks stay.")
        case_type = st.selectbox("Case type", CASE_TYPES, CASE_TYPES.index(latest.case_type),
                                 key=f"scene_new_type_{latest.sequence}")
        devices = pick_devices(f"scene_new_{latest.sequence}", latest.devices)
        if st.button("Update and record the list", key="scene_update"):
            attempt("updated", book.update, case_type, devices, name, items)
    with st.expander("Details: every entry, corrections included"):
        for title, table in (("Items", scene.item_table(state)),
                             ("Lists", scene.list_table(state)),
                             ("Every mark, corrections included", scene.mark_table(state)),
                             ("Photos (staged)", scene.photo_table(state))):
            if table[1]:
                st.caption(title)
                show_table(table)


def as_text(value):
    """Typed text for a place that reads Markdown, such as a button."""
    return re.sub(r"([^\w\s])", r"\\\1", safe(value))


def group(title):
    box = st.container(border=True)
    box.markdown(f"**{title}**")
    return box


def beside(key, value):
    """The error about a field, until the field is changed.

    Its place is kept when there is none. Otherwise everything below would move, and the
    browser would close the open form.
    """
    place = st.empty()
    wrong = st.session_state.get("field_errors", {}).get(key)
    if wrong and wrong[0] == value:
        place.html(exhibitview.error_html(wrong[1]))
    return value


def save(form, done, needed, book, action, *args, note="exhibit_saved"):
    """Run a change to an exhibit. Say what was saved, or put each error beside its field.

    needed: (field, its key, its label, its value, whether it must be filled in)
    note: where the confirmation is kept for the screen that shows it
    """
    keys = {field: (key, label, value) for field, key, label, value, _ in needed}
    wrong = {key: (value, "Give a date and time, or say that it is not known." if field == "at"
                   else "Tick this to confirm." if field == "simulated"
                   else "Fill in this field.")
             for field, key, _, value, must in needed
             if must and (value in ("", False, []) or isinstance(value, str) and not value.strip())}
    names = [label for _, key, label, _, _ in needed if key in wrong]
    message = f"Fill in: {', '.join(names)}." if names else ""
    if not wrong:
        try:
            action(*args)
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            message = str(error)
            field = exhibitview.field_of(message)
            if field in keys:
                key, _, value = keys[field]
                wrong[key] = (value, message)
        else:
            number = len(book.log.inspect()[0])
            text = f"{done}. Saved as custody log entry {number}."
            st.session_state[note] = text
            st.session_state["form_error"] = None
            st.session_state["field_errors"] = {}
            if done == "Exhibit added":
                st.session_state["exhibit_open"] = number
            st.rerun()
    st.session_state["field_errors"] = wrong
    st.session_state["form_error"] = (form, message)
    st.rerun()


def form_end(form, not_done):
    """Under a form's button: why it was refused."""
    last = st.session_state.get("form_error")
    if last and last[0] == form:
        st.error(f"{not_done}. Nothing was saved.")
        st.text(safe(last[1]))


def confirm_fields(key, exhibit, event, holders):
    """Who confirmed a handover, and when: (name, time, why), and what save() needs."""
    before = exhibit.confirmation(event)
    people = [h.name for h in holders if h.kind == exhibits.PERSON]
    own = [n for n in people if exhibits.same_name(n, event.receiver)]
    who = pick("Confirmed by *", (own or people) + ([TAKE_BACK] if before else []),
               f"{key}_by")
    needed = [("by_receiver", f"{key}_by", "Confirmed by", who, True)]
    at, why = None, ""
    if who != TAKE_BACK:
        at = typed_time(key, "Time of the confirmation", exhibit.zone)
        needed.append(("at", f"{key}_at", "Time of the confirmation", at, True))
    if before:
        why = typed("Why this is corrected *", f"{key}_why")
        needed.append(("why", f"{key}_why", "Why this is corrected", why, True))
    return ("" if who == TAKE_BACK else who, at, why), needed


def typed_time(key, label, zone, start=None, known=True):
    """The time as text, None if it is said to be not known, or "" if nothing was given."""
    unknown = st.checkbox("The time is not known", not known, key=f"{key}_unknown")
    if unknown:
        return None
    if start:
        start = start.astimezone(ZoneInfo(zone)).replace(tzinfo=None)
    value = st.datetime_input(f"{label} ({zone}) *", start, key=f"{key}_at", step=60,
                              format="YYYY-MM-DD")
    return beside(f"{key}_at", value.strftime(exhibits.TIME) if value else "")


TAKE_BACK = "Nobody: the confirmation was entered in error"


def typed(label, key, start="", **options):
    return beside(key, st.text_input(label, start, key=key, **options))


def ticked(label, key):
    return beside(key, st.checkbox(f"{label} *", key=key))


def pick(label, options, key, start=None):
    options = list(options)
    return beside(key, st.selectbox(label, options, options.index(start) if start else None,
                                    key=key) or "")


def choose(label, names, key, start=0):
    """One of {value: name}. Nothing is chosen at first if start is None."""
    return beside(key, st.selectbox(label, list(names), start, key=key, format_func=names.get))


def pick_holder(label, holders, key, start=None, kinds=(exhibits.PERSON, exhibits.PLACE)):
    """A registered name, or "". An older typed name that is not registered is not offered."""
    names = [h.name for h in holders if h.kind in kinds]
    start = next((n for n in names if start and exhibits.same_name(n, start)), None)
    return pick(label, names, key, start)


def exhibit_fields(key, holders, known, old=None):
    """The details of an exhibit, which are also its collected event, and what save() needs."""
    start = old.details if old else {}
    first = next(e for e in old.current() if e.kind == exhibits.COLLECTED) if old else None
    left, middle, right = st.columns(3)
    with left, group("What it is"):
        number = typed("Exhibit number *", f"{key}_number", start.get("number", ""))
        kind = pick("Type *", exhibits.TYPES, f"{key}_type", start.get("type"))
        description = typed("Description *", f"{key}_description", start.get("description", ""))
        above = {e.number: i for i, e in known.items() if not old or i != old.id}
        taken_from = pick("Taken from this exhibit, if any", above, f"{key}_taken_from",
                          next((n for n, i in above.items() if i == start.get("taken_from")), None))
    with middle, group("Collection"):
        place = typed("Where it was collected *", f"{key}_place", start.get("place", ""))
        by = pick_holder("Collected by *", holders, f"{key}_collected_by",
                         start.get("collected_by"), (exhibits.PERSON,))
        zone = old.zone if old else st.selectbox(
            "Time zone for this exhibit's times", exhibits.ZONES, key=f"{key}_zone")
        at = typed_time(key, "Time collected", zone, first and first.at,
                        not (first and first.at is None))
    with right, group("Packaging and seal"):
        packaging = typed("Packaging *", f"{key}_packaging", start.get("packaging", ""))
        seal = typed("Seal number", f"{key}_seal", start.get("seal", ""),
                     help="Leave it empty if the exhibit was not sealed yet.")
    needed = [("number", f"{key}_number", "Exhibit number", number, True),
              ("type", f"{key}_type", "Type", kind, True),
              ("description", f"{key}_description", "Description", description, True),
              ("place", f"{key}_place", "Where it was collected", place, True),
              ("collected_by", f"{key}_collected_by", "Collected by", by, True),
              ("at", f"{key}_at", "Time collected", at, True),
              ("packaging", f"{key}_packaging", "Packaging", packaging, True),
              ("taken_from", f"{key}_taken_from", "Taken from", taken_from, False),
              ("seal", f"{key}_seal", "Seal number", seal, False)]
    return dict(taken_from=above.get(taken_from), number=number, type=kind,
                description=description, place=place, collected=at, collected_by=by, packaging=packaging, seal=seal, zone=zone), needed


def event_fields(key, exhibit, holders, old=None):
    """The fields of one event, and what save() needs. old: the event being corrected."""
    zone = exhibit.zone
    kinds = (*exhibits.KINDS, *([exhibits.HELD] if exhibit.dna else []),
             *([exhibits.MISTAKE] if old else []))
    kind = pick("Event *", kinds, f"{key}_kind", old and old.kind)
    if not kind or kind == exhibits.MISTAKE:
        return dict(kind=kind) if kind else None, []
    moves = kind in exhibits.TRANSFERS
    left, middle, right = st.columns(3)
    with left, group("When"):
        at = typed_time(key, "Time of the event", zone, old and old.at,
                        not (old and old.at is None))
        at_lab = kind == exhibits.RECEIVED and st.checkbox(
            "This is the arrival at the FSL (forensic science laboratory)", bool(old and old.at_lab), key=f"{key}_lab")
    with middle, group("Who"):
        giver = pick_holder("From *" if moves else "Who had it *", holders, f"{key}_giver",
                            old and old.giver)
        receiver = pick_holder("To *", holders, f"{key}_receiver",
                               old and old.receiver) if moves else ""
        carrier = ""
        if kind == exhibits.HANDED_OVER:
            people = [h.name for h in holders if h.kind == exhibits.PERSON]
            before = old.carrier if old else ""
            carrier = beside(f"{key}_carrier", st.selectbox(
                "Carrier, if somebody else takes it there", ["", *people],
                people.index(before) + 1 if before in people else 0, key=f"{key}_carrier",
                format_func=lambda n: n or "No carrier named"))
    with right, group("Seal and reason"):
        seal = typed("Seal number", f"{key}_seal", old.seal if old else "",
                     help="Leave it empty if none was recorded. That is then flagged.")
        must = kind in exhibits.NEED_REASON
        reason = typed("Reason" + (" *" if must else ""), f"{key}_reason",
                       old.reason if old else "")
        permission = ""
        if kind in exhibits.PERMITTED and (exhibit.held or old and old.permission):
            permission = typed("Court permission reference", f"{key}_permission",
                               old.permission if old else "",
                               help="Needed after the exhibit was marked as held. Leave it empty if"
                                    " there is none. That is then flagged.")
    needed = [("at", f"{key}_at", "Time of the event", at, True),
              ("giver", f"{key}_giver", "From" if moves else "Who had it", giver, True),
              ("receiver", f"{key}_receiver", "To", receiver, moves),
              ("carrier", f"{key}_carrier", "Carrier", carrier, False),
              ("seal", f"{key}_seal", "Seal number", seal, False),
              ("reason", f"{key}_reason", "Reason", reason, must),
              ("permission", f"{key}_permission", "Court permission reference", permission, False)]
    return dict(kind=kind, at=at, giver=giver, receiver=receiver, seal=seal, reason=reason,
                at_lab=at_lab, carrier=carrier, permission=permission), needed


def remember(key, value):
    """For a button: set before the page is drawn, so it is drawn once and not twice."""
    st.session_state[key] = value


def by_whom(name):
    return ("by", "exhibit_by", "Your name", name, True)


def show_flags(book, exhibit, name):
    st.subheader("Flags")
    flags = custodychecks.check(exhibit)
    if not flags:
        st.write("No flags. The recorded entries agree with each other. That does not show that"
                 " they are true or that nothing is missing.")
    else:
        st.caption(custodychecks.MEANING)
    for number, flag in enumerate(flags):
        with st.container(border=True):
            st.html(exhibitview.flag_html(exhibit, flag, number + 1))
            this = (exhibit.id, exhibit.seen, number)  # closed again after each entry
            if st.session_state.get("explaining") != this:
                st.button("Record an explanation", key=f"explain_open_{number}",
                          on_click=remember, args=("explaining", this))
                continue
            key = f"explain_{exhibit.id}_{exhibit.seen}_{number}_text"
            text = beside(key, st.text_area(
                "Explanation *", key=key, help="It is kept with your name and the time. The flag"
                                               " stays, and still counts."))
            needed, diary = [("text", key, "Explanation", text, True), by_whom(name)], ""
            if flag.kind == custodychecks.DNA_LATE:
                diary_key = key.removesuffix("text") + "diary"
                diary = typed("Case diary reference", diary_key)
                st.caption(f"{custodychecks.NOT_THE_DIARY} Give the reference of the diary entry that"
                           " holds the reason, or leave it empty if there is none.")
                needed.append(("diary", diary_key, "Case diary reference", diary, False))
            if st.button("Save this explanation", key=f"explain_{number}", type="primary"):
                save(key, "Explanation recorded", needed,
                     book, book.explain, exhibit.id, flag, text, name, exhibit.seen, diary)
            form_end(key, "Not recorded")
    st.caption(custodychecks.late_note(exhibit))
    st.html(exhibitview.notes_html(custodychecks.court_notes(exhibit)) or "<p></p>")


def show_details(exhibit, entries):
    """Every entry with its hashes. entries: the custody log by entry number."""
    zone = exhibit.zone
    rows = [{
        "entry": e.sequence, "event": e.kind + (" at the FSL" if e.at_lab else ""),
        f"time ({zone})": local(e.at, zone).removesuffix(":00"),  # typed to the minute
        "from": safe(e.name_of("giver")), "to": safe(e.name_of("receiver")),
        "carrier": safe(e.name_of("carrier")), "seal": safe(e.seal),
        "reason": safe(e.reason) + (f" (court permission reference: {safe(e.permission)})"
                                    if e.permission else ""), "correction": safe(exhibit.standing(e)), "entered by": safe(e.actor),
        "entered (UTC)": local(e.entered)} for e in exhibit.events]
    flags = custodychecks.check(exhibit)
    for e in exhibit.explanations:
        about = (f"about the flag '{e.kind}' on entr{'y' if len(e.events) == 1 else 'ies'} "
                 + ", ".join(map(str, e.events)))
        if not any(e in exhibit.explained(f) for f in flags):
            about += "; the record has changed since, and that flag is no longer shown"
        rows.append({**dict.fromkeys(rows[0], ""), "entry": e.sequence, "event": "explanation",
                     "reason": safe(e.text) + (f" (case diary reference: {safe(e.diary)})"
                                               if e.diary else ""), "correction": about, "entered by": safe(e.actor),
                     "entered (UTC)": local(e.entered)})
    for c in exhibit.confirmations:
        about = f"about handover entry {c.handover}" + (
            f"; corrects entry {c.corrects}: {c.why}" if c.corrects else "")
        rows.append({**dict.fromkeys(rows[0], ""), "entry": c.sequence,
                     "event": "receiver confirmation" if c.by else "confirmation taken back",
                     f"time ({zone})": local(c.at, zone).removesuffix(":00") if c.by else "",
                     "from": safe(c.name), "correction": safe(about), "entered by": safe(c.actor),
                     "entered (UTC)": local(c.entered)})
    for m in exhibit.marks:
        rows.append({**dict.fromkeys(rows[0], ""), "entry": m.sequence,
                     "event": "marked for DNA examination" if m.on else "DNA mark taken back",
                     "reason": safe(m.why), "entered by": safe(m.actor),
                     "entered (UTC)": local(m.entered)})
    for row in rows:
        entry = entries[row["entry"]]
        row.update({"file SHA-256": entry.file_hash, "entry SHA-256": entry.entry_hash})
    st.dataframe(sorted(rows, key=lambda r: r["entry"]), hide_index=True, column_config={
        "reason": st.column_config.TextColumn(width="medium"),
        "correction": st.column_config.TextColumn(width="medium")})
    st.caption("In the order entered. Nothing is ever edited or removed. The checks use the times"
               " and leave out entries that were corrected.")


def show_exhibit(book, exhibit, known, holders, name, entries):
    st.header(as_text(exhibit.number))
    st.html(exhibitview.facts_html(exhibit))
    chain, flags = st.columns([3, 2], gap="large")
    with chain:
        st.subheader("Custody chain")
        st.html(exhibitview.chain_html(exhibit))
        st.caption("Drawn from the entries that count now. A dashed box is time or a handover that"
                   " the record does not account for.")
    with flags:
        show_flags(book, exhibit, name)
    # New keys after each entry, so nothing is carried over into the next one.
    key = f"{exhibit.id}_{exhibit.seen}"
    with st.expander("Record an event"):
        event, needed = event_fields(f"event_{key}", exhibit, holders)
        if event:
            if st.button("Record this event", key="exhibit_record", type="primary"):
                save(f"event_{key}", "Event recorded", [*needed, by_whom(name)], book,
                     book.record, exhibit.id, event, name, exhibit.seen)
            form_end(f"event_{key}", "Not recorded")
    handovers = {e.sequence: e for e in exhibit.handovers()}
    if handovers:
        with st.expander("Confirm a handover"):
            st.caption(custodychecks.CONFIRMATION)
            chosen = st.selectbox("Handover", list(handovers), index=None, key="confirm_which",
                                  format_func=lambda n: f"entry {n}: from {safe(handovers[n].giver)}"
                                                        f" to {safe(handovers[n].receiver)}")
            if chosen:
                form = f"confirm_{key}_{chosen}"
                given, needed = confirm_fields(form, exhibit, handovers[chosen], holders)
                if st.button("Record this confirmation", key="exhibit_confirm", type="primary"):
                    save(form, "Confirmation recorded", [*needed, by_whom(name)], book,
                         book.confirm, exhibit.id, chosen, *given[:2], name, exhibit.seen, given[2])
                form_end(form, "Not recorded")
    with st.expander("Correct an entry"):
        st.caption("The first entry stays. The correction is a new one that replaces it in the"
                   " checks.")
        current = {e.sequence: e for e in exhibit.current()}
        chosen = st.selectbox("Entry to correct", list(current), index=None, key="correct_which",
                              format_func=lambda n: f"entry {n}: {current[n].kind}")
        if chosen:
            old, form = current[chosen], f"fix_{key}_{chosen}"
            first = old.kind == exhibits.COLLECTED
            fields, needed = (exhibit_fields(form, holders, known, exhibit) if first
                              else event_fields(form, exhibit, holders, old))
            why_key = f"correct_why_{key}_{chosen}"
            why = typed("Why this is corrected *", why_key)
            needed += [("why", why_key, "Why this is corrected", why, True), by_whom(name)]
            if fields and st.button("Record this correction", key="exhibit_correct",
                                    type="primary"):
                if first:
                    save(form, "Correction recorded", needed, book, book.correct, exhibit.id,
                         fields, name, why, exhibit.seen)
                else:
                    save(form, "Correction recorded", needed, book, book.record, exhibit.id,
                         fields, name, exhibit.seen, chosen, why)
            form_end(form, "Not recorded")
    with st.expander("DNA examination"):
        st.caption("Nothing is marked by default, not even a blood swab. A marked exhibit is checked"
                   f" for more than 48 hours from collection to the FSL ({custodychecks.JUDGMENT},"
                   f" paragraph 44). It can also be marked as {exhibits.HELD}, under Record an event."
                   f" {custodychecks.NOT_COMPLIANCE}")
        form = f"mark_{key}_reason"
        why = typed("Why the mark is taken back *" if exhibit.dna else "Why it is marked *", form)
        if st.button("Take back the mark" if exhibit.dna else "Mark for DNA examination",
                     key="exhibit_mark", type="primary"):
            save(form, "Mark taken back" if exhibit.dna else "Marked for DNA examination",
                 [("mark", form, "Why", why, True), by_whom(name)], book, book.mark_dna,
                 exhibit.id, not exhibit.dna, why, name, exhibit.seen)
        form_end(form, "Not recorded")
    with st.expander("Set a limit"):
        of = st.radio("Limit for", (exhibits.LAB_LIMIT, exhibits.TRANSIT_LIMIT), key="limit_of",
                      format_func={
                          exhibits.LAB_LIMIT: "Lab: from collection to arrival at the FSL",
                          exhibits.TRANSIT_LIMIT: "Transit: from handover to receipt, when a"
                                                  " carrier is named"}.get)
        st.caption("CaseLens does not suggest a limit. Leave the hours empty to stop checking.")
        form, why_key = f"limit_hours_{of}_{key}", f"limit_reason_{of}_{key}"
        hours = beside(form, st.number_input("Limit in hours", 0.0, None, None, key=form))
        reason = typed("Reason for this limit *", why_key)
        if st.button("Record this limit", key="exhibit_limit", type="primary"):
            save(form, "Limit recorded", [
                ("hours", form, "Limit in hours", hours, False),
                ("reason", why_key, "Reason for this limit", reason, True), by_whom(name)],
                book, book.set_limit, exhibit.id, hours, name, reason, exhibit.seen, of)
        form_end(form, "Not recorded")
    with st.expander("Details: every entry, with its hashes"):
        show_details(exhibit, entries)


def show_register(book, review, holders, name):
    with st.expander("Registered people and places", expanded=not holders):
        if holders:
            st.dataframe([{"name": safe(h.name), "kind": h.kind} for h in holders],
                         hide_index=True)
        st.caption("Who can hold an exhibit in this case. Made-up names only.")
        key = f"holder_{len(holders)}"
        new = typed("Name *", f"{key}_name")
        kind = beside(f"{key}_kind", st.radio(
            "Kind *", (exhibits.PERSON, exhibits.PLACE), index=None, key=f"{key}_kind",
            horizontal=True) or "")
        simulated = ticked("This name is made up", f"{key}_simulated")
        if st.button("Register", key="holder_add", type="primary"):
            save(key, "Name registered", [
                ("name", f"{key}_name", "Name", new, True),
                ("kind", f"{key}_kind", "Kind", kind, True),
                ("simulated", f"{key}_simulated", "This name is made up", simulated, True),
                by_whom(name)], book, book.register, review, new, kind, name, simulated)
        form_end(key, "Not registered")
    if holders:
        show_retire(book, review.exhibits, name)


def show_retire(book, state, name):
    with st.expander("Retire or replace a name"):
        st.caption("For a mistyped name, give the right one: it is then used everywhere, and the"
                   " history shows both. Leave the new name empty to stop offering a name that no"
                   " entry uses. This does not make two registered holders one.")
        # New keys after each one, so nothing is carried over into the next.
        key = f"retire_{len(state.retired)}"
        old = pick("Name to retire *", [h.name for h in state.holders], f"{key}_name")
        new = typed("New name", f"{key}_replacement")
        why = typed("Why this name is retired *", f"{key}_why")
        simulated = beside(f"{key}_simulated", st.checkbox("The new name is made up",
                                                           key=f"{key}_simulated"))
        if st.button("Retire this name", key="holder_retire", type="primary"):
            save(key, "Name retired", [
                ("old", f"{key}_name", "Name to retire", old, True),
                ("replacement", f"{key}_replacement", "New name", new, False),
                ("why", f"{key}_why", "Why this name is retired", why, True),
                ("simulated", f"{key}_simulated", "The new name is made up", simulated,
                 bool(new.strip())),
                by_whom(name)], book, book.retire, old, new, name, why, simulated)
        form_end(key, "Not retired")
        if state.retired:
            st.dataframe([{
                "entry": r.sequence, "retired name": safe(r.name),
                "replaced with": safe(r.replacement), "why": safe(r.why),
                "entered by": safe(r.actor), "entered (UTC)": local(r.entered)}
                for r in state.retired], hide_index=True)


def show_cards(known):
    """One card per exhibit. Return the one that is open."""
    opened = st.session_state.get("exhibit_open")
    if opened not in known:
        opened = next(iter(known))
    cards = list(known.values())
    for start in range(0, len(cards), 3):
        for column, exhibit in zip(st.columns(3), cards[start:start + 3]):
            with column.container(border=True):
                st.html(exhibitview.card_html(exhibit))
                here = exhibit.id == opened
                number = as_text(exhibit.number)
                st.button(f"{number} is shown below" if here else f"Open {number}",
                          key=f"card_{exhibit.id}", disabled=here,
                          on_click=remember, args=("exhibit_open", exhibit.id))
    return known[opened]


def show_exhibits(log, review):
    st.html(caseview.head_html("exhibits", "exhibits", "Exhibits",
                               "Who had each exhibit, when, and what the record leaves open."
                               + made_up(review, "exhibits")))
    if review.problems and not review.empty:
        st.html(caseview.withheld_html())
        return
    if review.data_label == OWN_EXPERIMENT:
        st.html(caseview.empty_html(
            "exhibits", "exhibits", "This case has no exhibits.",
            "An own experiment holds only a speed clip. Go to the speed check."))
        return
    book = exhibits.Exhibits(log)
    known = {e.id: e for e in review.exhibits.exhibits} if review.exhibits else {}
    holders = review.exhibits.holders if review.exhibits else []
    saved = st.session_state.pop("exhibit_saved", None)
    place = st.empty()  # kept, so that nothing below it moves
    if saved:
        place.success(saved)  # fixed words and a number
        st.toast(saved)  # also in view from further down the page
    st.caption("Entries are what somebody typed. Nobody's identity is checked. Fields marked *"
               " are needed.")
    name = typed("Your name, recorded with each entry *", "exhibit_by")
    if known:
        show_exhibit(book, show_cards(known), known, holders, name,
                     {e.sequence: e for e in review.custody})
    elif holders:
        st.html(caseview.empty_html("exhibits", "exhibits", "No exhibits yet.",
                                    "Add the first one in the form below."))
    else:
        st.html(caseview.empty_html(
            "exhibits", "exhibits", "No exhibits yet.",
            "Register who can hold them first, in the form below. Start with the person who"
            " collected the first one."))
    if any(h.kind == exhibits.PERSON for h in holders):
        with st.expander("Add an exhibit", expanded=not known):
            key = f"add_{len(known)}"
            details, needed = exhibit_fields(key, holders, known)
            simulated = ticked("This is a made-up, simulated exhibit", f"{key}_simulated")
            if st.button("Add this exhibit", key="exhibit_add", type="primary"):
                save(key, "Exhibit added", [
                    *needed, ("simulated", f"{key}_simulated", "This is a made-up exhibit",
                              simulated, True), by_whom(name)],
                    book, book.add, review, details, name, simulated)
            form_end(key, "Not added")
    show_register(book, review, holders, name)


def question_fields(key, known, old=None):
    """What was asked, and about which exhibits: the data, and what save() needs."""
    start = old.data if old else {"text": "", "exhibits": []}
    text = beside(f"{key}_question", st.text_area("Question to the lab *", start["text"],
                                                  key=f"{key}_question"))
    about = beside(f"{key}_exhibits", st.multiselect(
        "Exhibits it is about", list(known), start["exhibits"], key=f"{key}_exhibits",
        format_func=lambda i: safe(known[i].number),
        help="You can leave this empty and add the exhibits later with a correction."))
    return {"text": text, "exhibits": about}, [
        ("question", f"{key}_question", "Question to the lab", text, True),
        ("exhibits", f"{key}_exhibits", "Exhibits it is about", about, False)]


def lab_time(key, label, old):
    zone = old.data["zone"] if old else st.selectbox("Time zone", exhibits.ZONES,
                                                     key=f"{key}_zone")
    at = typed_time(key, label, zone, old and old.at, not (old and old.at is None))
    return at, zone, ("at", f"{key}_at", label, at, True)


def submission_fields(key, known, old=None):
    start = old.data if old else {}
    left, right = st.columns(2)
    with left, group("What was submitted, and when"):
        sent = beside(f"{key}_exhibits", st.multiselect(
            "Exhibits *", list(known), start.get("exhibits", []), key=f"{key}_exhibits",
            format_func=lambda i: safe(known[i].number)))
        at, zone, time_needed = lab_time(key, "Time of the submission", old)
        enclosures = st.multiselect("Enclosures that are attached", lab.ENCLOSURES,
                                    start.get("enclosures", []), key=f"{key}_enclosures")
    with right, group("For the letter"):
        st.caption("Made-up names and references only. What you leave empty reads \"not recorded\".")
        given = {name: typed(label, f"{key}_{name}", start.get(name, ""))
                 for name, label in lab.LETTER_FIELDS.items()}
    return {**given, "exhibits": sent, "at": at, "zone": zone, "enclosures": enclosures}, [
        ("exhibits", f"{key}_exhibits", "Exhibits", sent, True), time_needed]


def decision_fields(key, known, holders, old=None):
    start = old.data if old else {}
    choices = (lab.ACCEPTED, lab.SENT_BACK)
    left, right = st.columns(2)
    with left, group("What the desk decided"):
        names = {known[i].number: i for i in known}
        first = next((n for n, i in names.items() if i == start.get("exhibit")), None)
        number = pick("Exhibit *", names, f"{key}_exhibit", first)
        choice = beside(f"{key}_choice", st.radio(
            "Decision *", choices, choices.index(start["choice"]) if old else None,
            key=f"{key}_choice", format_func=str.capitalize) or "")
        reason = typed("Reason" + (" *" if choice == lab.SENT_BACK else ""), f"{key}_reason",
                       start.get("reason", ""))
    with right, group("Who and when"):
        by = pick_holder("Decided by *", holders, f"{key}_decider", start.get("by"),
                         (exhibits.PERSON,))
        at, zone, time_needed = lab_time(key, "Time of the decision", old)
    return {"exhibit": names.get(number), "choice": choice, "by": by, "at": at, "zone": zone,
            "reason": reason}, [
        ("exhibit", f"{key}_exhibit", "Exhibit", number, True),
        ("choice", f"{key}_choice", "Decision", choice, True),
        ("decider", f"{key}_decider", "Decided by", by, True), time_needed,
        ("reason", f"{key}_reason", "Reason", reason, choice == lab.SENT_BACK)]


def work_fields(kind, key, known, holders, old=None, state=None):
    """An assignment, a note or a result: which exhibit, who, when and what was typed."""
    start = old.data if old else {}
    who = "Assigned to" if kind == lab.ASSIGNMENT else "Examined by"
    names = {known[i].number: i for i in known}
    first = next((n for n, i in names.items() if i == start.get("exhibit")), None)
    left, right = st.columns(2)
    with left:
        number = pick("Exhibit *", names, f"{key}_exhibit", first)
        by = pick_holder(f"{who} *", holders, f"{key}_decider", start.get("by"),
                         (exhibits.PERSON,))
    with right:
        at, zone, time_needed = lab_time(key, "Time", old)
    data = {"exhibit": names.get(number), "by": by, "at": at, "zone": zone}
    needed = [("exhibit", f"{key}_exhibit", "Exhibit", number, True),
              ("decider", f"{key}_decider", who, by, True), time_needed]
    if kind == lab.ASSIGNMENT:
        return data, needed
    label = "Note" if kind == lab.NOTE else "Result"
    data["text"] = beside(f"{key}_text", st.text_area(
        f"{label} *", start.get("text", ""), key=f"{key}_text",
        help=f"Kept exactly as typed, up to {lab.MAX_RESULT} characters."))
    st.caption("Made-up text only. It is kept exactly as typed, and CaseLens does not check it."
               " Do not state guilt or innocence.")
    needed.append(("text", f"{key}_text", label, data["text"], True))
    if kind == lab.RESULT:
        exhibit = known.get(data["exhibit"])
        data["form"], more = examination_form(
            key, exhibit, start.get("form"), bool(exhibit) and lab.dna_rules(state, exhibit))
        needed += more
        if exhibit and lab.dna_rules(state, exhibit) and data["form"] and data["form"]["id"] != lab.DNA:
            # The key names the exhibit and the form, so a tick is never carried over to another.
            data["not_dna"] = st.checkbox(
                lab.NOT_DNA, key=f"{key}_not_dna_{exhibit.id}_{data['form']['id']}")
            st.caption("This exhibit is marked for DNA examination, or was when a result was typed."
                       " With this form the result can be"
                       " released only if the examiner states this. The statement is shown with the"
                       f" examiner's name, and a correction needs it again. {lab.CANNOT_CHECK}")
        if exhibit and state and compare.items(state, exhibit.id):
            ready = [e.sequence for e in state.current(compare.COMPARISON)
                     if e.data["exhibit"] == exhibit.id and compare.is_open(state, e)]
            # The key names the entries, so an older choice does not stay when they change.
            data["covers"] = st.multiselect(
                "Comparison entries this result covers", ready, ready,
                key=f"{key}_covers_{exhibit.id}_{'_'.join(map(str, ready))}",
                format_func=lambda n: f"Entry {n}")
            st.caption("Every outcome that both examiners have saved is offered. A result on this exhibit can"
                       " be released only if every reference shown and every candidate has both outcomes, and"
                       " the result lists those entries.")
    return data, needed


NO_FORM = "No form: typed text only"


def show_procedures(form, key):
    """What the approved documents say about one field. Nothing typed in the case is searched for or sent."""
    if not st.toggle("Procedure help", key=key):
        return
    with st.container(border=True):
        st.caption(procedures.ABOUT)
        label = st.selectbox("Field", procedures.topics(form), index=None, key=f"{key}_field")
        if label is None:
            return
        conn = connect(config.load_settings())
        try:
            base = knowledge_base(conn)
            found = procedures.find(base, form, label)
            warn_not_searched(found)
            if not found.results:
                st.text(answers.NOT_FOUND)
                return
            show_answer(base, procedures.question(form, label), found, f"{key}_ask")
            st.caption("Pages that hold at least one of these words. A match is not an answer: read the page.")
            for result in found.results:
                st.html(caseview.passage_html(result))
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("The approved documents cannot be searched.")
            st.text(safe(error))
        finally:
            conn.close()


def examination_form(key, exhibit, before, dna_rules):
    """The form of a discipline: what was filled in, or None, and what save() needs."""
    names = {forms.DISCIPLINES[i]: i for i in forms.supported()}
    if before:  # a correction keeps its form
        names = {n: i for n, i in names.items() if i == before["definition"]["id"]}
    chosen = pick("Examination form", names if before else [NO_FORM, *names], f"{key}_form",
                  next(iter(names)) if before else NO_FORM)
    later = [n for i, n in forms.DISCIPLINES.items() if i not in forms.supported()]
    st.caption(f"{', '.join(later)}: {forms.NOT_SUPPORTED}.")
    if chosen not in names:
        if exhibit and dna_rules:
            st.caption("This exhibit is marked for DNA examination. A result without a form can be"
                       " recorded but not released, because its controls are not recorded.")
        return None, []
    form = forms.definition(names[chosen])
    old, values, needed = before["values"] if before else {}, {}, []
    st.caption("Example data only. An empty field reads \"not recorded\". Fields marked * are needed"
               " for a full record, but nothing here stops you from recording. "
               + " ".join(forms.rules(form)))
    columns = st.columns(2)
    for n, f in enumerate(form["fields"]):
        name, at, was = f["name"], f"{key}_f_{f['name']}", old.get(f["name"], forms.empty(f))
        label, source = f["label"] + (" *" if f["required"] else ""), forms.source_of(form, f)
        with columns[n % 2]:
            if f["type"] == forms.CONTROL:
                outcome = st.radio(label, forms.OUTCOMES, forms.OUTCOMES.index(was["outcome"]), key=at,
                                   horizontal=True, format_func=str.capitalize, help=source)
                reason = ""
                if outcome == forms.NOT_APPLICABLE:
                    reason = typed("Reason why it is not applicable *", f"{at}_reason", was["reason"])
                    needed.append((f"{name}_reason", f"{at}_reason", f"{f['label']}, reason", reason,
                                   True))
                values[name] = {"outcome": outcome, "reason": reason}
            elif f["type"] == forms.MATCH:
                values[name] = st.radio(label, forms.MATCHES, forms.MATCHES.index(was), key=at,
                                        horizontal=True, format_func=str.capitalize, help=source)
            elif f["type"] in (forms.DATE, forms.DUE):
                day = st.date_input(label, date.fromisoformat(was) if was else None, key=at,
                                    format="YYYY-MM-DD", help=source)
                values[name] = day.isoformat() if day else ""
            elif f["type"] == forms.LINES:
                values[name] = st.text_area(label, was, key=at, help=source)
            else:
                values[name] = st.text_input(label, was, key=at, help=source)
    show_procedures(form, f"{key}_help")
    return {"id": form["id"], "values": values}, needed


def explanation_fields(key, state, known, holders, old=None):
    """What is known about a flag on the form of a result."""
    start = old.data if old else {}
    versions = ([e for e in state.entries if e.sequence == start["result"]] if old
                else state.current(lab.RESULT))
    flagged = {safe(f"{result_name(state, known, v)}: {text}"): (v.sequence, name) for v in versions
               for name, text in lab.form_flags(v).items() if not old or name == start["flag"]}
    left, right = st.columns(2)
    with left:
        chosen = pick("What it explains *", flagged, f"{key}_flag", next(iter(flagged)) if old else None)
        text = typed("Explanation *", f"{key}_text", start.get("text", ""))
    with right:
        by = pick_holder("Explained by *", holders, f"{key}_decider", start.get("by"),
                         (exhibits.PERSON,))
        at, zone, time_needed = lab_time(key, "Time", old)
    result, flag = flagged.get(chosen, (None, None))
    return {"result": result, "flag": flag, "text": text, "by": by, "at": at, "zone": zone}, [
        ("flag", f"{key}_flag", "What it explains", chosen, True),
        ("text", f"{key}_text", "Explanation", text, True),
        ("decider", f"{key}_decider", "Explained by", by, True), time_needed]


def result_name(state, known, version):
    return safe(f"Result {state.number(version)}, {known[version.data['exhibit']].number}, version"
                f" {state.versions(version).index(version) + 1} (entry {version.sequence})")


def reviewer_fields(kind, key, state, known, holders, old=None):
    """A review or a release of the latest version of a result, or the end of a release."""
    start, results = old.data if old else {}, state.current(lab.RESULT)
    offered = ([v for r in results if (v := state.released_now(r))] if kind == lab.WITHDRAWAL
               else [r for r in results if not state.release_of(r)])
    waiting = {result_name(state, known, v): v.sequence for v in offered}
    first = next((n for n, i in waiting.items() if i == start.get("result")), None)
    done = {lab.REVIEW: "Reviewed", lab.RELEASE: "Released", lab.WITHDRAWAL: "Withdrawn"}[kind]
    choice = None
    left, right = st.columns(2)
    with left:
        name = pick("Result *", waiting, f"{key}_result", first)
        if kind == lab.REVIEW:
            choices = (lab.APPROVED, lab.REJECTED)
            choice = beside(f"{key}_choice", st.radio(
                "Decision *", choices, choices.index(start["choice"]) if old else None,
                key=f"{key}_choice", format_func=str.capitalize) or "")
        picked = next((v for v in offered if v.sequence == waiting.get(name)), None)
        if kind == lab.REVIEW and picked and picked.data.get("not_dna"):
            st.caption(f"The examiner states: \"{lab.NOT_DNA}\". {lab.CANNOT_CHECK}")
        if kind == lab.RELEASE and picked and (said := labwords.left_out(picked, state)):
            st.caption(said)
        mismatch = kind == lab.REVIEW and picked and lab.needs_reason(picked)
        if mismatch:
            st.caption(f"{mismatch}, so an approval needs a written reason.")
        must = kind == lab.WITHDRAWAL or choice == lab.REJECTED or mismatch
        if kind != lab.RELEASE:
            reason = typed("Reason" + (" *" if must else ""), f"{key}_reason",
                           start.get("reason", ""))
    with right:
        by = pick_holder(f"{done} by *", holders, f"{key}_decider", start.get("by"),
                         (exhibits.PERSON,))
        at, zone, time_needed = lab_time(key, "Time", old)
    data = {"result": waiting.get(name), "by": by, "at": at, "zone": zone}
    needed = [("result", f"{key}_result", "Result", name, True),
              ("decider", f"{key}_decider", f"{done} by", by, True), time_needed]
    if kind == lab.REVIEW:
        data["choice"] = choice
        needed.append(("choice", f"{key}_choice", "Decision", choice, True))
    if kind != lab.RELEASE:
        data["reason"] = reason
        needed.append(("reason", f"{key}_reason", "Reason", reason, must))
    return data, needed


def item_name(state, known, entry):
    return safe(f"{known[entry.data['exhibit']].number}, {entry.data['item']} (number {state.number(entry)})")


def compare_fields(kind, key, state, known, holders, old=None):
    """One entry of the comparison register. What is still hidden is not offered or named."""
    start, names = old.data if old else {}, {known[i].number: i for i in known}
    data, needed = {}, []

    def need(field, name, value, must=True):
        needed.append((field, f"{key}_{field}", name, value, must))
        return value

    def chosen(field, name, options, now=None):
        return need(field, name, pick(f"{name} *", options, f"{key}_{field}", now))

    left, right = st.columns(2)
    with left:
        if kind == compare.PERSON:
            data["code"] = need("code", "Case code", typed(
                "Case code *", f"{key}_code", start.get("code", ""), disabled=bool(old),
                help="A code such as P-1. Never a name."))
        if kind in (compare.REFERENCE, compare.QUESTIONED):
            kinds = {d.name: i for i, d in compare.DISCIPLINES.items()}
            data["kind"] = kinds.get(chosen("kind", "Kind of comparison", kinds, next(
                (n for n, i in kinds.items() if i == start.get("kind")), None)))
            data["exhibit"] = names.get(chosen("exhibit", "Exhibit", names, next(
                (n for n, i in names.items() if i == start.get("exhibit")), None)))
        if kind == compare.QUESTIONED:
            data["item"] = need("item", "Name of the print or image", typed(
                "Name of the print or image, such as Mark A *", f"{key}_item", start.get("item", "")))
        if kind in (compare.CANDIDATES, compare.SHOWN, compare.COMPARISON):
            offered = {item_name(state, known, e): e.sequence for e in compare.items(state)}
            now = start and item_name(state, known, compare.item(state, start["questioned"]))
            data["questioned"] = offered.get(chosen("questioned", "Questioned print or image",
                                                    [now] if old else offered, now or None))
    with right:
        if kind == compare.PERSON:
            data["role"] = chosen("role", "Role in the case", compare.ROLES, start.get("role"))
        elif kind == compare.REFERENCE:
            data["person"] = chosen("person", "Case code of the person", [
                e.data["code"] for e in state.current(compare.PERSON)] if state else [])
            data["authority"] = need("authority", "Authority reference", typed(
                "Authority reference *", f"{key}_authority",
                help="The reference of the order or consent under which the sample was taken."))
        else:
            data["by"] = need("decider", "By", pick_holder("By *", holders, f"{key}_decider",
                                                           start.get("by"), (exhibits.PERSON,)))
            data["at"], data["zone"], time_needed = lab_time(key, "Time", old)
            needed.append(time_needed)
    if kind == compare.QUESTIONED:
        data["text"] = need("description", "Description", beside(f"{key}_text", st.text_area(
            "Description *", start.get("text", ""), key=f"{key}_text",
            help="Made-up text only. Kept exactly as typed.")))
    if kind == compare.CANDIDATES:
        data["source"] = need("source", "Outside system", typed("Outside system it came from *",
                                                                f"{key}_source"))
        data["held"] = need("held", "Where the list is held", typed("Where the list is held *",
                                                                    f"{key}_held"))
        data["candidates"] = need("candidates", "Candidates", beside(f"{key}_candidates", st.text_area(
            "Candidates, one code on each line *", key=f"{key}_candidates",
            help="Codes only. Ranks and scores are refused, and the order is shuffled.")))
    if kind in (compare.SHOWN, compare.COMPARISON):
        now, targets = data["questioned"] or start.get("questioned"), {}
        if now:
            opened = compare.shown(state, now)
            targets = {compare.label(t).capitalize(): t.key for t in compare.targets(state, now)
                       if (t.key == start["target"] if old
                           else (t.key in opened) == (kind == compare.COMPARISON))}
        # The key names the item, so a choice is never carried over to another one.
        field = f"target_{now or 0}"
        name = pick("Reference or candidate *", targets, f"{key}_{field}", next(iter(targets)) if old else None)
        needed.append(("target", f"{key}_{field}", "Reference or candidate", name, True))
        data["target"] = targets.get(name)
    if kind == compare.COMPARISON:
        q = compare.item(state, data["questioned"]) if data["questioned"] else None
        discipline = compare.DISCIPLINES[q.data["kind"]] if q else None
        one, two = st.columns(2)
        with one:
            data["place"] = chosen("place", "Whose outcome", [start["place"]] if old else compare.PLACES,
                                   start.get("place"))
        with two:
            data["outcome"] = chosen("outcome", "Outcome", discipline.outcomes if q else (),
                                     start.get("outcome"))
        must = data["outcome"] == compare.INCONCLUSIVE
        data["reason"] = need("reason", "Reason", typed("Reason" + (" *" if must else ""), f"{key}_reason",
                                                        start.get("reason", "")), must)
        if discipline and discipline.label:
            st.caption(f"{discipline.label}.")
    return data, needed


def add_file_form(files, review, name):
    """The form that adds one file. New keys after each one, so nothing is carried over."""
    key = f"file_{len(review.added.files) if review.added else 0}"
    held = {e.id: e for e in review.exhibits.exhibits} if review.exhibits else {}
    endings = [e for kind in filechecks.KINDS.values() for e in kind.endings]
    largest = max(k.limit for k in filechecks.KINDS.values()) // 1_000_000
    upload = st.file_uploader(filesview.ACCEPTED, endings, key=f"{key}_upload", max_upload_size=largest)
    st.caption(filechecks.LOCATION)
    # What the case holds already decides the kind. Only an empty case leaves a choice.
    holds = (review.added.origin if review.added else None) or (
        review.data_label if review.imported or review.entered_here else None)
    origins = {SIMULATED: filechecks.MADE_UP, OWN_EXPERIMENT: filechecks.CLIP_RULE}
    origin = holds or st.radio("What is this file?", list(origins), index=None, key=f"{key}_origin",
                               format_func=lambda o: filesview.ORIGINS[o])
    confirmed = ticked(origins[origin], f"{key}_confirmed_{origin}") if origin else False
    exhibit = choose("It belongs to exhibit", {None: "none recorded", **{
        n: safe(e.number) for n, e in held.items()}}, f"{key}_exhibit") if held else None
    st.caption("An image must belong to an exhibit, so add the exhibit first.")
    note = typed("Note", f"{key}_note")
    if st.button("Add this file", key="file_add", type="primary"):
        needed = [("file", f"{key}_upload", "The file", bool(upload), True),
                  ("simulated", f"{key}_confirmed_{origin}", "What this file is", confirmed, True),
                  ("by", "file_by", "Your name", name, True)]
        save(key, "File added", needed, files, lambda: files.add(
            review, upload.getvalue(), upload.name, origin, confirmed, name, exhibit, note),
            note="file_saved")
    form_end(key, "Not added")


def show_frame(files, review, file, name):
    """Look at one frame, bookmark it, or take it out as a file of its own."""
    st.subheader("Look at a frame")
    last = file.latest(filechecks.FACTS).data["result"]["decoded"] - 1
    number = st.number_input(f"Frame, 0 to {last}", 0, last, 0, key=f"frame_{file.id}")
    shown = st.session_state.get("frame")
    if st.button("Show this frame", key="frame_show"):
        try:
            with st.spinner("Decoding the video up to this frame"):
                shown = (file.sha256, number, video.read_some(files.data(file), [number])[number])
            st.session_state["frame"] = shown
        except (ValueError, OSError) as error:
            st.error("The frame could not be read.")
            st.text(safe(error))
            return
    if not shown or shown[:2] != (file.sha256, number):
        st.caption("The video is decoded from its start, so that the number is exact.")
        return
    st.image(shown[2], channels="BGR", caption=filesview.frame_name(file, number))
    key = f"mark_{file.id}_{len(file.bookmarks)}_{number}"
    note = typed("Note for a bookmark on this frame", f"{key}_note")
    keep_mark, extract = st.columns(2)
    if keep_mark.button("Bookmark this frame", key="frame_mark"):
        save("frame", "Bookmark recorded", [("the note", f"{key}_note", "Note", note, True),
                                            ("by", "file_by", "Your name", name, True)],
             files, lambda: files.bookmark(review, file.id, number, note, name), note="file_saved")
    if extract.button("Extract this frame", key="frame_extract",
                      help="Saves it as PNG without loss, with an entry in the custody log"):
        save("frame", "Frame extracted", [("by", "file_by", "Your name", name, True)], files,
             lambda: files.add_frame(review, file.id, number, shown[2], name), note="file_saved")
    form_end("frame", "Not recorded")


def show_marks(files, review, file, name):
    """The bookmarks and extracted frames of a video."""
    if file.bookmarks:
        st.subheader("Bookmarks")
        st.html(filesview.bookmarks_html(file))
        standing = {b.sequence: b for b in file.standing}
        if standing:
            with st.expander("Take a bookmark back"):
                key = f"unmark_{file.id}_{len(file.unmarked)}"
                which = choose("Bookmark", {n: f"Frame {b.data['frame']}: {safe(b.data['note'])}"
                                          for n, b in standing.items()}, f"{key}_which", None)
                why = typed("Why it is taken back *", f"{key}_why")
                if st.button("Take it back", key="unmark"):
                    save(key, "Bookmark taken back", [
                        ("bookmark", f"{key}_which", "Bookmark", which or "", True),
                        ("why", f"{key}_why", "Why it is taken back", why, True),
                        ("by", "file_by", "Your name", name, True)], files,
                        lambda: files.take_back(review, file.id, which, why, name), note="file_saved")
                form_end(key, "Not recorded")
    if file.frames:
        st.subheader("Extracted frames")
        st.html(filesview.frames_html(file))


def show_video(files, review, file, name):
    latest = file.latest(filechecks.FACTS)
    if st.button("Read the facts again" if latest else "Read the facts of this video",
                 key="video_facts", type="secondary" if latest else "primary"):
        try:
            with st.spinner("Decoding every frame of the video"):
                facts = videofacts.examine(files.data(file))
        except (ValueError, OSError) as error:
            st.error("The video could not be read.")
            st.text(safe(error))
        else:
            save("video", "Facts recorded", [("by", "file_by", "Your name", name, True)], files,
                 lambda: files.record_check(review, file.id, filechecks.FACTS, facts, name),
                 note="file_saved")
    form_end("video", "Not recorded")
    if latest is None:
        st.caption("The facts are read from the file and recorded in the custody log.")
        return
    st.html(filesview.facts_html(latest))
    show_frame(files, review, file, name)
    show_marks(files, review, file, name)
    if not filechecks.FRAME_SCORES_ON:
        return
    with st.expander(f"Frame scores. {videoscores.LABEL}"):
        st.caption(videoscores.MEANING)
        scores = forensix_check(files, review, file, name, filechecks.FRAME_SCORES, "Score some frames",
                                lambda data: videoscores.check(data, latest.data["result"]),
                                "Frame scores recorded")
        if scores:
            st.html(filesview.frame_scores_html(scores))


def forensix_check(files, review, file, name, check, words, run, saved):
    """The button of a check that needs ForensiX. Return the latest recorded result, or None."""
    latest = file.latest(check)
    if why := forensix.missing():
        st.info(why)
    elif st.button(f"{words} again" if latest else words, key="forensix_run",
                   type="secondary" if latest else "primary"):
        try:
            with st.spinner("ForensiX is running on this computer, without network access"):
                result = run(files.data(file))
        except (ValueError, OSError) as error:
            st.error("The check gave no result, so nothing was recorded.")
            st.text(safe(error))
        else:
            save("forensix", saved, [("by", "file_by", "Your name", name, True)], files,
                 lambda: files.record_check(review, file.id, check, result, name), note="file_saved")
    form_end("forensix", "Not recorded")
    return latest


def show_image(files, review, file, name):
    latest = forensix_check(files, review, file, name, filechecks.SCORES, "Score this image",
                            lambda data: imagechecks.check(data, filechecks.kind_of(data)[1]),
                            "Scores recorded")
    if latest:
        st.html(filesview.image_html(latest))


def show_document(files, review, file, name):
    latest = forensix_check(files, review, file, name, filechecks.INDICATORS, "Look for indicators",
                            lambda data: documentchecks.check(data, filechecks.kind_of(data)[1]),
                            "Indicators recorded")
    if latest:
        st.html(filesview.document_html(latest))


SHOW_FILE = {filechecks.VIDEO: show_video, filechecks.IMAGE: show_image,
             filechecks.DOCUMENT: show_document}


def show_added(log, review):
    st.html(caseview.head_html("exhibits", "file", "File checks",
                               "Files added for analysis, and what can be read from them. Every step"
                               " is recorded in the custody log."))
    if review.problems and not review.empty:
        st.html(caseview.withheld_html())
        return
    files = filechecks.Files(log)
    saved = st.session_state.pop("file_saved", None)
    place = st.empty()  # kept, so that nothing below it moves and no open form closes
    if saved:
        place.success(saved)
    st.caption(filesview.LIMITS)
    name = typed("Your name, recorded with each entry *", "file_by")
    held = {f.id: f for f in review.added.files} if review.added else {}
    if held:
        chosen = choose("File", {n: safe(f.name) for n, f in held.items()}, f"file_open_{len(held)}",
                        len(held) - 1)
        st.html(filesview.card_html(held[chosen], review))
        SHOW_FILE[held[chosen].kind](files, review, held[chosen], name)
    else:
        st.html(caseview.empty_html("exhibits", "file", "No files added yet.",
                                    "Add one in the form below. The original is never changed."))
    with st.expander("Add a file", expanded=not held):
        add_file_form(files, review, name)


def show_comparisons(log, review, known, holders, name):
    state, seen = review.lab, review.lab.seen if review.lab else 0
    st.subheader("Comparison register")
    st.caption(f"{compare.NO_ALGORITHM} Made-up records and labelled placeholders only: no real prints or"
               " faces.")
    st.caption(f"Persons are case codes. The questioned print or image is described before any reference is shown."
               f" {compare.HELP} {compare.SCREENS_ONLY}")
    if state and any(state.current(k) for k in (compare.REFERENCE, compare.QUESTIONED)):
        st.html(labview.comparisons_html(review))
    items = compare.items(state) if state else []
    actions = [(compare.PERSON, "person", "Add a person by case code", "Person added", "Add this person")]
    if state and state.current(compare.PERSON):
        actions.append((compare.REFERENCE, "reference", "Register a reference sample",
                        "Reference sample registered", "Register this sample"))
    actions.append((compare.QUESTIONED, "questioned", "Describe a questioned print or image",
                    "Description recorded", "Record this description"))
    if items:
        actions.append((compare.CANDIDATES, "candidates", "Type a candidate list from an outside system",
                        "Candidate list recorded", "Record this list"))
        if any(t.key not in compare.shown(state, q.sequence) for q in items
               for t in compare.targets(state, q.sequence)):
            actions.append((compare.SHOWN, "shown", "Show a reference or a candidate", "Showing recorded",
                            "Show it and record that"))
        if any(compare.shown(state, q.sequence) for q in items):
            actions.append((compare.COMPARISON, "outcome", "Record an outcome", "Outcome recorded",
                            "Record this outcome"))
    for kind, form, title, done, button in actions:
        with st.expander(title):
            if kind == compare.REFERENCE:
                st.caption("The sample is an exhibit of its own, with its own custody chain. This entry is"
                           " hidden here until an entry shows it. It can be taken back before that, but"
                           " not changed.")
            if kind == compare.QUESTIONED:
                st.caption("The first description stays. A later change is a new entry, marked if a"
                           " reference was shown before it.")
            if kind == compare.COMPARISON:
                st.caption("The examiner and the second examiner must have different names. Neither can"
                           " review the result.")
            key = f"lab_{form}_{seen}"
            data, needed = compare_fields(kind, key, state, known, holders)
            save_lab(log, key, done, review, kind, data, needed, name, button)


def narrative_fields(key, state, holders, version, old=None):
    """The examiner's own version of a draft, and their approval of it. Nothing is ticked for them."""
    start = old.data if old else {}
    drafts = {d.sequence: d for d in state.drafts(version)}
    chosen = st.selectbox("Draft it begins from", list(drafts), len(drafts) - 1, key=f"{key}_draft",
                          format_func=lambda n: f"Entry {n}") if len(drafts) > 1 else next(iter(drafts))
    if chosen is None:
        return {}, [("draft", f"{key}_draft", "Draft", None, True)]
    st.html(labview.draft_html(drafts[chosen]))
    text = beside(f"{key}_text", st.text_area(
        "Your text, edited from the draft *", start.get("text", drafts[chosen].data["text"]), height=220,
        key=f"{key}_text_{chosen}", help=f"Up to {lab.MAX_RESULT} characters. An unchanged draft is refused."))
    left, right = st.columns(2)
    with left:
        by = pick_holder("Approved by, the examiner of this result *", holders, f"{key}_decider",
                         start.get("by"), (exhibits.PERSON,))
        approved = ticked("I checked every sentence against the record, and I approve this text",
                          f"{key}_approved")
    with right:
        at, zone, time_needed = lab_time(key, "Time", old)
    return ({"result": version.sequence, "draft": chosen, "text": text, "by": by, "approved": approved,
             "at": at, "zone": zone},
            [("text", f"{key}_text", "Your text", text, True),
             ("decider", f"{key}_decider", "Approved by", by, True),
             ("approve", f"{key}_approved", "Approval", approved, True), time_needed])


def show_narrative(log, review, known, holders, name):
    """Ask the local model for a draft of one result's form, then edit and approve it."""
    state, seen = review.lab, review.lab.seen
    open_now = {result_name(state, known, r): r for r in state.current(lab.RESULT)
                if r.data.get("form") and not state.releases_of(r)}
    if not open_now:
        return
    with st.expander("Describe how the examination was done, from an AI draft"):
        st.caption(f"{narrative.RULE} A draft is marked \"{narrative.MARK}\". It is never part of a result or"
                   " a report. Only the text that the examiner edits and approves is. This is optional.")
        chosen = pick("Result", open_now, "lab_story_result")  # it stays chosen after a draft is made
        if not chosen:
            return
        version, key = open_now[chosen], f"lab_story_{open_now[chosen].sequence}_{seen}"
        if state.narrative(version):
            st.caption("This version has an approved text. To change it, use Correct an entry.")
            return
        simulated = st.checkbox("This is made up for a simulated case", key=f"{key}_ask_made_up")
        if st.button("Ask the local model for a draft", key="lab_story_ask"):
            try:
                if not name.strip():
                    raise ValueError("fill in your name first")
                if not simulated:
                    raise ValueError("confirm that this is made up")
                with st.spinner("Asking the model on this computer"):
                    template, model, digest = narrative.ask(ollama.Ollama(), version.data["form"]["definition"])
                lab.Lab(log).record(review, lab.DRAFT, {"result": version.sequence, "template": template,
                                                        "model": model, "digest": digest}, name, seen, simulated)
            except (ollama.Unavailable, ollama.BadReply, TamperError, ValueError, OSError,
                    mysql.connector.Error) as error:
                st.error("No draft. Everything else works without the model.")
                st.text(safe(error))
            else:
                st.session_state["lab_saved"] = f"Draft recorded. {narrative.MARK}."
                st.rerun()
        if state.drafts(version):
            data, needed = narrative_fields(key, state, holders, version)
            save_lab(log, key, "Text approved and recorded", review, lab.NARRATIVE, data, needed, name,
                     "Approve and record this text")


def lab_fields(kind, key, known, holders, old=None, state=None):
    if kind in compare.KINDS:
        return compare_fields(kind, key, state, known, holders, old)
    if kind == lab.NARRATIVE:
        return narrative_fields(key, state, holders, next(
            r for r in state.entries if r.sequence == old.data["result"]), old)
    if kind in lab.WORK:
        return work_fields(kind, key, known, holders, old, state)
    if kind in (lab.REVIEW, lab.RELEASE):
        return reviewer_fields(kind, key, state, known, holders, old)
    if kind == lab.EXPLANATION:
        return explanation_fields(key, state, known, holders, old)
    if kind == lab.QUESTION:
        return question_fields(key, known, old)
    if kind == lab.SUBMISSION:
        return submission_fields(key, known, old)
    return decision_fields(key, known, holders, old)


def save_lab(log, key, done, review, kind, data, needed, name, button, **correction):
    """The end of each lab form: the tick, the button, and why it was refused."""
    book, seen = lab.Lab(log), review.lab.seen if review.lab else 0
    simulated = ticked("This is made up for a simulated case", f"{key}_simulated")
    if st.button(button, key=f"{key.rsplit('_', 1)[0]}_save", type="primary"):
        save(key, done, [*needed, ("simulated", f"{key}_simulated", "This is made up", simulated,
                                   True), ("by", "lab_by", "Your name", name, True)],
             book, lambda: book.record(review, kind, data, name, seen, simulated, **correction),
             note="lab_saved")
    form_end(key, "Not recorded")


def show_lab_correction(log, review, known, holders, name):
    state = review.lab
    counting = {e.sequence: e for kind in lab.KINDS for e in state.current(kind)
                if not (state.locked(e, {}) and state.locked(e, None))}
    with st.expander("Correct an entry"):
        st.caption("The first entry stays in the history. The correction is a new entry. A released"
                   " result stays in view, and its correction becomes a new version that needs its own"
                   " review and release.")
        chosen = st.selectbox(
            "Entry to correct", list(counting), index=None, key=f"lab_which_{state.seen}",
            format_func=lambda n: safe(f"Entry {n}: {labview.NAMES[counting[n].kind]}"
                                       f" {state.number(counting[n])}, "
                                       f"{' '.join(labview.words(counting[n], review).split())}"[:140]))
        if chosen is None:
            return
        old, key = counting[chosen], f"lab_fix_{chosen}_{state.seen}"
        only = state.locked(old, {})  # it can be taken back, but not changed
        if only:
            st.caption("This entry can only be taken back.")
        mistake = only or not state.locked(old, None) and st.checkbox(
            "It was entered by mistake and should not count", key=f"{key}_mistake")
        data, needed = (None, []) if mistake else lab_fields(old.kind, key, known, holders, old,
                                                             state)
        why = typed("Why this is corrected *", f"{key}_why")
        save_lab(log, key, "Correction recorded", review, old.kind, data,
                 [*needed, ("why", f"{key}_why", "Why this is corrected", why, True)], name,
                 "Record this correction", corrects=chosen, why=why)


def show_letter(conn, log, case_dir, review, name):
    sent = {e.sequence: e for e in review.lab.current(lab.SUBMISSION)} if review.lab else {}
    st.subheader("Draft forwarding letter")
    st.caption(letter.SOURCE)
    if not sent:
        st.html(caseview.empty_html("exhibits", "report", "No submission is recorded yet.",
                                    "Record one above, then build its draft letter here."))
        return
    chosen = st.selectbox("Submission", list(sent), len(sent) - 1, key="letter_of",
                          format_func=lambda n: safe(
                              f"Submission {review.lab.number(sent[n])}: "
                              + labview.numbers(sent[n].data["exhibits"], list(
                                  review.exhibits.exhibits))))

    def state():
        return log.case_id, case_dir, review.custody[-1].entry_hash

    if st.button("Build draft letter", key="build_letter", type="primary"):
        st.session_state.pop("letter", None)
        try:
            with st.spinner("Checking everything again, then making the PDF"):
                made = letter.build_letter(conn, log, case_dir, chosen, name)
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("No letter was built.")
            st.text(safe(error))
        else:
            review.custody = log.inspect()[0]  # include the LETTER entry
            st.session_state["letter"] = (state(), made)
            st.rerun()
    offered = st.session_state.get("letter")
    if offered and offered[0] == state():
        show_pdf("letter", offered[1], letter.file_name(log.case_id, offered[1]))
    else:
        st.caption("The pages appear here before they can be downloaded. Each draft is recorded in"
                   " the custody log.")


def show_examination(log, review, known, holders, name):
    state, seen = review.lab, review.lab.seen if review.lab else 0
    st.subheader("Examination")
    st.caption("Role label: Examiner. Assignments, notes and results can be entered in any order.")
    if state and state.current(lab.NOTE):
        st.html(labview.notes_html(review))
    for kind, form, title, done, button in (
            (lab.ASSIGNMENT, "assign", "Assign an examiner", "Assignment recorded",
             "Record this assignment"),
            (lab.NOTE, "note", "Add an examination note", "Note recorded", "Record this note"),
            (lab.RESULT, "result", "Type a result", "Result recorded", "Record this result")):
        with st.expander(title):
            key = f"lab_{form}_{seen}"
            data, needed = work_fields(kind, key, known, holders, state=state)
            save_lab(log, key, done, review, kind, data, needed, name, button)
    if state:
        show_narrative(log, review, known, holders, name)
    with st.expander("Examination forms: every field and its source"):
        for i in forms.DISCIPLINES:
            if i in forms.supported():
                form = forms.definition(i)
                st.markdown(f"**{form['title']}, version {form['version']}**")
                st.html(labview.fields_html(form))
            else:
                st.markdown(f"**{forms.DISCIPLINES[i]}**: {forms.NOT_SUPPORTED}")
        st.caption(f"Page numbers are those of the PDF. {forms.CONTROL_RULE} {forms.HASH_RULE}"
                   " No compliance is claimed.")

    show_comparisons(log, review, known, holders, name)
    st.subheader("Results: review and release")
    st.caption("Role label: Reviewer. The reviewer's name must differ from everyone who was assigned"
               " to the exhibit, or who gave or typed its notes or results. CaseLens compares names"
               f" only. {lab.NOT_VERIFIED}")
    if not state or not (state.current(lab.RESULT) or any(map(state.taken_back, known))):
        st.html(caseview.empty_html("exhibits", "report", "No result is recorded yet.",
                                    "Type one under Examination. It then needs a review by a second"
                                    " person before it can be released."))
        return
    st.html(labview.results_html(review))
    results, actions = state.current(lab.RESULT), []
    if not results:
        st.caption("No result counts now. Type one under Examination.")
    elif all(state.release_of(r) for r in results):
        st.caption("Every result is released. To change one, use Correct an entry.")
    else:
        actions += [
            (lab.REVIEW, "review", "Review a result", "Review recorded", "Record this review"),
            (lab.RELEASE, "release", "Release a result", "Result released", "Release this result")]
    if any(state.released_now(r) for r in results):
        actions.append((lab.WITHDRAWAL, "withdraw", "Withdraw a released result", "Release withdrawn",
                      "Withdraw this result"))
    for kind, form, title, done, button in actions:
        with st.expander(title):
            if kind == lab.RELEASE:
                st.caption("Needs an accepted exhibit, an approval of this exact version by a second"
                           " person, and passing checks. A DNA result also needs every control passed,"
                           " or not applicable with a reason. On an exhibit marked for DNA"
                           " examination, a result with another form needs the examiner's statement"
                           " that it is not a DNA result. The notes on that exhibit are released with"
                           " it, as they stand now. A release cannot be undone, only withdrawn.")
            if kind == lab.WITHDRAWAL:
                st.caption("The version stays in view, marked withdrawn, with who, when and why. It"
                           " can be released again only after a new review.")
            key = f"lab_{form}_{seen}"
            data, needed = reviewer_fields(kind, key, state, known, holders)
            save_lab(log, key, done, review, kind, data, needed, name, button)
    if any(map(lab.form_flags, results)):
        with st.expander("Explain a flag on a form, or outcomes that differ"):
            st.caption("An explanation is a new entry. The flag stays, marked \"explanation recorded\"."
                       " It does not make a failed control pass, or hashes match, or outcomes agree.")
            key = f"lab_explain_{seen}"
            data, needed = explanation_fields(key, state, known, holders)
            save_lab(log, key, "Explanation recorded", review, lab.EXPLANATION, data, needed, name,
                     "Record this explanation")


def show_lab(conn, log, case_dir, review):
    st.html(caseview.head_html("exhibits", "custody", "Lab",
                               "What was asked, submitted, decided at the receiving desk,"
                               " examined and released." + made_up(review, "requests")))
    if review.problems and not review.empty:
        st.html(caseview.withheld_html())
        return
    if review.data_label == OWN_EXPERIMENT:
        st.html(caseview.empty_html("exhibits", "custody", "This case has no lab workflow.",
                                    "An own experiment holds only a speed clip."))
        return
    place = st.empty()  # kept, so that nothing below it moves
    if saved := st.session_state.pop("lab_saved", None):
        place.success(saved)
        st.toast(saved)
    st.caption(f"{lab.NOT_VERIFIED} Steps can be entered in any order, and nothing here has to come"
               " before a custody event. Only a release needs earlier steps. Handovers, receipts and seal checks are entered under"
               " Exhibits. Fields marked * are needed.")
    name = typed("Your name, recorded with each entry *", "lab_by")
    known = {e.id: e for e in review.exhibits.exhibits} if review.exhibits else {}
    holders = review.exhibits.holders if review.exhibits else []
    seen = review.lab.seen if review.lab else 0
    if known:
        st.html(labview.board_html(review))
    else:
        st.html(caseview.empty_html(
            "exhibits", "exhibits", "No exhibits yet.",
            "You can record questions now. Add an exhibit under Exhibits before a submission."))

    st.subheader("Request")
    st.caption("Role label: Officer")
    if review.lab and review.lab.current(lab.QUESTION):
        st.html(labview.questions_html(review))
    with st.expander("Add a question", expanded=not review.lab):
        key = f"lab_ask_{seen}"
        data, needed = question_fields(key, known)
        save_lab(log, key, "Question recorded", review, lab.QUESTION, data, needed, name,
                 "Record this question")
    if known:
        st.subheader("Submission")
        st.caption("Role label: Officer")
        with st.expander("Record a submission"):
            key = f"lab_send_{seen}"
            data, needed = submission_fields(key, known)
            save_lab(log, key, "Submission recorded", review, lab.SUBMISSION, data, needed, name,
                     "Record this submission")
        show_letter(conn, log, case_dir, review, name)
        st.subheader("Seal check: accept or return")
        st.caption("Role label: Receiving desk. Record the seal check itself under Exhibits."
                   " Accepting an exhibit does not clear a flag. For the trip back, record a normal"
                   " handover.")
        with st.expander("Record a decision"):
            key = f"lab_decide_{seen}"
            data, needed = decision_fields(key, known, holders)
            save_lab(log, key, "Decision recorded", review, lab.DECISION, data, needed, name,
                     "Record this decision")
        show_examination(log, review, known, holders, name)
    if review.lab:
        show_lab_correction(log, review, known, holders, name)
        with st.expander("History: every entry, corrections included"):
            st.html(labview.history_html(review))


def row_name(row):
    return safe(row.item["text"] + (f" ({row.device})" if row.device else ""))


def show_mark(book, state, items, name):
    st.subheader("Mark an item")
    rows = {(r.item["id"], r.device): r for r in scene.usable(state, items)}
    if not rows:
        st.caption("No item on this list can be marked now. Items must be verified in the knowledge"
                   " base and on the recorded list. Use Update the list below.")
    chosen = st.selectbox("Item", list(rows), index=None, key="scene_row",
                          format_func=lambda k: f"{row_name(rows[k])}: {rows[k].status}")
    if chosen is None:
        return
    row = rows[chosen]
    st.text(safe(f"{row.item['title']}, version {row.item['version']}, page {row.item['page']}")
            + "\n" + safe(" ".join(row.item["quote"].split())))
    # New keys after each mark, so nothing is carried over into the next one.
    key = f"{row.item['id']}_{row.device}_{row.seen}"
    choices = scene.STATUSES + ((scene.NOT_MARKED,) if row.marks else ())
    status = st.radio("Status", choices, index=None, key=f"scene_status_{key}")
    reason = st.text_input("Reason (needed for not found and not applicable)",
                           key=f"scene_reason_{key}")
    why = st.text_input("Why the earlier mark is corrected",
                        key=f"scene_why_{key}") if row.marks else ""
    if st.button("Record this mark", key="scene_mark", type="primary"):
        attempt("recorded", book.mark, *chosen, status, name, reason, why, row.seen, items)


def show_photos(book, state, name):
    st.caption(f"{scene.STAGED_RULE} {scene.METADATA}")
    rows = {(r.item["id"], r.device): r for r in state.rows if r.listed}
    of = st.selectbox("Photo of", [None, *rows], key="scene_photo_of",
                      format_func=lambda k: row_name(rows[k]) if k else "the whole scene")
    key = len(state.photos)  # an empty field after each photo
    file = st.file_uploader("JPEG or PNG, up to 20 MB", ["jpg", "jpeg", "png"],
                            key=f"scene_photo_file_{key}")
    staged = st.checkbox("This photo is staged and follows the rule above",
                         key=f"scene_staged_{key}")
    if file is not None:
        data = file.getvalue()
        st.text(f"{safe(file.name)}, {len(data)} bytes\n"
                f"SHA-256 {hashlib.sha256(data).hexdigest()}\n"
                "The picture is not opened here, so check that it is the right file.")
        if st.button("Record this photo", key="scene_add_photo"):
            attempt("recorded", book.add_photo, data, *(of or (None, "")), name, staged)
    photos = {p.sequence: p for p in state.photos if not p.withdrawn}
    if photos:
        st.caption("A photo recorded by mistake can be withdrawn. The file and its entry stay.")
        chosen = st.selectbox("Photo to withdraw", list(photos), index=None,
                              key="scene_withdraw",
                              format_func=lambda n: f"entry {n}, SHA-256 {photos[n].sha256}")
        reason = st.text_input("Reason for withdrawing", key="scene_withdraw_reason")
        if chosen and st.button("Withdraw this photo", key="scene_withdraw_photo"):
            attempt("withdrawn", book.withdraw_photo, chosen, name, reason)


def show_knowledge(base):
    try:
        search, checklist, sources, record = st.tabs(
            ["Search", "Checklist", "Sources", "Knowledge base log"])
        with search:
            st.html(caseview.head_html("open", "book", "Search",
                                       "Find a page in the approved documents."))
            show_search(base)
        with checklist:
            st.html(caseview.head_html("scene", "scene", "Checklist",
                                       "Items for the scene screen. Each one is checked against"
                                       " its page by a person."))
            show_checklist(Checklist(base, answers.KEPT_ANSWERS))
        with sources:
            st.html(caseview.head_html("open", "file", "Sources",
                                       "Only documents you approve are searched."))
            documents = base.documents()
            if documents:
                st.html(caseview.documents_html(documents))
                with st.expander("Details: every document with its hash"):
                    st.dataframe([{
                        "document": d.document, "title": safe(d.title),
                        "version": safe(d.version), "status": d.status,
                        "check now": safe(d.problem or "matches"), "date": d.date,
                        "source": safe(d.source), "licence": safe(d.licence), "pages": d.pages,
                        "without text": ", ".join(map(str, d.without_text)),
                        "SHA-256": d.sha256, "approved (UTC)": local(d.approved_at),
                        "by": safe(d.approved_by)} for d in documents], hide_index=True)
            with st.container(key="approve_form"):
                show_sources(base)
        with record:
            st.html(caseview.head_html("open", "custody", "Knowledge base log",
                                       "Every approval, answer and checklist change, in order."))
            show_entries(base.log.entries(), UTC)
    except TamperError as error:
        st.error("The knowledge base log failed its check. Nothing is shown.")
        st.text(safe(error))


def show_top(case_id):
    """The way back, the name and the state. Returns places that are filled after the checks."""
    with st.container(key="case_top"):
        with st.container(key="casebar" if case_id else "librarybar"):
            words, away, back = st.columns([7, 2, 1.5], vertical_alignment="center")
            bar = words.empty()
            if case_id and st.session_state.get("view") == LIBRARY:
                away.button("Back to the case", key="to_case", width="stretch",
                            on_click=remember, args=("view", None))
            elif case_id:
                away.button("Knowledge base", key="to_library", width="stretch",
                            on_click=remember, args=("view", LIBRARY))
            back.button("Back to home", key="close_case", width="stretch", on_click=go_home)
        label = st.container(key="data_label").empty()
        if config.DEMO_MODE:
            st.caption("DEMO DATABASE: kept apart from your own cases")
    return bar, label


def go_home():
    close_case()
    st.session_state.pop("view", None)


def show_steps(made):
    """The step bar. Each button opens its step, and Next step the first open one after it."""
    here = st.session_state.get("step") or caseview.OVERVIEW
    with st.container(key="steps"):
        columns = st.columns([1.05] + [1] * len(made) + [1.25])
        with columns[0].container(key="step_overview" + ("_here" if here == caseview.OVERVIEW
                                                         else "")):
            st.button("Overview :small[Whole case]", key="go_overview", on_click=remember,
                      width="stretch", args=("step", caseview.OVERVIEW))
        for n, (column, step) in enumerate(zip(columns[1:], made)):
            place = "_here" if step.name == here else ""
            with column.container(key=f"step_{step.state}_{n}{place}"):
                st.button(f"{step.name} :small[{step.words}]", key=f"go_{n}", width="stretch",
                          help=caseview.MEANS[step.state], on_click=remember, args=("step", step.name))
        following = caseview.next_step(made, here)
        columns[-1].button(f"Next step :small[{following.name if following else 'None is open'}]",
                           key="next_step", type="primary", width="stretch",
                           disabled=following is None,
                           on_click=remember, args=("step", following and following.name))


def show_problems(review):
    with st.container(key="checks_failed"):  # always there: see show_notes
        if not review.problems:
            return
        st.error("Checks failed. No findings are shown.")
        st.text("\n".join(safe(p) for p in review.problems))
        if review.imported:
            st.write("If this is the wrong folder, go back to home and open the case under"
                     " Advanced with the folder it was imported from.")


def show_case(conn, log, case_dir, review):
    show_steps(caseview.steps(review))
    show_problems(review)
    withheld = bool(review.problems)
    tabs = dict(zip((caseview.OVERVIEW, *caseview.STEPS), st.tabs(
        [caseview.OVERVIEW, *caseview.STEPS], key="step", on_change="rerun")))
    with tabs[caseview.OVERVIEW]:
        show_overview(review, log.case_id, case_dir)
    with tabs[caseview.SCENE]:
        show_scene(log, review)
    with tabs[caseview.EXHIBITS]:
        show_exhibits(log, review)
    with tabs[caseview.LAB]:
        show_lab(conn, log, case_dir, review)
    with tabs[caseview.ADDED]:
        show_added(log, review)
    with tabs[caseview.EVIDENCE]:
        show_evidence(conn, log, review)
    with tabs[caseview.TIMELINE]:
        show_timeline(log, review)
    with tabs[caseview.CONFLICTS]:
        show_conflicts(review)
    with tabs[caseview.SPEED]:
        show_speed(review, log, case_dir)
        if review.imported and not withheld:
            review.custody = log.inspect()[0]  # include what was just recorded
    with tabs[caseview.REPORT]:
        show_report(conn, log, case_dir, review)
    with tabs[caseview.CUSTODY]:
        show_custody(review)


def show_label(place, label):
    place.warning(f"{label}. Research prototype. It does not decide who is "
                  "responsible for anything, and claims no legal or standards compliance.")


def main():
    st.set_page_config(page_title="CaseLens", layout="wide")
    st.html(STYLE)
    case_id, case_dir = st.session_state.get("case", (None, ""))
    library = st.session_state.get("view") == LIBRARY
    # There is no login, so no other computer or phone may open this.
    if st.get_option("server.address") != ADDRESS:
        st.title("CaseLens")
        st.error(f"CaseLens runs on {ADDRESS} only, so nothing is shown. Stop it, then start it"
                 f" with: streamlit run app.py --server.address {ADDRESS}")
        return
    if case_id or library:
        bar, label = show_top(case_id)
        show_label(label, NOT_VERIFIED)  # until the checks below have run
        if library:
            bar.html(caseview.library_html())
            show_label(label, "KNOWLEDGE BASE: approved reference documents, not case evidence")
        else:
            bar.html(caseview.bar_html(case_id, NOT_VERIFIED, "later", "Being checked"))
    else:
        st.html(homeview.header_html())
        show_label(st.container(key="data_label").empty(), "NO CASE OPEN")
    show_notes()
    try:
        settings = config.load_settings()
        conn, log_conn = connect(settings), connect(settings)
    except Exception as error:  # no .env, or the database is not reachable
        st.error("Cannot connect to the database.")
        st.text(safe(error))
        st.write("Check that MySQL is running and that .env is filled in, then reload this page.")
        return
    try:
        if library:
            base = knowledge_base(log_conn)
            settle(base.log)
            show_knowledge(base)
            return
        if not case_id:
            show_home(conn, log_conn)
            return
        log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
        settle(log)
        review = load_review(conn, log, case_dir)
        if review.empty and not log.inspect()[1]:  # nothing was recorded, so nothing can fail
            review.problems = []
            review.data_label = NO_EVIDENCE.upper()
        show_label(label, review.data_label)
        made = caseview.steps(review)
        bar.html(caseview.bar_html(case_id, review.data_label, *caseview.status(review, made)))
        show_case(conn, log, case_dir, review)
    except ValueError as error:  # for example a case id that is not allowed
        st.error("Cannot open the knowledge base." if library else "Cannot open this case.")
        st.text(safe(error))
    finally:
        conn.close()
        log_conn.close()


main()
