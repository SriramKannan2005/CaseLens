"""A stop between the two saves of a custody entry, and a stop while recovering from one."""

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import mysql.connector
import pytest

from caselens import custody
from caselens.custody import (NOT_SAVED, RECOVERED, CustodyLog, ImportInProgress, TamperError,
                              entry_hash, only_one_change)
from caselens.db import connect

ROOT = Path(__file__).resolve().parent.parent
STEPS = 4  # of one save: pending file, database, saved hash, pending file removed


class Stop(BaseException):
    """The program ends here. Not an Exception, so no handler can tidy up first."""


@pytest.fixture
def log(app_db, case_id, tmp_path):
    made = CustodyLog(app_db, case_id, tmp_path / "anchors")
    made.append("analyst", "NOTE one")
    return made


class Stopper:
    """Stops the program after a number of steps, as if it had been switched off."""

    def __init__(self, monkeypatch):
        self.left = None
        for owner, name in ((custody, "_write_file"), (CustodyLog, "_insert"),
                            (CustodyLog, "_clear_pending")):
            monkeypatch.setattr(owner, name, self.counted(getattr(owner, name)))

    def counted(self, step):
        def run(*args):
            if self.left == 0:
                raise Stop
            if self.left is not None:
                self.left -= 1
            return step(*args)
        return run

    def after(self, steps, action):
        """Return whether the action was stopped."""
        self.left = steps
        try:
            action()
        except Stop:
            return True
        finally:
            self.left = None
        return False


@pytest.fixture
def stopper(monkeypatch):
    return Stopper(monkeypatch)


def save(log):
    log.append("Asha", "NOTE two", "a.csv", "a" * 64)


def actions(log):
    return [e.action for e in log.entries()]


def problems(log):
    return " | ".join(log.inspect()[1])


def forge(conn, log, sequence, previous, actor="intruder"):
    """A correctly hashed row, added by somebody who can only reach the database."""
    when = datetime(2027, 1, 4, 9, tzinfo=timezone.utc)
    digest = entry_hash(log.case_id, sequence, when, actor, "NOTE", None, None, previous)
    with conn.cursor() as cursor:
        cursor.execute("INSERT INTO custody_log VALUES (%s, %s, %s, %s, 'NOTE', NULL, NULL, %s, %s)",
                       (log.case_id, sequence, when.replace(tzinfo=None), actor, previous, digest))
    return digest


def test_a_finished_save_leaves_no_pending_file_and_nothing_to_recover(log):
    save(log)
    assert not log.pending_path.exists()
    assert log.recover() is None
    assert actions(log) == ["NOTE one", "NOTE two"]


def test_a_stop_before_anything_was_written_changes_nothing(log, stopper):
    assert stopper.after(0, lambda: save(log))
    assert log.recover() is None and actions(log) == ["NOTE one"]


def test_a_stop_before_the_database_save_is_recorded_and_the_entry_is_not_made_up(log, stopper):
    assert stopper.after(1, lambda: save(log))
    planned = json.loads(log.pending_path.read_text())
    assert "did not finish" in problems(log)
    note = log.recover()
    assert note.action.startswith(NOT_SAVED) and note.file_hash == planned["entry_hash"]
    assert note.actor == "CaseLens"
    assert log.entries()[-1] == note and "NOTE two" not in actions(log)
    assert not log.pending_path.exists()


def test_a_stop_between_the_two_saves_is_finished_and_recorded(log, stopper):
    assert stopper.after(2, lambda: save(log))
    assert "did not finish" in problems(log)
    note = log.recover()
    entries = log.entries()
    assert [e.action for e in entries] == ["NOTE one", "NOTE two", f"{RECOVERED} entry 2"]
    assert (entries[1].actor, entries[1].file_path) == ("Asha", "a.csv")
    assert note == entries[2] and note.file_hash == entries[1].entry_hash


def test_a_stop_after_both_saves_needs_no_entry(log, stopper):
    assert stopper.after(3, lambda: save(log))
    assert problems(log) == ""
    assert log.recover() is None
    assert actions(log) == ["NOTE one", "NOTE two"] and not log.pending_path.exists()


def test_the_first_entry_of_a_case_can_be_recovered(app_db, case_id, tmp_path, stopper):
    for steps, expected in ((1, [f"{NOT_SAVED} planned as 1"]), (2, ["NOTE two", f"{RECOVERED} entry 1"])):
        log = CustodyLog(app_db, f"{case_id}-{steps}", tmp_path)
        assert stopper.after(steps, lambda: save(log))
        log.recover()
        assert actions(log) == expected


def test_the_next_entry_recovers_first(log, stopper):
    assert stopper.after(2, lambda: save(log))
    log.append("Asha", "NOTE three")
    assert actions(log) == ["NOTE one", "NOTE two", f"{RECOVERED} entry 2", "NOTE three"]


def test_only_looking_changes_nothing(log, stopper):
    assert stopper.after(2, lambda: save(log))
    before = {p.name: p.read_bytes() for p in log.anchor_path.parent.iterdir()}
    with pytest.raises(TamperError):
        log.entries()
    assert len(log.inspect()[0]) == 2
    assert {p.name: p.read_bytes() for p in log.anchor_path.parent.iterdir()} == before


