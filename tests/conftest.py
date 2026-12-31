import uuid

import pytest
import testdb

from caselens import filechecks, lab, vehicles
from caselens.config import load_settings
from caselens.db import connect


@pytest.fixture(autouse=True)
def labs(tmp_path, monkeypatch):
    """No test touches the real lab files."""
    monkeypatch.setattr(lab, "LABS", tmp_path / "lab")
    monkeypatch.setattr(filechecks, "FILES", tmp_path / "files")
    monkeypatch.setattr(vehicles, "VEHICLES", tmp_path / "vehicles")


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture(autouse=True, scope="module")
def clean_up(settings):
    """Remove the cases that the tests of one file made, once that file is done."""
    with testdb.noting(testdb.OURS), testdb.only_ours():
        yield
    if testdb.OURS:
        conn = testdb.tamper(settings)
        testdb.remove(conn, testdb.OURS)
        conn.close()
        testdb.OURS.clear()


@pytest.fixture
def app_db(settings):
    """The app user, on the test database."""
    conn = connect(settings, settings.test_database, settings.user, settings.password)
    yield conn
    conn.close()


@pytest.fixture
def tamper_db(settings):
    """Test-only user that can alter and delete custody rows in the test database."""
    conn = connect(settings, settings.test_database,
                   settings.tamper_user, settings.tamper_password)
    yield conn
    conn.close()


@pytest.fixture
def case_id():
    return f"test-{uuid.uuid4().hex}"
