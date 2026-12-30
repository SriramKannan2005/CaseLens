"""A draft forwarding letter for one submission, as a PDF.

It holds only what was recorded in the case. Whatever is missing reads "not recorded".
It is not an official form, and nobody has signed it. Its SHA-256 goes into the custody log.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from caselens import lab
from caselens.lab import NO_QUESTION, NOT_RECORDED
from caselens.labview import when
from caselens.localtime import UTC, local
from caselens.printing import make_pdf
from caselens.report import POLICY, STYLE, _bullets, _p, _table, _text
from caselens.review import load_review
from caselens.version import software_version

ACTION = "LETTER"
TITLE = "DRAFT FORWARDING LETTER"
SOURCE = ("Based on Guidelines for Forwarding Crime Exhibits, Forensic Science Laboratory,"
          " Government of NCT of Delhi, pages 13 and 45. Not an official form. No compliance is"
          " claimed.")
EXHIBITS = (10, 25, 26, 17, 12, 10)
ASKED = (14, 86)


@dataclass(frozen=True)
class Letter:
    data: bytes
    sha256: str
    built_at: datetime
    submission: int  # its number in the case


def _field(label, value):
    return f"{label}: {value or NOT_RECORDED}"


def _exhibit(exhibit, sent):
    collected = next(e for e in exhibit.current() if e.kind == "collected")
    time = (f"{local(collected.at, exhibit.zone).removesuffix(':00')} {exhibit.zone}"
            if collected.at else f"time {NOT_RECORDED}")
    return (exhibit.number, f"{exhibit.type}: {exhibit.description}",
            f"{exhibit.place}, by {collected.name_of('giver')}", time, exhibit.packaging,
            lab.seal_at(exhibit, sent.at) or NOT_RECORDED)


def _asked(exhibit, state):
    lines = [f"{state.number(q)}. {q.data['text']}" for q in state.questions(exhibit.id)]
    return exhibit.number, " ".join(lines or [NO_QUESTION]) + (
        " Marked for DNA examination." if exhibit.dna else "")


def render(review, sent, commit, built_at):
    state, data = review.lab, sent.data
    held = [e for i in data["exhibits"] for e in review.exhibits.exhibits if e.id == i]
    labels = lab.LETTER_FIELDS
    given = {name: _field(labels[name], data[name]) for name in labels}
    body = [
        _p(f"To: The Director, {data['laboratory'] or f'laboratory {NOT_RECORDED}'}"),
        _bullets([given["memo"], _field("Date of submission", when(sent) if sent.at else ""),
                  given["case_ref"], given["station"], given["officer"], given["authority"]]),
        _p("The exhibits below are listed for examination."),
        "<h2>Exhibits</h2>",
        _table(("exhibit", "what it is", "where and by whom collected", "time collected",
                "packaging", "seal number"), [_exhibit(e, sent) for e in held], EXHIBITS),
        _p("The seal number is the one recorded at the time of submission. The seal impression has"
           " to be attached: CaseLens keeps no impression."),
        "<h2>Examination asked for</h2>",
        _table(("exhibit", "questions"), [_asked(e, state) for e in held], ASKED),
        "<h2>Enclosures</h2>",
        _bullets(f"{e}: {'ticked as attached' if e in data['enclosures'] else NOT_RECORDED}"
                 for e in lab.ENCLOSURES),
        "<h2>Signature and stamp</h2>",
        _p(f"Forwarding authority: {data['authority'] or NOT_RECORDED}. This draft is not signed."
           " Signature and stamp:"),
        '<p style="height: 18mm; border-bottom: 1px solid #000; width: 70mm"></p>',
        "<h2>About this draft</h2>",
        _p(SOURCE),
        _p("The guidance on page 13 covers poisoning cases, and page 45 is general. Other"
           " laboratories may ask for something else."),
        _p(f"Names and references are as typed. {lab.NOT_VERIFIED}"),
        _p(f"Submission {state.number(sent)}, custody log entry {sent.sequence}, entered by"
           f" {sent.actor}. Software commit: {commit}")]
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"{POLICY}<title>{TITLE} {_text(review.case_id)}</title><style>{STYLE}</style></head>"
        '<body><table class="page"><thead><tr><th><div class="banner">'
        f"<strong>{_text(review.data_label)}. {TITLE}</strong>"
        + _p(f"Case {review.case_id}. Built {local(built_at)} {UTC}. Not an official form. Not"
             " signed. Research prototype.")
        + f"</div></th></tr></thead><tbody><tr><td>{''.join(body)}</td></tr></tbody></table>"
        "</body></html>\n")


def build_letter(conn, log, case_dir, submission, actor):
    """Check everything, build the draft and record its hash. submission: its log entry."""
    actor = lab.plain(actor, "your name", lab.MAX_NAME)
    review = load_review(conn, log, case_dir)
    if review.problems:
        raise ValueError("no letter can be built while the case's checks fail")
    sent = next((e for e in (review.lab.current(lab.SUBMISSION) if review.lab else ())
                 if e.sequence == submission), None)
    if sent is None:
        raise ValueError("there is no such submission, or it has been corrected")
    built_at = datetime.now(timezone.utc)
    data = make_pdf(render(review, sent, software_version(), built_at).encode("utf-8"),
                    [review.data_label, TITLE])
    if log.entries()[-1].entry_hash != review.custody[-1].entry_hash:
        raise ValueError("the custody log changed while the letter was built; build it again")
    digest = hashlib.sha256(data).hexdigest()
    log.append(actor, ACTION, None, digest)
    return Letter(data, digest, built_at, review.lab.number(sent))


def file_name(case_id, made):
    return (f"caselens-draft-letter-{case_id}-{made.submission}-"
            f"{made.built_at:%Y%m%dT%H%M%SZ}.pdf")