# A stop during the recovery itself

@pytest.mark.parametrize("first", [1, 2])
@pytest.mark.parametrize("second", range(2 + STEPS + 1))
@pytest.mark.parametrize("third", [None, 0, 1, 2, 3])
def test_a_stop_during_recovery_can_be_recovered_too(log, stopper, first, second, third):
    """Whichever steps it stops at, the entry is there or its loss is noted, exactly once."""
    assert stopper.after(first, lambda: save(log))
    stopper.after(second, log.recover)
    if third is not None:
        stopper.after(third, log.recover)
    log.recover()
    if first == 1:
        assert actions(log) == ["NOTE one", f"{NOT_SAVED} planned as 2"]
    else:
        assert actions(log) == ["NOTE one", "NOTE two", f"{RECOVERED} entry 2"]
    assert not log.pending_path.exists()
    save(log)
    assert problems(log) == ""


def test_the_program_really_killed_between_the_two_saves(settings, log):
    code = ("import os, sys\n"
            "from caselens import custody\nfrom caselens.config import load_settings\n"
            "from caselens.db import connect\n"
            "s = load_settings()\n"
            "log = custody.CustodyLog(connect(s, s.test_database), sys.argv[1], sys.argv[2])\n"
            "log._save_anchor = lambda entry: os._exit(9)\n"
            "log.append('Asha', 'NOTE two')\n")
    done = subprocess.run([sys.executable, "-c", code, log.case_id, str(log.anchor_path.parent)],
                          cwd=ROOT, timeout=60)
    assert done.returncode == 9
    assert log.recover().action == f"{RECOVERED} entry 2"
    assert actions(log) == ["NOTE one", "NOTE two", f"{RECOVERED} entry 2"]


# Added, edited and removed entries still fail

def refused(log, says=""):
    """Recovery settles nothing, and the log cannot be used or added to."""
    before = log.anchor_path.read_bytes() if log.anchor_path.exists() else None
    assert log.recover() is None
    found = problems(log)
    assert found and says in found and "did not finish" not in found
    with pytest.raises(TamperError):
        save(log)
    assert (log.anchor_path.read_bytes() if log.anchor_path.exists() else None) == before


def test_an_added_entry_without_a_pending_file_fails(log, app_db):
    forge(app_db, log, 2, log.entries()[-1].entry_hash)
    refused(log, "after the saved latest hash")


def test_an_entry_put_in_place_of_the_planned_one_fails(log, app_db, stopper):
    first = log.entries()[-1].entry_hash
    assert stopper.after(1, lambda: save(log))
    forge(app_db, log, 2, first)
    refused(log, "after the saved latest hash")


def test_an_entry_added_after_the_interrupted_one_fails(log, app_db, stopper):
    assert stopper.after(2, lambda: save(log))
    forge(app_db, log, 3, log.inspect()[0][-1].entry_hash)
    refused(log, "after the saved latest hash")


@pytest.mark.parametrize("rehash", [False, True])
def test_the_interrupted_entry_edited_in_the_database_fails(log, tamper_db, stopper, rehash):
    assert stopper.after(2, lambda: save(log))
    e = log.inspect()[0][-1]
    digest = entry_hash(log.case_id, 2, e.timestamp, "x", e.action, e.file_path, e.file_hash,
                        e.previous_entry_hash) if rehash else e.entry_hash
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET actor = 'x', entry_hash = %s"
                       " WHERE case_id = %s AND `sequence` = 2", (digest, log.case_id))
    refused(log)


@pytest.mark.parametrize("steps", [1, 2])
def test_an_older_entry_edited_during_the_stop_fails(log, tamper_db, stopper, steps):
    assert stopper.after(steps, lambda: save(log))
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET actor = 'x' WHERE case_id = %s AND `sequence` = 1",
                       (log.case_id,))
    refused(log, "entry 1 does not match its hash")


def test_an_older_entry_removed_during_the_stop_fails(log, tamper_db, stopper):
    assert stopper.after(1, lambda: save(log))
    with tamper_db.cursor() as cursor:
        cursor.execute("DELETE FROM custody_log WHERE case_id = %s", (log.case_id,))
    refused(log, "removed")


def test_an_entry_removed_at_that_moment_is_never_silent(log, tamper_db, stopper):
    """It looks the same as an entry that was never saved, so the log says one is missing."""
    assert stopper.after(2, lambda: save(log))
    planned = log.inspect()[0][-1].entry_hash
    with tamper_db.cursor() as cursor:
        cursor.execute("DELETE FROM custody_log WHERE case_id = %s AND `sequence` = 2",
                       (log.case_id,))
    note = log.recover()
    assert note.action.startswith(NOT_SAVED) and note.file_hash == planned


@pytest.mark.parametrize("steps", [1, 2])
def test_an_entry_removed_after_recovery_found_it_fails(log, tamper_db, stopper, steps):
    assert stopper.after(2, lambda: save(log))
    assert stopper.after(steps, log.recover)  # found it, and maybe saved its hash
    with tamper_db.cursor() as cursor:
        cursor.execute("DELETE FROM custody_log WHERE case_id = %s AND `sequence` = 2",
                       (log.case_id,))
    refused(log)


