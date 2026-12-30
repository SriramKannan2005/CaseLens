import pytest

from caselens import config
from caselens.config import ConfigError, load_settings

FULL = """# comment
DB_HOST=localhost
DB_PORT=3306
DB_NAME=caselens
DB_USER=app
DB_PASSWORD=a=b#c"d
TEST_DB_NAME=caselens_test
TEST_TAMPER_USER=tamper
TEST_TAMPER_PASSWORD=zz-secret
"""


def env_file(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8-sig")  # Notepad and PowerShell add a BOM
    return path


def test_reads_values_exactly_as_written(tmp_path):
    settings = load_settings(env_file(tmp_path, FULL))
    assert (settings.host, settings.port, settings.database) == ("localhost", 3306, "caselens")
    assert settings.password == 'a=b#c"d'


def test_passwords_are_not_shown_when_settings_are_printed(tmp_path):
    shown = repr(load_settings(env_file(tmp_path, FULL)))
    assert "a=b#c" not in shown and "zz-secret" not in shown


def test_names_the_missing_keys_without_showing_values(tmp_path):
    path = env_file(tmp_path, FULL.replace("DB_PASSWORD=a=b#c\"d", "DB_PASSWORD="))
    with pytest.raises(ConfigError) as error:
        load_settings(path)
    assert "DB_PASSWORD" in str(error.value)
    assert "zz-secret" not in str(error.value)


def test_missing_file_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "nothing.env")


def test_test_database_must_differ_from_the_main_one(tmp_path):
    path = env_file(tmp_path, FULL.replace("TEST_DB_NAME=caselens_test", "TEST_DB_NAME=caselens"))
    with pytest.raises(ConfigError):
        load_settings(path)


# Demos in a database of their own

WITH_DEMO = FULL + "DEMO_DB_NAME=caselens_demo\n"


def test_the_demo_database_is_used_only_in_demo_mode(tmp_path, monkeypatch):
    path = env_file(tmp_path, WITH_DEMO)
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert load_settings(path).database == "caselens"
    monkeypatch.setattr(config, "DEMO_MODE", True)
    assert load_settings(path).database == "caselens_demo"
    assert load_settings(path).test_database == "caselens_test"


def test_demo_mode_never_falls_back_to_the_main_database(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    with pytest.raises(ConfigError, match="DEMO_DB_NAME"):
        load_settings(env_file(tmp_path, FULL))


def test_no_demo_database_is_needed_otherwise(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert load_settings(env_file(tmp_path, FULL)).database == "caselens"


@pytest.mark.parametrize("name", ["caselens", "CaseLens", "caselens_test"])
def test_the_demo_database_must_differ_from_the_others(tmp_path, name):
    """MySQL on Windows does not tell capitals apart in a database name."""
    with pytest.raises(ConfigError, match="must differ"):
        load_settings(env_file(tmp_path, FULL + f"DEMO_DB_NAME={name}\n"))
