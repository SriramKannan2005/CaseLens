"""Evidence files are hashed on load and checked again on every read."""

import hashlib

import pytest

from caselens.custody import CustodyLog, TamperError
from caselens.evidence import read_evidence, register_file


@pytest.fixture
def case_dir(tmp_path):
    folder = tmp_path / "case"
    (folder / "logs").mkdir(parents=True)
    (folder / "logs" / "a.csv").write_bytes(b"time,subject\n09:00,P1\n")
    return folder


@pytest.fixture
def log(app_db, case_id, tmp_path):
    return CustodyLog(app_db, case_id, tmp_path / "anchors")


def test_loading_a_file_records_its_path_and_hash(log, case_dir):
    digest = register_file(log, case_dir, "logs\\a.csv", "analyst")
    assert digest == hashlib.sha256((case_dir / "logs" / "a.csv").read_bytes()).hexdigest()
    (entry,) = log.entries()
    assert (entry.action, entry.file_path, entry.file_hash) == ("INGEST", "logs/a.csv", digest)


def test_an_unchanged_file_reads_back(log, case_dir):
    register_file(log, case_dir, "logs/a.csv", "analyst")
    assert read_evidence(log, case_dir, "logs/a.csv") == (case_dir / "logs/a.csv").read_bytes()


def test_one_changed_byte_is_detected(log, case_dir):
    register_file(log, case_dir, "logs/a.csv", "analyst")
    target = case_dir / "logs" / "a.csv"
    data = bytearray(target.read_bytes())
    data[-2] ^= 1
    target.write_bytes(data)
    with pytest.raises(TamperError, match="logs/a.csv has changed"):
        read_evidence(log, case_dir, "logs/a.csv")


def test_a_deleted_file_is_detected(log, case_dir):
    register_file(log, case_dir, "logs/a.csv", "analyst")
    (case_dir / "logs" / "a.csv").unlink()
    with pytest.raises(TamperError, match="logs/a.csv is missing"):
        read_evidence(log, case_dir, "logs/a.csv")


def test_a_changed_file_cannot_be_loaded_again(log, case_dir):
    """Loading it again would replace the hash that exposes the change."""
    register_file(log, case_dir, "logs/a.csv", "analyst")
    (case_dir / "logs" / "a.csv").write_bytes(b"changed")
    with pytest.raises(ValueError, match="already"):
        register_file(log, case_dir, "logs/a.csv", "analyst")


def test_reading_a_file_that_was_never_loaded_is_refused(log, case_dir):
    with pytest.raises(ValueError, match="not in the custody log"):
        read_evidence(log, case_dir, "logs/a.csv")


def test_a_tampered_log_blocks_reading(log, tamper_db, case_id, case_dir):
    register_file(log, case_dir, "logs/a.csv", "analyst")
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET file_hash = %s WHERE case_id = %s",
                       ("0" * 64, case_id))
    with pytest.raises(TamperError):
        read_evidence(log, case_dir, "logs/a.csv")


@pytest.mark.parametrize("bad", ["../outside.txt", "logs/../../outside.txt",
                                 "/etc/passwd", "C:/Windows/win.ini", ""])
def test_paths_must_stay_inside_the_case_folder(log, case_dir, bad):
    (case_dir.parent / "outside.txt").write_text("secret")
    with pytest.raises(ValueError):
        register_file(log, case_dir, bad, "analyst")
