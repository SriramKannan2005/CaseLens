"""What a scene record and the exhibits share: entries in the case's custody log, each with
its details in a file whose hash is in the entry."""

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone

from caselens.answers import keep
from caselens.evidence import read_unloaded
from caselens.importer import ImportInProgress, only_one_change


def read_files(entries, folder, name, problems, apply):
    """Check every entry's file against its hash and pass good ones to apply(entry, data).

    One problem withholds the record, so nothing is applied after it, but every
    file is still checked.
    """
    for entry in entries:
        try:
            data = read_unloaded(folder, entry.file_path)
            if hashlib.sha256(data).hexdigest() != entry.file_hash:
                problems.append(f"the {name} file of custody log entry {entry.sequence}"
                                " has changed since it was recorded")
                continue
            if not problems:
                apply(entry, data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError,
                StopIteration):
            problems.append(f"the {name} file of custody log entry {entry.sequence}"
                            " is missing or cannot be read")


class CaseRecord:
    def __init__(self, log, folder):
        self.log, self.folder = log, folder

    @contextmanager
    def _alone(self):
        """No import or other entry can come between the checks and the entry."""
        try:
            with only_one_change(self.log.conn, self.log.case_id):
                yield
        except ImportInProgress as error:
            raise ValueError(f"{error}; try again") from None

    def _keep(self, action, kind, actor, record):
        now = datetime.now(timezone.utc)
        data = json.dumps({**record, "written_at": now.isoformat()}, ensure_ascii=False,
                          indent=2).encode("utf-8")
        keep(self.log, self.folder, action, kind, ".json", data, now, actor)
