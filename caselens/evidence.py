"""Evidence files: hash them on load, check the hash on every read.

Read evidence through read_evidence() only, so no read skips the check.
"""

import hashlib
import os
from pathlib import Path, PurePosixPath

from caselens.custody import TamperError

INGEST = "INGEST"


def _locate(case_dir, file_path):
    """Return (name as stored in the log, path on disk), staying inside case_dir.

    One file must have one name. The name comes from the resolved path, so links
    and other letter case give the name the file really has on disk.
    """
    relative = PurePosixPath(str(file_path).replace("\\", "/"))
    # Windows ignores a trailing dot or space, and ':' opens a stream of a file.
    if (not relative.parts or relative.is_absolute()
            or any(":" in part or part.endswith((".", " ")) for part in relative.parts)):
        raise ValueError(f"not a plain path inside the case folder: {file_path!r}")
    root = Path(case_dir).resolve()
    full = root.joinpath(*relative.parts).resolve()
    if not full.is_relative_to(root):
        raise ValueError(f"not a path inside the case folder: {file_path!r}")
    return full.relative_to(root).as_posix(), full


def _loaded(log):
    return [e for e in log.entries() if e.action == INGEST]


def _same_name(a, b):
    return os.path.normcase(a) == os.path.normcase(b)  # ignores case on Windows


def register_file(log, case_dir, file_path, actor):
    """Record a file's SHA-256 in the custody log. A file is loaded only once."""
    name, full = _locate(case_dir, file_path)
    for entry in _loaded(log):
        other = Path(case_dir) / entry.file_path
        # samefile also catches a second name for the same data (a hard link).
        if _same_name(entry.file_path, name) or (
                full.exists() and other.exists() and os.path.samefile(full, other)):
            raise ValueError(f"{name} is already in the custody log as {entry.file_path}")
    digest = hashlib.sha256(full.read_bytes()).hexdigest()
    log.append(actor, INGEST, name, digest)
    return digest


def read_evidence(log, case_dir, file_path):
    """Return the file's bytes, but only if they match the hash recorded on load."""
    name, full = _locate(case_dir, file_path)
    recorded = next((e.file_hash for e in _loaded(log)
                     if _same_name(e.file_path, name)), None)
    if recorded is None:
        raise ValueError(f"{name} is not in the custody log")
    try:
        data = full.read_bytes()
    except FileNotFoundError:
        raise TamperError([f"{name} is missing"]) from None
    # Hash the very bytes that are returned, so the file cannot change in between.
    if hashlib.sha256(data).hexdigest() != recorded:
        raise TamperError([f"{name} has changed since it was loaded"])
    return data
