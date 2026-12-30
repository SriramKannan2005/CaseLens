"""How the home screen is drawn: escaping, contrast, and what the colours may mean."""

import re

import pytest

from caselens import exhibitview, homeview
from caselens.homeview import BLUE, GREEN, TEAL, VIOLET, CaseCard, case_card_html, title


def luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    parts = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("name", [BLUE, TEAL, VIOLET, GREEN])
def test_text_is_readable_on_every_colour(name):
    strong, pale = name
    assert contrast(strong, "#FFFFFF") >= 4.5  # white on the colour, and the colour on white
    assert contrast(strong, pale) >= 4.5
    assert contrast("#16252C", pale) >= 7


def test_a_case_name_cannot_add_html_or_hide_characters():
    card = CaseCard("<img src=x onerror=alert(1)>\u202e", "case", "<b>x</b>", "passed", "Files and log passed")
    drawn = case_card_html(card)
    assert "<img" not in drawn and "<b>" not in drawn and "\u202e" not in drawn
    assert "&lt;img" in drawn


def test_every_status_has_words_and_amber_means_needs_explanation_only():
    for state in homeview.STATES:
        assert "Some words" in case_card_html(CaseCard("A", "case", "x", state, "Some words"))
    amber = exhibitview.AMBER[0]
    rules = [r for r in homeview.STYLE.split("}") if amber.lower() in r.lower()]
    assert rules and all("cl-s-explain" in r for r in rules)


def test_no_red_and_nothing_loaded_from_elsewhere():
    for colour in re.findall(r"#[0-9A-Fa-f]{6}", homeview.STYLE):
        red, green, blue = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
        amber = colour.upper() in {c.upper() for c in exhibitview.AMBER}
        assert amber or not (red > 150 and green < 100 and blue < 100), colour
    assert not re.search(r"url\((?!\"data:image/svg)", homeview.STYLE)


@pytest.mark.parametrize("case_id, words", [
    ("demo-20261230-124353-d7a3", "Demo d7a3"),
    ("exhibits-20261230-124353-307c", "Exhibits demo 307c"),
    ("kitchen-1", "kitchen-1"), ("demo-mine", "demo-mine")])
def test_demo_cases_get_a_short_name(case_id, words):
    assert title(case_id) == words
