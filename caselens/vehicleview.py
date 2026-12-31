"""How the vehicle section looks. The map is also in the report, so it uses no colour of its own."""

from caselens import vehicles
from caselens.exhibitview import esc
from caselens.localtime import span

UNTIMED = "Without a time, so not placed in the order:"
# Also part of the report's style. A place with a record is a full dot, without one a ring.
MAP_STYLE = """
.cl-map { position: relative; max-width: 44rem; height: 20rem; border: 1px solid #000; margin: .5rem 0;
  break-inside: avoid; }
.cl-place { position: absolute; max-width: 45%; font-size: .8rem; line-height: 1.25; }
.cl-place strong, .cl-place span { display: block; overflow-wrap: anywhere; }
.cl-place i { position: absolute; top: .1rem; box-sizing: border-box; width: .8rem; height: .8rem;
  border: 2px solid #000; border-radius: 50%; }
.cl-place.cl-here i { border-width: .4rem; background: #000; }
.cl-place.cl-left { padding-left: 1.1rem; } .cl-place.cl-left i { left: 0; }
.cl-place.cl-right { padding-right: 1.1rem; text-align: right; } .cl-place.cl-right i { right: 0; }
"""
STYLE = MAP_STYLE + """
.cl-journey { list-style: none; margin: .5rem 0 !important; padding: 0 !important; color: #16252C;
  display: grid; gap: .5rem; max-width: 44rem; }
.cl-journey li { display: flex; gap: .7rem; align-items: center; margin: 0 !important; border: 1px solid #C3D0D5;
  border-radius: 6px; padding: .4rem .7rem; }
.cl-journey li.cl-gap { border-style: dashed; }
.cl-journey li > div { min-width: 0; overflow-wrap: anywhere; } .cl-journey strong { display: block; }
.cl-journey .cl-order { border: 1px solid #C3D0D5; border-radius: 6px; padding: .3rem .5rem; font-weight: 700;
  min-width: 2.4rem; text-align: center; }
.cl-journey .cl-small { font-size: .85rem; }
.cl-map { color: #16252C; background: #FFFFFF; border-color: #C3D0D5; border-radius: 6px; }
.cl-place i { border-color: #16252C; }
"""


def when(event, zone):
    if event.start_time is None:
        return "time not known"
    return f"{event.time_kind or 'kind not recorded'} {span(event.start_time, event.end_time, zone)}"


def gap_words(row, zone):
    if row.gap == vehicles.UNORDERED:
        return "The time ranges touch or overlap, so the order of these two is not known."
    return f"{span(row.start, row.end, zone)}: where it was is not known."


def map_html(places, records):
    """Every place of the map, with the numbers of the records there. No line joins two places.

    Positioned text and not an SVG, because Streamlit removes an SVG from the page.
    """
    marks = []
    for name, (x, y) in sorted(places.items()):
        here = [str(number) for number, e in records if e.location == name]
        words = f"record{'' if len(here) == 1 else 's'} {', '.join(here)}" if here else "no record"
        # The name goes towards the middle, so that it stays inside the picture.
        side, away = ("left", x) if x <= 50 else ("right", 100 - x)
        marks.append(f'<div class="cl-place cl-{side}{" cl-here" if here else ""}"'
                     f' style="{side}:{away * 0.9 + 2:.1f}%;top:{y * 0.8 + 3:.1f}%"><i></i>'
                     f"<strong>{esc(name)}</strong><span>{esc(words)}</span></div>")
    return f'<div class="cl-map">{"".join(marks)}</div>'


def journey_html(records, zone):
    rows = []
    for row in vehicles.journey(records):
        if row.event is None:
            rows.append(f'<li class="cl-gap"><div>{esc(gap_words(row, zone))}</div></li>')
            continue
        rows.append(_record(row.number, row.event, zone))
    if later := vehicles.untimed(records):
        rows.append(f'<li class="cl-gap"><div>{UNTIMED}</div></li>')
        rows += [_record(number, event, zone) for number, event in later]
    return f'<ol class="cl-journey">{"".join(rows)}</ol>'


def _record(number, event, zone):
    return (f'<li><span class="cl-order">{number}</span><div><strong>{esc(event.location or "Unknown place")}'
            f"</strong><div>{esc(when(event, zone))}</div><div>{esc(event.description)}</div>"
            f'<span class="cl-small">{esc(event.source_file)} line {event.source_line}</span></div></li>')
