"""CaseLens screen. Start with:  streamlit run app.py

Text that came from case files is shown with st.text or in tables, never as
Markdown, so it cannot change how the page looks.
"""

import hashlib

import mysql.connector
import streamlit as st

from caselens import answers, config, importer, knowledge, ollama
from caselens.checklist import (ANY, CASE_TYPES, DEVICE_TYPES, Checklist, format_checklist,
                                type_problem)
from caselens.contradictions import GAP, HARD, NONE, SOFT, format_finding
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.evidence import read_evidence
from caselens.localtime import UTC, local
from caselens.parse import OWN_EXPERIMENT, CaseError, safe
from caselens.report import HASH_COVERS, build_report, file_name
from caselens.review import load_review
from caselens.speed import (MARK_ERROR_FRAMES, OWN_MARK_ERROR_FRAMES, action_text,
                            check_speed, check_timed_speed)
from caselens.suggest import (CASE_NOTES, SPEED_NOTES, format_suggestions, suggest_pair,
                              suggest_speed)
from caselens.video import read_frames, read_timed_frames

ADDRESS = "127.0.0.1"
CLIP_ONLY = "This case holds only a speed clip, so there are no events."


def run_import(conn, log, case_dir):
    try:
        result = importer.import_case(conn, log, case_dir, "analyst")
    except CaseError as error:
        st.error("Nothing was imported. Problems found:")
        st.text("\n".join(str(p) for p in error.problems))
    except (importer.AlreadyImported, importer.ImportInProgress, TamperError,
            ValueError, OSError) as error:
        st.error("Nothing was imported.")
        st.text(safe(error))
    else:
        st.success(f"Imported {result.events} events.")


def show_files(review):
    st.dataframe([{"file": safe(path), "SHA-256 recorded on load": digest,
                   "check now": safe(status)} for path, digest, status in review.files],
                 hide_index=True)


def show_timeline(review):
    if review.data_label == OWN_EXPERIMENT and not review.events:
        st.text(CLIP_ONLY)
        return
    zone = review.zone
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
    if review.data_label == OWN_EXPERIMENT:
        st.text(CLIP_ONLY)
        return
    st.caption("HARD means the two records cannot both be correct. It does not say "
               "which is wrong. Statement times are treated as exact, and a device "
               "record places the device, not necessarily the person.")
    show_all = st.checkbox("Show consistent pairs too", key="show_all")
    order = {HARD: 0, SOFT: 1, GAP: 2, NONE: 3}
    shown = [f for f in sorted(review.findings, key=lambda f: order[f.label])
             if show_all or f.label != NONE]
    if not shown:
        st.text("No conflicts or gaps among the compared pairs.")
    if any(f.label in (GAP, SOFT) for f in shown):
        st.caption(" ".join(CASE_NOTES))
    for finding in shown:
        advice = format_suggestions(suggest_pair(finding, review.offsets))
        st.text(format_finding(finding, review.zone) + (f"\n\n{advice}" if advice else ""))


@st.cache_data(show_spinner=False, max_entries=2)
def decode(data, timed):
    return read_timed_frames(data) if timed else read_frames(data)


def show_speed(review, log, case_dir):
    check = review.case.speed_check
    if check is None:
        st.text("This case has no speed claim.")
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
    st.text(f"Claim: {check.claim_kmh_low:.1f} to {check.claim_kmh_high:.1f} km/h\n"
            f"Distance between the marks: {check.distance_m} m, "
            f"+/- {check.distance_error_m} m\nVideo: {safe(check.video)}, {rate}\n"
            f"Allowed error in each picked frame: {rule}")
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
    if st.button("Check speed", key="check_speed"):
        st.session_state.pop("speed", None)
        result = (check_timed_speed if own else check_speed)(
            *picked, timing, check.distance_m, check.distance_error_m,
            check.claim_kmh_low, check.claim_kmh_high)
        try:
            log.append("analyst", action_text(*picked, result, own), check.video,
                       picks[1])
        except (TamperError, OSError, mysql.connector.Error) as error:
            st.error("The result could not be recorded in the custody log, "
                     "so it is not shown.")
            st.text(safe(error))
            return
        st.session_state["speed"] = (picks, result)
    recorded = st.session_state.get("speed")
    if recorded is None or recorded[0] != picks:
        st.text("Pick both frames, then press Check speed. Each result is recorded "
                "in the custody log.")
        return
    st.subheader(recorded[1].verdict)
    st.text(recorded[1].reason)
    advice = format_suggestions(suggest_speed(recorded[1], check))
    if advice:
        st.text(advice)
        st.caption(" ".join(SPEED_NOTES))


