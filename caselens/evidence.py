"""Evidence files: hash them on load, check the hash on every read.

Read evidence through read_evidence() only, so no read skips the check.
"""

import hashlib
import os
from pathlib import Path, PurePosixPath

from caselens.custody import TamperError

INGEST = "INGEST"


def _locate(case_dir, file_path):
    """Return (name as stored in the log, path on disk, whether a link redirects it).

    One file must have one name, spelled as it is on disk. A redirected path keeps
    the name that was asked for, so a link cannot choose which hash is checked.
    """
    relative = PurePosixPath(str(file_path).replace("\\", "/"))
    # Windows ignores a trailing dot or space, and ':' opens a stream of a file.
    if (not relative.parts or relative.is_absolute()
            or any(":" in part or part.endswith((".", " ")) for part in relative.parts)):
        raise ValueError(f"not a plain path inside the case folder: {file_path!r}")
    root = Path(case_dir).resolve()
    full = root.joinpath(*relative.parts)
    real = full.resolve()
    actual = real.relative_to(root).as_posix() if real.is_relative_to(root) else None
    linked = actual is None or not _same_name(actual, relative.as_posix())
    return (relative.as_posix() if linked else actual), full, linked


def _loaded(log):
    return [e for e in log.entries() if e.action == INGEST]


def _same_name(a, b):
    return os.path.normcase(a) == os.path.normcase(b)  # ignores case on Windows


def recorded_hash(log, case_dir, file_path):
    """The hash recorded when the file was loaded, or None if it never was."""
    return _hash_for(log, _locate(case_dir, file_path)[0])


def _hash_for(log, name):
    return next((e.file_hash for e in _loaded(log) if _same_name(e.file_path, name)), None)


def read_unloaded(case_dir, file_path):
    """Bytes of a file that is not in the custody log yet, for checking before loading."""
    name, full, linked = _locate(case_dir, file_path)
    if linked:
        raise ValueError(f"{name} goes through a link; load the file itself")
    return full.read_bytes()


def register_file(log, case_dir, file_path, actor, data=None):
    """Record a file's SHA-256 in the custody log. A file is loaded only once.

    Pass data to record exactly the bytes that were already read and checked.
    """
    name, full, linked = _locate(case_dir, file_path)
    if linked:
        raise ValueError(f"{name} goes through a link; load the file itself")
    for entry in _loaded(log):
        other = Path(case_dir) / entry.file_path
        # samefile also catches a second name for the same data (a hard link).
        if _same_name(entry.file_path, name) or (
                full.exists() and other.exists() and os.path.samefile(full, other)):
            raise ValueError(f"{name} is already in the custody log as {entry.file_path}")
    digest = hashlib.sha256(full.read_bytes() if data is None else data).hexdigest()
    log.append(actor, INGEST, name, digest)
    return digest


def read_evidence(log, case_dir, file_path):
    """Return the file's bytes, but only if they match the hash recorded on load."""
    name, full, linked = _locate(case_dir, file_path)
    recorded = _hash_for(log, name)
    if recorded is None:
        raise ValueError(f"{name} is not in the custody log")
    if linked:
        raise TamperError([f"{name} now leads to another file through a link"])
    try:
        data = full.read_bytes()
    except FileNotFoundError:
        raise TamperError([f"{name} is missing"]) from None
    # Hash the very bytes that are returned, so the file cannot change in between.
    if hashlib.sha256(data).hexdigest() != recorded:
        raise TamperError([f"{name} has changed since it was loaded"])
    return data
