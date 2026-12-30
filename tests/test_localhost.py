"""CaseLens runs on this computer's own address only, wherever it is started from."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app.py"
SCREEN = """
import sys
from streamlit.testing.v1 import AppTest
screen = AppTest.from_file(sys.argv[1], default_timeout=60).run()
print([e.value for e in screen.error], len(screen.button) > 0, len(screen.exception))
"""


def environment(**changes):
    kept = {k: v for k, v in os.environ.items() if not k.startswith("STREAMLIT_")}
    return {**kept, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", **changes}


def screen_from(folder, **changes):
    done = subprocess.run([sys.executable, "-c", SCREEN, str(APP)], cwd=folder, timeout=90,
                          env=environment(**changes), capture_output=True, text=True,
                          encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize("address", ["0.0.0.0", "192.168.1.5", "::", "localhost", None])
def test_nothing_is_shown_on_any_other_address(tmp_path, address):
    # With no address at all, Streamlit listens on every network.
    changes = {} if address is None else {"STREAMLIT_SERVER_ADDRESS": address}
    shown = screen_from(tmp_path, **changes)
    assert "CaseLens runs on 127.0.0.1 only" in shown and shown.strip().endswith("] False 0")


def test_it_opens_on_this_computers_own_address(tmp_path):
    shown = screen_from(tmp_path, STREAMLIT_SERVER_ADDRESS="127.0.0.1")
    assert shown.strip() == "[] True 0"


def test_started_from_another_folder_it_listens_on_this_computer_only(tmp_path):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    out = tmp_path / "out.txt"
    with out.open("w") as file:
        server = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", str(APP), "--server.headless", "true",
             "--server.port", str(port)], cwd=tmp_path, env=environment(), stdout=file,
            stderr=subprocess.STDOUT)
    try:
        for _ in range(120):
            if "started on" in out.read_text() or server.poll() is not None:
                break
            time.sleep(0.5)
        assert f"started on 127.0.0.1:{port}" in out.read_text()
    finally:
        server.kill()
        server.wait()
