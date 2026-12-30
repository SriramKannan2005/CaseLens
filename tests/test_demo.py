"""Demos kept in a database and folders of their own."""

import dataclasses
import os
import subprocess
import sys
import uuid
from pathlib import Path

import mysql.connector
import pytest
from streamlit.testing.v1 import AppTest

from caselens import (answers, cases, config, demo, exhibits, importer, knowledge, scene)

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
# Every folder that some module keeps data in, found by looking and not from a list.
FOLDERS = """
import importlib, pkgutil
from pathlib import Path
import caselens
root = Path(caselens.__file__).resolve().parent.parent
for info in pkgutil.iter_modules(caselens.__path__):
    module = importlib.import_module("caselens." + info.name)
    for name, value in vars(module).items():
        if isinstance(value, Path) and value.is_relative_to(root) and value != root:
            where = value.relative_to(root).as_posix()
            if where.split("/")[0] in ("data", "docs"):
                print(module.__name__ + "." + name, where)
"""


def folders(**extra):
    env = {k: v for k, v in os.environ.items() if k != config.DEMO_SWITCH}
    done = subprocess.run([sys.executable, "-c", FOLDERS], cwd=ROOT, env={**env, **extra},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return dict(line.split() for line in done.stdout.splitlines())


def test_demo_mode_shares_no_data_folder_with_the_normal_mode():
    normal, demos = folders(), folders(**{config.DEMO_SWITCH: "1"})
    assert normal.keys() == demos.keys() and len(normal) >= 7
    assert all(where.startswith("data/demo_database") for where in demos.values())
    assert not any(where.startswith("data/demo_database") for where in normal.values())
    assert normal["caselens.exhibits.EXHIBITS"] == "data/exhibits"  # nothing has moved
    assert normal["caselens.importer.ANCHOR_DIR"] == "data/anchors"
    assert normal["caselens.knowledge.SOURCES"] == "docs/sources"


@pytest.fixture
def screen(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "load_settings", lambda path=None: dataclasses.replace(
        settings, database=settings.test_database))
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    monkeypatch.setattr(cases, "DEMOS", tmp_path / "demo")
    monkeypatch.setattr(knowledge, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "exhibits")
    return lambda: AppTest.from_file(APP, default_timeout=60).run()


def test_the_screen_says_which_database_is_open(screen, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    shown = screen()
    assert not shown.exception
    assert any("DEMO DATABASE" in c.value for c in shown.caption)
    shown.button(key="open_library").click().run()
    assert any("DEMO DATABASE" in c.value for c in shown.sidebar.caption)
    monkeypatch.setattr(config, "DEMO_MODE", False)
    shown = screen()
    assert not any("DEMO DATABASE" in c.value for c in shown.caption)
    assert any("python -m caselens.demo" in c.value for c in shown.caption)


def test_the_command_starts_the_screen_in_demo_mode_on_this_computer_only(
        settings, monkeypatch):
    started = []
    monkeypatch.setattr(demo, "problem", lambda: None)
    monkeypatch.setattr(subprocess, "call", lambda args, env: started.append((args, env)) or 0)
    assert demo.main() == 0
    (args, env), = started
    assert env[config.DEMO_SWITCH] == "1" and Path(args[args.index("run") + 1]) == Path(APP)
    assert args[args.index("--server.address") + 1] == "127.0.0.1"
    assert config.DEMO_SWITCH not in os.environ or os.environ[config.DEMO_SWITCH] != "1"


@pytest.mark.parametrize("error", [
    config.ConfigError("DEMO_DB_NAME is missing"),
    mysql.connector.Error("Unknown database"),
])
def test_without_the_demo_database_it_says_how_to_make_it_and_starts_nothing(
        monkeypatch, capsys, error):
    def fail(*_, **__):
        raise error
    monkeypatch.setattr(demo, "load_settings", fail)
    monkeypatch.setattr(subprocess, "call", fail)
    assert demo.main() == 1
    out = capsys.readouterr().out
    assert "setup_demo.sql" in out and "DEMO_DB_NAME=caselens_demo" in out


def test_the_tables_are_looked_for_in_the_demo_database(settings, monkeypatch):
    asked = []

    def load(demo_mode):
        asked.append(demo_mode)
        return dataclasses.replace(settings, database=settings.test_database)
    monkeypatch.setattr(demo, "load_settings", load)
    assert demo.problem() is None and asked == [True]
