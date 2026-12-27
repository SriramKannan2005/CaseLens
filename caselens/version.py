"""Which version of this code is running."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def software_version(root=ROOT):
    """The commit id of this code, or "unknown". Uncommitted changes are mentioned."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              encoding="utf-8", timeout=10, check=True).stdout.strip()

    try:
        # The code may sit inside another project's repository: that id would be wrong.
        if Path(git("rev-parse", "--show-toplevel")).resolve() != Path(root).resolve():
            return "unknown"
        commit = git("rev-parse", "HEAD")
        changed = git("status", "--porcelain", "--untracked-files=no")
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"
    return f"{commit} with uncommitted changes" if changed else commit
