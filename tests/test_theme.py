"""The look of the screen: what is hidden, and what must always be in view."""

import tomllib
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent


def test_the_deploy_button_is_hidden_and_nothing_is_loaded_from_elsewhere():
    text = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert tomllib.loads(text)["client"]["toolbarMode"] == "viewer"
    for source in (text, (ROOT / "app.py").read_text(encoding="utf-8")):
        assert "http:" not in source and "https:" not in source


def test_the_data_label_stays_in_view_while_scrolling():
    screen = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    style = " ".join(h.proto.body for h in screen.get("html"))
    assert ".st-key-data_label" in style and "position: sticky" in style