# The pending file itself

@pytest.mark.parametrize("change", [
    lambda p: "not json", lambda p: "[]", lambda p: json.dumps({**p, "sequence": "2"}),
    lambda p: json.dumps({**p, "stage": "other"}), lambda p: json.dumps({**p, "entry_hash": "zz"}),
    lambda p: json.dumps({**p, "stage": "note", "note": {"action": "NOTE mine", "file_hash": None}}),
])
def test_an_unreadable_or_changed_pending_file_fails(log, stopper, change):
    assert stopper.after(2, lambda: save(log))
    log.pending_path.write_text(change(json.loads(log.pending_path.read_text())))
    refused(log, "pending file")


def test_a_pending_file_for_another_entry_fails(log, stopper):
    assert stopper.after(2, lambda: save(log))
    pending = json.loads(log.pending_path.read_text())
    log.pending_path.write_text(json.dumps({**pending, "entry_hash": "b" * 64}))
    refused(log, "after the saved latest hash")


def test_an_old_pending_file_put_back_changes_nothing(log, stopper):
    assert stopper.after(3, lambda: save(log))
    old = log.pending_path.read_text()
    log.append("Asha", "NOTE three")
    log.pending_path.write_text(old)
    assert problems(log) == "" and log.recover() is None
    assert actions(log) == ["NOTE one", "NOTE two", "NOTE three"]
    assert not log.pending_path.exists()


def test_an_old_pending_file_does_not_cover_an_added_entry(log, app_db, stopper):
    assert stopper.after(3, lambda: save(log))
    forge(app_db, log, 3, log.entries()[-1].entry_hash)
    refused(log, "after the saved latest hash")


# Failures that are not a stop

def test_a_refused_entry_leaves_nothing_behind(log):
    with pytest.raises(mysql.connector.Error):
        log.append("x" * 200, "NOTE")  # the name is too long for the database
    assert not log.pending_path.exists()
    assert problems(log) == "" and actions(log) == ["NOTE one"]


def test_nothing_is_saved_if_the_pending_file_cannot_be_written(log, monkeypatch):
    def refuse(*_):
        raise PermissionError("in use")
    monkeypatch.setattr(custody, "SAVE_WAIT", 0.1)
    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        save(log)
    assert problems(log) == "" and actions(log) == ["NOTE one"]


def test_a_lost_connection_is_settled_afterwards(settings, log, monkeypatch):
    conn = connect(settings, settings.test_database)
    other = CustodyLog(conn, log.case_id, log.anchor_path.parent)
    insert = CustodyLog._insert

    def lose(self, entry):
        insert(self, entry)
        conn.close()
        raise mysql.connector.OperationalError("lost connection")
    monkeypatch.setattr(CustodyLog, "_insert", lose)
    with pytest.raises(mysql.connector.Error, match="lost connection"):
        save(other)
    monkeypatch.setattr(CustodyLog, "_insert", insert)
    assert log.recover().action == f"{RECOVERED} entry 2"


# Two windows

def test_two_windows_adding_entries_at_once_lose_and_double_nothing(settings, log):
    failed = []

    def add(name):
        conn = connect(settings, settings.test_database)
        mine = CustodyLog(conn, log.case_id, log.anchor_path.parent)
        try:
            for n in range(8):
                mine.append(name, f"NOTE {name}{n}")
                mine.entries()
        except Exception as error:
            failed.append(error)
        finally:
            conn.close()
    threads = [threading.Thread(target=add, args=(name,)) for name in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not failed
    assert sorted(actions(log)[1:]) == sorted(f"NOTE {name}{n}" for name in "ab" for n in range(8))


def test_a_save_in_another_window_is_not_a_failed_check(settings, log, stopper, monkeypatch):
    monkeypatch.setattr(custody, "SAVE_WAIT", 0.2)
    assert stopper.after(2, lambda: save(log))  # as it looks in the middle of a save
    other = connect(settings, settings.test_database)
    try:
        with only_one_change(other, log.case_id):
            for look in (log.inspect, log.entries, log.recover, lambda: save(log)):
                with pytest.raises(ImportInProgress, match="another window"):
                    look()
    finally:
        other.close()
    assert log.recover()


def test_looking_waits_for_a_short_save(settings, log, stopper):
    assert stopper.after(3, lambda: save(log))
    anchor = log.anchor_path.read_bytes()
    log.anchor_path.write_bytes(b"not yet")
    other = connect(settings, settings.test_database)

    def finish():
        time.sleep(0.4)
        log.anchor_path.write_bytes(anchor)
        with other.cursor() as cursor:
            cursor.execute("SELECT RELEASE_ALL_LOCKS()")
            cursor.fetchone()
    held = only_one_change(other, log.case_id)
    held.__enter__()
    thread = threading.Thread(target=finish)
    thread.start()
    try:
        assert log.inspect()[1] == []
    finally:
        thread.join()
        other.close()