def show_report(conn, log, case_dir, review):
    """Build a report, and offer it only while the case is as it was when built."""
    def state():
        return (log.case_id, case_dir, review.custody[-1].entry_hash if review.custody else "",
                tuple(review.problems))

    if st.button("Build report", key="build_report"):
        st.session_state.pop("report", None)
        try:
            with st.spinner("Checking everything again and building the report"):
                made = build_report(conn, log, case_dir, "analyst")
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("No report was built.")
            st.text(safe(error))
        else:
            review.custody = log.inspect()[0]  # include the REPORT entry
            st.session_state["report"] = (state(), made)
    offered = st.session_state.get("report")
    if offered is None or offered[0] != state():
        return
    made = offered[1]
    if not made.passed:
        st.warning("CHECKS FAILED: this report has no findings.")
    if not made.recorded:
        st.warning("NOT RECORDED: the custody log is damaged.")
    st.download_button("Download report (HTML)", made.data, file_name(log.case_id, made),
                       "text/html", key="download_report")
    st.caption(f"SHA-256 {made.sha256}. {HASH_COVERS}")


def show_custody(review):
    show_entries(review.custody, review.zone)


def show_entries(entries, zone):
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
        st.text("No PDF in docs/sources is waiting for approval.")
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
    missing = ", ".join(map(str, seen.without_text)) or "none"
    st.text(f"SHA-256: {seen.sha256}\nPages: {seen.pages}\n"
            f"Pages without text, which cannot be searched: {missing}")
    st.caption("A new version of a document needs the same short name and another version."
               " It then replaces the old one in search; the old one is kept.")
    details = {key: st.text_input(label, key=f"kb_{key}") for key, label in (
        ("document", "Short name (small letters, digits, '-' and '_')"), ("title", "Title"),
        ("source", "Source: who published it, or where it came from"), ("version", "Version"),
        ("date", "Date (YYYY, YYYY-MM or YYYY-MM-DD)"), ("licence", "Licence"))}
    if st.button("Approve this PDF", key="kb_approve"):
        try:
            base.approve(name, seen.sha256, "owner", **details)
        except (TamperError, ValueError, OSError, mysql.connector.Error) as error:
            st.error("Not approved.")
            st.text(safe(error))
        else:
            st.rerun()


def show_answer(base, question, found):
    """Ask the local model. An answer is shown only once it is recorded."""
    # It belongs to this question and these documents only.
    state = (question, tuple(d.sha256 for d in base.documents()), len(found.not_searched))
    if st.button("Answer with quotes (local model)", key="kb_ask"):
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
        st.session_state["answer"] = (state, answers.format_answer(answer))
    recorded = st.session_state.get("answer")
    if recorded and recorded[0] == state:
        st.text(recorded[1])
        st.caption("Each quote was checked word for word against its page. That does not show"
                   " that it answers the question: read the page.")


def show_search(base):
    question = st.text_input("Search the approved sources", key="kb_question")
    st.caption("This matches words, not meaning. Quotes and operators are read as plain words."
               " A match is not an answer: read the page.")
    if not question.strip():
        return
    found = base.search(question)
    for document in found.not_searched:
        st.warning("NOT SEARCHED: an approved document failed its check.")
        st.text(safe(f"{document.document}: {document.problem}"))
    if not found.results:
        st.text(answers.NOT_FOUND)
        return
    show_answer(base, question, found)
    st.caption("Pages found by the search:")
    for result in found.results:
        passage = "\n".join(f"  {safe(line)}" for line in result.passage.splitlines())
        st.text(f"{safe(answers.cite(result))}\n\n{passage}")


def attempt(done, action, *args, **kwargs):
    """Run a change to the checklist, then show the new state, or say why it failed."""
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
    st.text(format_checklist(state.items))
    documents = {d.document: d for d in book.base.documents()
                 if d.status == knowledge.CURRENT and not d.problem}
    waiting = {i.id: i for i in state.items if not i.verified}
    if waiting:
        st.subheader("Unverified items")
        st.dataframe([{"item": safe(i.text), "why": safe(i.why), "case type": safe(i.case_type),
                       "device type": safe(i.device_type), "document": i.document,
                       "page": i.page, "added by": safe(i.added_by),
                       "added (UTC)": local(i.added_at)} for i in waiting.values()],
                     hide_index=True)
        show_confirm(book, waiting, documents)
    show_add(book, documents)
    if state.items:
        st.subheader("Withdraw an item")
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
    st.subheader("Add an item")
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


