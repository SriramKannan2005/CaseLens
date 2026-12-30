import uuid

import pytest

from caselens import lab
from caselens.config import load_settings
from caselens.db import connect


@pytest.fixture(autouse=True)
def labs(tmp_path, monkeypatch):
    """No test touches the real lab files."""
    monkeypatch.setattr(lab, "LABS", tmp_path / "lab")


@pytest.fixture(scope="session")
def settings():
    return load_settings()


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
