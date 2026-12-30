"""ForensiX runs apart from CaseLens, offline, and CaseLens works without it."""

import re
import subprocess
from pathlib import Path

import numpy
import pytest

from caselens import forensix
from caselens.filechecks import png

ROOT = Path(__file__).resolve().parent.parent
here = pytest.mark.skipif(bool(forensix.missing()), reason="ForensiX is not set up on this computer")


def grain(seed=1, size=(240, 320)):
    """Made-up noise on a slope: not a picture of anything."""
    noise = numpy.random.default_rng(seed).normal(0, 12, (*size, 3))
    slope = numpy.linspace(0, 200, size[0])[:, None, None]
    return png(numpy.clip(slope + noise, 0, 255).astype(numpy.uint8))


def test_without_its_environment_or_model_it_says_so_and_runs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(forensix, "FOLDER", tmp_path)
    with pytest.raises(forensix.Unavailable, match="Everything else works"):
        forensix.run(forensix.IMAGE, [(b"x", ".png")])
    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    (tmp_path / forensix.PYTHON).write_bytes(b"")
    with pytest.raises(forensix.Unavailable, match="model file is not on this computer"):
        forensix.run(forensix.IMAGE, [(b"x", ".png")])
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "model.pt").write_bytes(b"another model")
    with pytest.raises(forensix.Unavailable, match="limits were measured with"):
        forensix.run(forensix.IMAGE, [(b"x", ".png")])


def test_the_copy_holds_no_model_call_no_key_and_no_model_in_git():
    text = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "forensix").rglob("*.py")
                     if ".venv" not in p.parts)
    imports = re.findall(r"^\s*(?:from|import) +([\w.]+)", text, re.M)
    used = {name.split(".")[0] for name in imports}
    assert not used & {"requests", "httpx", "specialists", "openai", "anthropic", "google", "supabase",
                       "dotenv", "ollama"}
    assert not re.search(r"sk-[A-Za-z0-9_-]{16}|AIza[\w-]{30}|eyJ[\w-]{20}|-----BEGIN", text)
    listed = subprocess.run(["git", "ls-files", "forensix"], cwd=ROOT, capture_output=True,
                            text=True).stdout.split()
    assert listed and not [f for f in listed if f.endswith((".pt", ".env")) or ".venv" in f]


def test_caselens_never_imports_forensix_itself():
    for path in [ROOT / "app.py", *(ROOT / "caselens").glob("*.py")]:
        assert not re.search(r"^\s*(from|import) (image_pipeline|document_pipeline|core|torch|cv2.dnn)\b",
                             path.read_text(encoding="utf-8"), re.M), path


@here
def test_an_image_gives_scores_and_never_a_verdict_and_a_bad_one_costs_only_itself():
    good, bad = forensix.run(forensix.IMAGE, [(grain(), ".png"), (b"not a picture", ".png")])
    assert 0 <= good["score"] <= 1 and {"above_strict", "above_loose"} <= set(good)
    assert good["above_loose"] or not good["above_strict"]  # the settings are nested
    assert not re.search("verdict|authentic|gps", str(good), re.I)
    assert (good["metadata"]["image_width"], good["metadata"]["image_height"]) == (320, 240)
    assert bad["error"] and "Temp" not in bad["error"]
    assert forensix.run(forensix.IMAGE, [(grain(), ".png")])[0] == good  # the same every time


@here
def test_no_verdict_is_left_in_a_log_file():
    log = forensix.FOLDER / "outputs" / "logs" / "forensix.log"
    before = log.read_bytes() if log.exists() else None
    forensix.run(forensix.IMAGE, [(grain(), ".png")])
    assert (log.read_bytes() if log.exists() else None) == before


@here
def test_nothing_in_its_process_can_open_a_connection():
    code = ("import runpy, socket\n"
            f"runpy.run_path({str(ROOT / 'forensix' / 'caselens_run.py')!r}, run_name='x')\n"
            "try: socket.create_connection(('127.0.0.1', 9))\n"
            "except OSError as e: print(e)\n"
            "try: socket.socket().connect(('127.0.0.1', 9))\n"
            "except OSError as e: print(e)\n")
    done = subprocess.run([forensix.FOLDER / forensix.PYTHON, "-I", "-c", code], capture_output=True,
                          text=True)
    assert done.stdout.count("network access is switched off") == 2, done.stderr


@here
def test_a_file_that_unpacks_to_more_than_the_memory_limit_is_an_error_not_a_crash(tmp_path):
    code = ("import runpy\n"
            f"run = runpy.run_path({str(ROOT / 'forensix' / 'caselens_run.py')!r}, run_name='x')\n"
            "run['limit_memory'](200 * 1024 ** 2)\n"
            "print(len(bytes(1024 ** 2)))\n"
            "try: bytes(400 * 1024 ** 2)\n"
            "except MemoryError: print('refused')\n")
    done = subprocess.run([forensix.FOLDER / forensix.PYTHON, "-I", "-c", code], capture_output=True,
                          text=True)
    assert done.stdout.split() == ["1048576", "refused"], done.stderr


def test_a_run_that_dies_or_says_nothing_is_reported(tmp_path, monkeypatch):
    class Done:
        returncode = 1
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "_check_model", lambda: None)
    monkeypatch.setattr(forensix.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(forensix.Unavailable, match="without a result"):
        forensix.run(forensix.IMAGE, [(b"x", ".png")])


def test_no_setting_or_password_reaches_its_process(monkeypatch):
    seen = {}

    def run(*_args, **options):
        seen.update(options["env"])
        raise OSError
    monkeypatch.setenv("DB_PASSWORD", "made-up")
    monkeypatch.setattr(forensix, "missing", lambda: "")
    monkeypatch.setattr(forensix, "_check_model", lambda: None)
    monkeypatch.setattr(forensix.subprocess, "run", run)
    with pytest.raises(forensix.Unavailable, match="could not be started"):
        forensix.run(forensix.IMAGE, [(b"x", ".png")])
    assert "SYSTEMROOT" in seen and "DB_PASSWORD" not in seen and set(seen) <= set(forensix.KEEP)