def show_knowledge(base):
    try:
        search, checklist, sources, record = st.tabs(
            ["Search", "Checklist", "Sources", "Knowledge base log"])
        with search:
            show_search(base)
        with checklist:
            show_checklist(Checklist(base, answers.KEPT_ANSWERS))
        with sources:
            st.dataframe([{
                "document": d.document, "title": safe(d.title), "version": safe(d.version),
                "status": d.status, "check now": safe(d.problem or "matches"),
                "date": d.date, "source": safe(d.source), "licence": safe(d.licence),
                "pages": d.pages, "without text": ", ".join(map(str, d.without_text)),
                "SHA-256": d.sha256, "approved (UTC)": local(d.approved_at),
                "by": safe(d.approved_by)} for d in base.documents()], hide_index=True)
            show_sources(base)
        with record:
            show_entries(base.log.entries(), UTC)
    except TamperError as error:
        st.error("The knowledge base log failed its check. Nothing is shown.")
        st.text(safe(error))


def show_label(place, label):
    place.warning(f"{label}. Research prototype. It does not decide who is "
                  "responsible for anything, and claims no legal or standards compliance.")


def main():
    st.set_page_config(page_title="CaseLens", layout="wide")
    st.title("CaseLens")
    # There is no login, so no other computer or phone may open this.
    if st.get_option("server.address") != ADDRESS:
        st.error(f"CaseLens runs on {ADDRESS} only, so nothing is shown. Stop it, then start it"
                 f" with: streamlit run app.py --server.address {ADDRESS}")
        return
    label = st.empty()  # filled again once the kind of data is known
    show_label(label, "NO CASE OPEN")
    with st.sidebar:
        library = st.radio("View", ["Case", "Knowledge base"], key="view") != "Case"
        case_dir = st.text_input("Case folder", "data/sample_case", key="case_dir")
        case_id = st.text_input("Case id", "", key="case_id",
                                help="Letters, digits, '-' and '_'.")
        wanted = st.button("Import this folder", key="import")
    if library:
        show_label(label, "KNOWLEDGE BASE: approved reference documents, not case evidence")
    elif not case_id:
        st.info("Enter a case id on the left.")
        return
    try:
        settings = config.load_settings()
        conn, log_conn = connect(settings), connect(settings)
    except Exception as error:  # no .env, or the database is not reachable
        st.error("Cannot connect to the database.")
        st.text(safe(error))
        return
    try:
        if library:
            show_knowledge(knowledge.KnowledgeBase(
                CustodyLog(log_conn, knowledge.KNOWLEDGE_LOG, importer.ANCHOR_DIR),
                knowledge.SOURCES))
            return
        log = CustodyLog(log_conn, case_id, importer.ANCHOR_DIR)
        if wanted:
            run_import(conn, log, case_dir)
        review = load_review(conn, log, case_dir)
        if not review.custody and not review.events:
            st.info("Nothing has been imported for this case id yet.")
            return
        show_label(label, review.data_label)
        if review.problems:
            st.error("Checks failed. No findings are shown.")
            st.text("\n".join(safe(p) for p in review.problems))
        show_report(conn, log, case_dir, review)
        files, timeline, conflicts, speed, custody = st.tabs(
            ["Files and hashes", "Timeline", "Conflicts", "Speed check", "Custody log"])
        with files:
            show_files(review)
        with timeline:
            show_timeline(review)
        with conflicts:
            if review.problems:
                st.text("Withheld until the checks pass.")
            else:
                show_conflicts(review)
        with speed:
            if review.problems:
                st.text("Withheld until the checks pass.")
            else:
                show_speed(review, log, case_dir)
                review.custody = log.inspect()[0]  # include what was just recorded
        with custody:
            show_custody(review)
    except ValueError as error:  # for example a case id that is not allowed
        st.error("Cannot open the knowledge base." if library else "Cannot open this case.")
        st.text(safe(error))
    finally:
        conn.close()
        log_conn.close()


main()
