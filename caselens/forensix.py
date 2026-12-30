"""Run the copied ForensiX pipelines, in their own process and their own Python environment.

CaseLens starts it and waits for it, so there is only one app to run. Nothing of ForensiX is
imported here. If its environment or its model is not on this computer, CaseLens says so and
everything else works as before. It needs no network and is given none.
"""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "forensix"
PYTHON = Path(".venv") / "Scripts" / "python.exe"
SOURCE = "1b079a31203accaeea43fa81523e02460bc407b0"  # the ForensiX commit that was copied
# The error rates that are shown were measured with exactly this file, so no other one is used.
MODEL_SHA256 = "9bae37616f0a2ec8552121ee7113dbf473a0c160820907c1390b4336d2502397"
TIMEOUT = 300  # seconds
IMAGE, DOCUMENT = "image", "document"
NOT_HERE = "ForensiX is not set up on this computer. See forensix/README.md. Everything else works."
KEEP = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS")


class Unavailable(ValueError):
    """ForensiX cannot run here, or gave no result."""


def missing():
    """Why it cannot run here, or ""."""
    if not (FOLDER / PYTHON).is_file():
        return NOT_HERE
    return "" if (FOLDER / "models" / "model.pt").is_file() else (
        "The ForensiX model file is not on this computer. See forensix/README.md.")


def _check_model():
    if hashlib.sha256((FOLDER / "models" / "model.pt").read_bytes()).hexdigest() != MODEL_SHA256:
        raise Unavailable("the ForensiX model file is not the one that the limits were measured with,"
                          " so it was not used")


def run(task, files):
    """[result, ...] for files given as (bytes, ending), in the same order."""
    if why := missing():
        raise Unavailable(why)
    if task == IMAGE:
        _check_model()
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for n, (data, ending) in enumerate(files):
            paths.append(os.path.join(folder, f"file{n}{ending}"))  # the real name is not passed on
            Path(paths[-1]).write_bytes(data)
        job, output = Path(folder, "job.json"), Path(folder, "result.json")
        job.write_text(json.dumps({"task": task, "files": paths}), encoding="utf-8")
        try:
            done = subprocess.run(
                [FOLDER / PYTHON, "-I", FOLDER / "caselens_run.py", job, output], cwd=folder,
                env={k: os.environ[k] for k in KEEP if k in os.environ}, capture_output=True,
                timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise Unavailable("ForensiX took too long, so it was stopped") from None
        except OSError:
            raise Unavailable("ForensiX could not be started") from None
        try:
            results = json.loads(output.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Unavailable("ForensiX stopped without a result") from None
    if done.returncode or len(results) != len(files):
        raise Unavailable("ForensiX stopped without a result")
    return results
