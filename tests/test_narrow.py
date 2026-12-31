"""The style rules for narrow windows. They were measured in a browser at 390, 768 and 1000 pixels."""

import re

from caselens import caseview, exhibitview, homeview, labview

PHONE = 316 / 16  # rem: what is left for the page in a window of 390 pixels


def test_no_grid_asks_for_more_width_than_a_phone_window_has():
    styles = "".join(m.STYLE for m in (caseview, exhibitview, homeview, labview))
    assert not [w for w in re.findall(r"minmax\((\d+)rem", styles) if int(w) > PHONE]


def test_the_step_bar_wraps_before_its_words_are_broken():
    block = caseview.STYLE.split("@media (max-width: 1150px)")[1].split("@media")[0]
    assert ".st-key-steps" in block and "flex-wrap: wrap" in block


def test_the_timeline_keeps_its_width_and_scrolls():
    chart, lane = (caseview.STYLE.split(f"\n{name} {{")[1].split("}")[0] for name in (".cl-chart", ".cl-lane"))
    assert "overflow-x: auto" in chart and "min-width: 44rem" in lane and "max(100cqw, 44rem)" in lane
