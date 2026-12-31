"""Back up the exhibit, scene and lab files and the added files, and check a backup.

    python -m caselens.backup make E:/caselens-backups
    python -m caselens.backup check E:/caselens-backups/caselens-backup-20261230T101500Z

The files in data/exhibits, data/scenes, data/lab and data/files are named in the custody log, and a case
fails its checks if one is lost. Nothing here changes or removes any of them. A
backup is always a new folder. The check only reads.
"""

import argparse
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import mysql.connector

from caselens import exhibits, filechecks, lab, scene, vehicles
from caselens.config import ConfigError, load_settings
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.evidence import read_unloaded
from caselens.importer import ANCHOR_DIR, EXHIBIT_PREFIX, FILE_PREFIX, LAB_PREFIX, SCENE_PREFIX, VEHICLE_PREFIX
from caselens.parse import safe

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "backup.json"  # every file with its SHA-256, written last
UNFINISHED = "-UNFINISHED"
PREFIXES = {EXHIBIT_PREFIX: "exhibits", SCENE_PREFIX: "scenes", LAB_PREFIX: "lab",
            FILE_PREFIX: "files", VEHICLE_PREFIX: "vehicles"}
HOLDS = ("It holds data/exhibits, data/scenes, data/lab and data/files only. It does not hold the database,"
         " data/anchors or the folders that cases were imported from. A case needs those too.")


def _folders():
    return {"exhibits": exhibits.EXHIBITS, "scenes": scene.SCENES, "lab": lab.LABS,
            "files": filechecks.FILES, "vehicles": vehicles.VEHICLES}


@dataclass
class Made:
    folder: Path
    files: int


@dataclass
class Checked:
    files: int = 0
    compared: int = 0  # custody log entries whose file is in the backup and matches
    newer: int = 0  # entries made after the backup
    problems: list = field(default_factory=list)


def _put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:  # never over another file
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def make(destination):
    """Copy these folders into a new folder under destination."""
    destination = Path(destination).resolve()
    if any(destination.is_relative_to(Path(p).resolve()) for p in (ROOT, *_folders().values())):
        raise ValueError("choose a folder outside the project, best on another drive: a backup"
                         " inside it is lost together with it")
    made_at = datetime.now(timezone.utc)
    names = [(top, folder, path.relative_to(folder).as_posix())
             for top, folder in _folders().items() if folder.is_dir()
             for path in sorted(folder.rglob("*")) if path.is_file()]
    if not names:
        raise ValueError("there is nothing to back up: no exhibit, scene or lab files were found")
    final = destination / f"caselens-backup-{made_at:%Y%m%dT%H%M%S%fZ}"
    working = final.with_name(final.name + UNFINISHED)
    working.mkdir(parents=True)
    listed = {}
    for top, folder, name in names:
        data = read_unloaded(folder, name)
        _put(working / top / name, data)
        listed[f"{top}/{name}"] = hashlib.sha256(data).hexdigest()
    _put(working / MANIFEST, json.dumps(
        {"made_at": made_at.isoformat(), "files": listed}, ensure_ascii=False,
        indent=1).encode("utf-8"))
    for attempt in range(20):
        try:
            os.replace(working, final)
            break
        except PermissionError:  # a virus scanner may still be reading the new files
            if attempt == 19:
                raise
            time.sleep(0.25)
    return Made(final, len(listed))


def _listed(folder):
    """(time made, {file: hash}) as written when the backup was made."""
    if folder.name.endswith(UNFINISHED) or not (folder / MANIFEST).is_file():
        raise ValueError("this is not a finished backup")
    try:
        record = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        made_at, files = datetime.fromisoformat(record["made_at"]), dict(record["files"])
        if not files or made_at.tzinfo is None:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"{MANIFEST}, the list of files, cannot be read or was changed") from None
    return made_at, files


