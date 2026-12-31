"""How the added files are drawn. Every typed text and every text from a file is escaped."""

from caselens import documentchecks, imagechecks, videoscores
from caselens.caseview import esc, facts_html as pairs_html, item_html
from caselens.filechecks import FACTS
from caselens.localtime import UTC, local
from caselens.parse import OWN_EXPERIMENT, SIMULATED
from caselens.videofacts import MEANING, at, words

ACCEPTED = ("MP4, MOV or AVI video, up to 100 MB. JPEG or PNG image, up to 25 MB."
            " PDF, Word, Excel or PowerPoint document, up to 25 MB.")
ORIGINS = {SIMULATED: "A made-up, simulated file", OWN_EXPERIMENT: "My own experiment clip"}
LIMITS = ("What is read here describes the file. It is not a flag or a finding. For a video, the facts,"
          " bookmarks and extracted frames are in the report. What is checked in an image or a document"
          " is not.")


def _size(number):
    return f"{number / 1_000_000:.1f} MB" if number >= 1_000_000 else f"{number / 1000:.1f} kB"


def _by(entry):
    return f"Entry {entry.sequence}, by {entry.actor}, {local(entry.recorded)} {UTC}"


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


def _table(head, rows):
    return ('<table class="cl-table"><thead><tr>' + "".join(f"<th>{esc(h)}</th>" for h in head)
            + "</tr></thead><tbody>" + "".join(
                "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in rows)
            + "</tbody></table>")


def _small(*texts):
    return "".join(f'<p class="cl-small">{esc(text)}</p>' for text in texts)


def image_html(check):
    """The recorded scores of an image, always with both settings and their measured limits."""
    result = check.data["result"]
    unlike = (f"<p><strong>{esc(imagechecks.UNLIKE.format(result['unlike_photograph']))}</strong></p>"
              if result["unlike_photograph"] else "")
    rows = [(f"{name}: {rule}", place, unchanged, changed)
            for name, rule, place, unchanged, changed in imagechecks.rows(result)]
    return (f"<h3>Score of the image model: {result['score']:.2f}</h3>" + _small(imagechecks.SCORE) + unlike
            + _table(("Setting", "This image", "Unchanged photographs above it",
                      "Changed photographs above it"), rows)
            + _small(imagechecks.MEANING, imagechecks.MEASURED)
            + "<h3>What the file says about itself</h3>"
            + pairs_html(imagechecks.metadata(result), "exhibits") + _small(imagechecks.STORED)
            + _small(f"Model SHA-256 {result['model_sha256']}. ForensiX commit {result['forensix']}."
                     f" {_by(check)}."))


def frame_scores_html(check):
    """The recorded frame scores, marked experimental before any number, and with no total."""
    result = check.data["result"]
    rows = [(f"Frame {frame}, {at(seconds)}", *rest)
            for frame, seconds, *rest in videoscores.rows(result)]
    return (f"<h3>{esc(videoscores.LABEL)}</h3>" + _small(videoscores.MEANING)
            + _table(("Frame", "Score", "Strict setting", "Loose setting", "Like a photograph"), rows)
            + _small(videoscores.SETTINGS, videoscores.SAMPLED.format(videoscores.FRAMES),
                     f"Model SHA-256 {result['model_sha256']}. ForensiX commit {result['forensix']}."
                     f" {_by(check)}."))


def document_html(check):
    """The recorded indicators of a document, each beside an ordinary cause."""
    result = check.data["result"]
    rows, missing = documentchecks.rows(result), documentchecks.not_done(result)
    return ("<h3>Indicators in how the file is built</h3>" + _small(documentchecks.MEANING)
            + (_table(("Indicator", "An ordinary cause"), rows) if rows
               else f"<p>{esc(documentchecks.NONE)}</p>")
            + (f"<p>These parts of the check could not be completed, so they say nothing:"
               f" {esc(', '.join(missing))}.</p>" if missing else "")
            + _small(documentchecks.PICTURES,
                     f"ForensiX commit {result['forensix']}. {_by(check)}."))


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
