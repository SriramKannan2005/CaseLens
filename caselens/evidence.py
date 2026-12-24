"""Evidence files: hash them on load, check the hash on every read.

Read evidence through read_evidence() only, so no read skips the check.
"""

import hashlib
from pathlib import Path, PurePosixPath

from caselens.custody import TamperError

INGEST = "INGEST"


def _locate(case_dir, file_path):
    """Return (path as stored in the log, path on disk), staying inside case_dir."""
    relative = PurePosixPath(str(file_path).replace("\\", "/"))
    if (not relative.parts or relative.is_absolute() or ".." in relative.parts
            or ":" in relative.parts[0]):
        raise ValueError(f"not a path inside the case folder: {file_path!r}")
    full = Path(case_dir).joinpath(*relative.parts)
    if not full.resolve().is_relative_to(Path(case_dir).resolve()):  # links
        raise ValueError(f"not a path inside the case folder: {file_path!r}")
    return relative.as_posix(), full


def _recorded_hash(log, name):
    return next((e.file_hash for e in log.entries()
                 if e.action == INGEST and e.file_path == name), None)


def register_file(log, case_dir, file_path, actor):
    """Record a file's SHA-256 in the custody log. A file is loaded only once."""
    name, full = _locate(case_dir, file_path)
    if _recorded_hash(log, name):
        raise ValueError(f"{name} is already in the custody log")
    digest = hashlib.sha256(full.read_bytes()).hexdigest()
    log.append(actor, INGEST, name, digest)
    return digest


def read_evidence(log, case_dir, file_path):
    """Return the file's bytes, but only if they match the hash recorded on load."""
    name, full = _locate(case_dir, file_path)
    recorded = _recorded_hash(log, name)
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