def check(folder, conn=None, anchor_dir=ANCHOR_DIR, cases=None):
    """Compare a backup with its own list and, if conn is given, with the custody logs.

    The list shows that the copy is as it was made. Only the custody log can show that
    the files were right when they were copied, and that none was already missing.
    """
    folder, result = Path(folder), Checked()
    try:
        made_at, listed = _listed(folder)
    except ValueError as error:
        result.problems.append(str(error))
        return result
    good = {}
    for name, digest in listed.items():
        try:
            if name.split("/")[0] not in _folders():
                raise ValueError(f"{name} does not belong in a backup")
            found = hashlib.sha256(read_unloaded(folder, name)).hexdigest()
        except FileNotFoundError:
            result.problems.append(f"{name} is missing")
            continue
        except (OSError, ValueError) as error:
            result.problems.append(str(error))
            continue
        if found != digest:
            result.problems.append(f"{name} has changed since the backup was made")
        else:
            good[name] = digest
    result.files = len(good)
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        name = path.relative_to(folder).as_posix()
        if name != MANIFEST and name not in listed:
            result.problems.append(f"{name} is not in the list")
    if conn is not None:
        for case_id in _cases(conn) if cases is None else cases:
            _compare(result, CustodyLog(conn, case_id, anchor_dir), listed, good, made_at)
    return result


def _cases(conn):
    with conn.cursor() as cursor:
        cursor.execute("SELECT DISTINCT case_id FROM custody_log WHERE "
                       + " OR ".join(["LEFT(`action`, %s) = %s"] * len(PREFIXES))
                       + " ORDER BY case_id", [v for p in PREFIXES for v in (len(p), p)])
        return [row[0] for row in cursor.fetchall()]


def _compare(result, log, listed, good, made_at):
    entries, problems = log.inspect()
    where = f"custody log entry {{}} of case {log.case_id}"
    if problems:
        result.problems.append(f"the custody log of case {log.case_id} fails its check, so its"
                               f" files cannot be compared: {'; '.join(problems)}")
        return
    for entry in entries:
        top = next((t for p, t in PREFIXES.items() if entry.action.startswith(p)), None)
        if top is None or entry.file_path is None:
            continue
        name = f"{top}/{log.case_id}/{entry.file_path}"
        if good.get(name) == entry.file_hash:
            result.compared += 1
        elif name in good:
            result.problems.append(f"{name} differs from {where.format(entry.sequence)}")
        elif name not in listed:  # a listed one was reported above
            if entry.timestamp > made_at:
                result.newer += 1
            else:
                result.problems.append(f"the backup has no file for {where.format(entry.sequence)}")


def main(argv=None, settings=None, anchor_dir=ANCHOR_DIR, cases=None):
    parser = argparse.ArgumentParser(description="Back up exhibit, scene and lab files, or check one.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("make", help="copy the files into a new folder").add_argument("folder")
    checking = commands.add_parser("check", help="check a backup")
    checking.add_argument("folder")
    checking.add_argument("--files-only", action="store_true",
                          help="do not compare with the custody logs in the database")
    args = parser.parse_args(argv)
    if args.command == "make":
        try:
            made = make(args.folder)
        except (OSError, ValueError) as error:
            print(f"No backup was made: {safe(error)}")
            return 1
        print(f"Backed up {made.files} files to {made.folder}\n{HOLDS}\n"
              f"Now check it: python -m caselens.backup check \"{made.folder}\"")
        return 0
    conn = None
    try:
        if not args.files_only:
            conn = connect(settings or load_settings())
        result = check(args.folder, conn, anchor_dir, cases)
    except (ConfigError, OSError, ValueError, mysql.connector.Error) as error:
        print(f"BACKUP NOT CHECKED: {safe(error)}")
        return 1
    finally:
        if conn is not None:
            conn.close()
    print("BACKUP CHECK FAILED" if result.problems else "BACKUP CHECK PASSED")
    for problem in result.problems:
        print(f"  {safe(problem)}")
    print(f"{result.files} files are as they were when the backup was made.")
    if args.files_only:
        print("NOT COMPARED WITH THE CUSTODY LOG, so a file that was already wrong when it was"
              " copied would not show.")
    else:
        print(f"{result.compared} custody log entries match their file in the backup."
              f" {result.newer} entries are newer than the backup and not in it.")
    print(HOLDS)
    return 1 if result.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
