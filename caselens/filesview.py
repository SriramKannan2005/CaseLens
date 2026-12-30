"""How the added files are drawn. Every typed text and every text from a file is escaped."""

from caselens.caseview import esc, facts_html as pairs_html, item_html
from caselens.filechecks import FACTS
from caselens.localtime import UTC, local
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.videofacts import MEANING, words

ACCEPTED = "MP4, MOV or AVI video, up to 100 MB"
ORIGINS = {SIMULATED: "A made-up, simulated file", OWN_EXPERIMENT: "My own experiment clip"}
LIMITS = ("What is read here is a description of the file. It is not a flag, a score or a finding, and"
          " it is not in the report.")


def _size(number):
    return f"{number / 1_000_000:.1f} MB" if number >= 1_000_000 else f"{number / 1000:.1f} kB"


def _by(entry):
    return f"Entry {entry.sequence}, by {entry.actor}, {local(entry.recorded)} {UTC}"


def at(seconds):
    return "time not stored" if seconds is None else f"{seconds:.3f} s"


def card_html(file, review):
    data = file.entry.data
    exhibit = next((e for e in review.exhibits.exhibits if e.id == data["exhibit"]),
                   None) if review.exhibits else None
    lines = [data["origin"], f"{file.kind}, {_size(data['size'])}",
             "Exhibit: " + (exhibit.number if exhibit else "none recorded"),
             data["note"], f"SHA-256 {file.sha256}", _by(file.entry)]
    return item_html("exhibits", "file", file.name, lines, "passed", "Same as when it was added")


def _list(lines):
    return '<ul class="cl-lablist">' + "".join(f"<li>{line}</li>" for line in lines) + "</ul>"


def facts_html(check):
    """The recorded facts of a video."""
    facts = check.data["result"]
    parts = [f"<h3>What the file says about itself: {esc(facts['container']['format'])}</h3>",
             pairs_html(facts["container"]["facts"], "exhibits")]
    for heading, short, lines, note in words(facts):
        parts.append(f"<h3>{esc(heading)}: {esc(short)}</h3>")
        if lines:
            parts.append(_list(esc(line) for line in lines))
        if note:
            parts.append(f'<p class="cl-small">{esc(note)}</p>')
    return "".join(parts) + f'<p class="cl-small">{esc(MEANING)} {esc(_by(check))}.</p>'


def frame_name(file, number):
    times = file.latest(FACTS).data["result"]["times"]
    return f"Frame {number}, {at(times[number] if times else None)}"


def bookmarks_html(file):
    lines = []
    for mark in file.bookmarks:
        gone = file.unmarked.get(mark.sequence)
        lines.append(
            f"<strong>Frame {mark.data['frame']}, {at(mark.data['seconds'])}</strong>"
            f"<div>{esc(mark.data['note'])}</div><span class=\"cl-small\">{esc(_by(mark))}</span>"
            + (f"<div>Taken back: {esc(gone.data['why'])}</div><span class=\"cl-small\">"
               f"{esc(_by(gone))}</span>" if gone else ""))
    return _list(lines)


def frames_html(file):
    return _list(
        f"<strong>Frame {f.data['frame']}, {at(f.data['seconds'])}</strong>"
        f"<div class=\"cl-small\">PNG, SHA-256 {esc(f.data['sha256'])}. {esc(_by(f))}</div>"
        for f in file.frames)
