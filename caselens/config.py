"""Database settings from .env. Values are never printed."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV = ROOT / ".env"
DEMO_SWITCH = "CASELENS_DEMO"
DEMO_MODE = os.environ.get(DEMO_SWITCH) == "1"
# Everything CaseLens keeps outside the database. The demo database has its own, because
# both have a log called knowledge-base, whose saved hash would otherwise be shared.
DATA = ROOT / "data" / "demo_database" if DEMO_MODE else ROOT / "data"
SOURCES = DATA / "sources" if DEMO_MODE else ROOT / "docs" / "sources"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)
    test_database: str
    tamper_user: str
    tamper_password: str = field(repr=False)


KEYS = {
    "host": "DB_HOST",
    "port": "DB_PORT",
    "database": "DB_NAME",
    "user": "DB_USER",
    "password": "DB_PASSWORD",
    "test_database": "TEST_DB_NAME",
    "tamper_user": "TEST_TAMPER_USER",
    "tamper_password": "TEST_TAMPER_PASSWORD",
}


def load_settings(path=None, demo_mode=None):
    """Read KEY=value lines. CASELENS_ENV_FILE selects a different file.

    In demo mode, database is the demo database. It never falls back to the main one.
    """
    demo_mode = DEMO_MODE if demo_mode is None else demo_mode
    path = Path(path or os.environ.get("CASELENS_ENV_FILE") or DEFAULT_ENV)
    if not path.is_file():
        raise ConfigError(f"{path} not found. Copy .env.example to .env and fill it in.")

    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)  # passwords may contain '=', '#' or quotes
        values[key.strip()] = value.strip()

    missing = [key for key in KEYS.values() if not values.get(key)]
    if missing:
        raise ConfigError(f"Missing values in {path}: {', '.join(missing)}")

    chosen = {name: values[key] for name, key in KEYS.items()}
    chosen["port"] = int(chosen["port"])
    main, test = chosen["database"].casefold(), chosen["test_database"].casefold()
    if main == test:
        raise ConfigError("TEST_DB_NAME must differ from DB_NAME")
    demo = values.get("DEMO_DB_NAME", "")
    if demo.casefold() in (main, test):
        raise ConfigError("DEMO_DB_NAME must differ from DB_NAME and TEST_DB_NAME")
    if demo_mode:
        if not demo:
            raise ConfigError(f"Missing value in {path}: DEMO_DB_NAME, which demo mode needs")
        chosen["database"] = demo
    return Settings(**chosen)
