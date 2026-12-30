"""The custody log on a real database, including real tampering."""

import os
import threading
from datetime import datetime, timezone

import pytest

from caselens import custody
from caselens.custody import GENESIS, CustodyLog, TamperError, entry_hash


@pytest.fixture
def log(app_db, case_id, tmp_path):
    return CustodyLog(app_db, case_id, tmp_path / "anchors")


def three_entries(log):
    for name in ("a", "b", "c"):
        log.append("analyst", "INGEST", f"{name}.csv", name * 64)
    return log


def alter(conn, case_id, sql, params=()):
    with conn.cursor() as cursor:
        cursor.execute(sql, (*params, case_id))
        assert cursor.rowcount == 1


def problems(log):
    with pytest.raises(TamperError) as error:
        log.entries()
    return " | ".join(error.value.problems)


def test_entries_are_numbered_and_chained(log):
    first, second, third = three_entries(log).entries()
    assert [e.sequence for e in (first, second, third)] == [1, 2, 3]
    assert first.previous_entry_hash == GENESIS
    assert second.previous_entry_hash == first.entry_hash
    assert third.previous_entry_hash == second.entry_hash


def test_an_empty_log_is_valid(log):
    assert log.entries() == []


@pytest.mark.parametrize("when", [
    datetime(2027, 1, 4, 9, 0, 0, 0, tzinfo=timezone.utc),
    datetime(2027, 1, 4, 9, 0, 0, 1, tzinfo=timezone.utc),
    datetime(2027, 1, 4, 23, 59, 59, 999999, tzinfo=timezone.utc),
])
def test_a_database_round_trip_keeps_the_chain_valid(app_db, case_id, tmp_path, when):
    log = CustodyLog(app_db, case_id, tmp_path, clock=lambda: when)
    written = log.append("Åsha 'quoted' தமிழ் ", "NOTE")
    assert log.entries() == [written]


def test_altered_entry_is_detected(log, tamper_db, case_id):
    three_entries(log)
    alter(tamper_db, case_id,
          "UPDATE custody_log SET actor = 'someone else' WHERE `sequence` = 2 AND case_id = %s")
    assert "entry 2 does not match its hash" in problems(log)


def test_altered_entry_with_recomputed_hash_breaks_the_next_link(log, tamper_db, case_id):
    second = three_entries(log).entries()[1]
    forged = entry_hash(case_id, 2, second.timestamp, "someone else", second.action,
                        second.file_path, second.file_hash, second.previous_entry_hash)
    alter(tamper_db, case_id,
          "UPDATE custody_log SET actor = 'someone else', entry_hash = %s"
          " WHERE `sequence` = 2 AND case_id = %s", (forged,))
    assert "entry 3 does not link" in problems(log)


def test_rewritten_newest_entry_differs_from_the_saved_hash(log, tamper_db, case_id):
    third = three_entries(log).entries()[2]
    forged = entry_hash(case_id, 3, third.timestamp, "someone else", third.action,
                        third.file_path, third.file_hash, third.previous_entry_hash)
    alter(tamper_db, case_id,
          "UPDATE custody_log SET actor = 'someone else', entry_hash = %s"
          " WHERE `sequence` = 3 AND case_id = %s", (forged,))
    assert "does not match the saved latest hash" in problems(log)


def test_removed_middle_entry_is_detected(log, tamper_db, case_id):
    three_entries(log)
    alter(tamper_db, case_id, "DELETE FROM custody_log WHERE `sequence` = 2 AND case_id = %s")
    assert "missing" in problems(log)


def test_removed_newest_entry_is_detected(log, tamper_db, case_id):
    three_entries(log)
    alter(tamper_db, case_id, "DELETE FROM custody_log WHERE `sequence` = 3 AND case_id = %s")
    assert "removed" in problems(log)


def test_removing_every_entry_is_detected(log, tamper_db, case_id):
    log.append("analyst", "NOTE")
    alter(tamper_db, case_id, "DELETE FROM custody_log WHERE case_id = %s")
    assert "removed" in problems(log)


def test_a_missing_saved_hash_is_reported(log):
    three_entries(log)
    log.anchor_path.unlink()
    assert "no saved latest hash" in problems(log)


def test_a_damaged_saved_hash_file_is_reported(log):
    three_entries(log)
    log.anchor_path.write_text("not json")
    assert "cannot be read" in problems(log)


def test_a_saved_hash_file_briefly_in_use_does_not_damage_the_log(log):
    """Windows refuses to replace a file that another program has open."""
    log.append("analyst", "NOTE")
    held = log.anchor_path.open()
    release = threading.Timer(0.3, held.close)
    release.start()
    try:
        log.append("analyst", "NOTE")
    finally:
        release.join()
    assert len(log.entries()) == 2


def test_a_saved_hash_that_can_never_be_written_is_an_error_and_is_settled_later(
        log, monkeypatch):
    log.append("analyst", "NOTE")
    swap = os.replace

    def refuse(source, target):
        if str(target).endswith(".anchor.json"):
            raise PermissionError("in use")
        swap(source, target)
    monkeypatch.setattr(custody, "SAVE_WAIT", 0.1)
    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        log.append("analyst", "NOTE")
    assert "did not finish" in problems(log)
    monkeypatch.setattr(os, "replace", swap)
    log.recover()
    assert [e.action for e in log.entries()] == ["NOTE", "NOTE", "RECOVERED entry 2"]


def test_an_entry_added_by_someone_else_is_detected(log, app_db, case_id):
    """The app user can INSERT, so a correctly hashed extra row must still show."""
    last = three_entries(log).entries()[-1]
    when = datetime(2027, 1, 4, 9, tzinfo=timezone.utc)
    digest = entry_hash(case_id, 4, when, "intruder", "NOTE", None, None, last.entry_hash)
    with app_db.cursor() as cursor:
        cursor.execute(
            "INSERT INTO custody_log VALUES (%s, 4, %s, 'intruder', 'NOTE',"
            " NULL, NULL, %s, %s)",
            (case_id, when.replace(tzinfo=None), last.entry_hash, digest))
    assert "after the saved latest hash" in problems(log)


def test_nothing_is_appended_to_a_tampered_log(log, tamper_db, case_id):
    """Appending would save a new latest hash and hide the removal."""
    three_entries(log)
    alter(tamper_db, case_id, "DELETE FROM custody_log WHERE `sequence` = 3 AND case_id = %s")
    with pytest.raises(TamperError):
        log.append("analyst", "NOTE")
    entries, found = log.inspect()
    assert len(entries) == 2 and found


def test_cases_do_not_share_a_chain(app_db, case_id, tmp_path):
    CustodyLog(app_db, case_id, tmp_path).append("analyst", "NOTE")
    other = CustodyLog(app_db, case_id + "-b", tmp_path).append("analyst", "NOTE")
    assert (other.sequence, other.previous_entry_hash) == (1, GENESIS)


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a" * 65])
def test_case_id_must_be_safe_to_use_as_a_file_name(app_db, tmp_path, bad):
    with pytest.raises(ValueError):
        CustodyLog(app_db, bad, tmp_path)
