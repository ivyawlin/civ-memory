"""Points the whole test session at TEST_DATABASE_URL.

App code reads civ.config.DATABASE_URL each time it connects, so overriding it here also covers
the API under TestClient, the agent, and anything else a test calls. The DATABASE_URL environment
variable is overridden too, for code that calls os.getenv and for subprocesses (load_dotenv
doesn't override variables that are already set). Without TEST_DATABASE_URL,
it points at an unreachable address: database tests skip (or fail under CIV_REQUIRE_DB) instead
of falling back to whatever DATABASE_URL in .env names.
"""
import os

import psycopg
import pytest

from civ import config as civ_config  # loads .env, so TEST_DATABASE_URL may come from there
from db_guard import UnsafeTestDatabase, check_local

UNCONFIGURED = "postgresql://unconfigured@127.0.0.1:1/test_database_url_not_set"


def pytest_configure(config):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        if os.environ.get("CIV_REQUIRE_DB"):
            raise pytest.UsageError("CIV_REQUIRE_DB is set but TEST_DATABASE_URL is not")
        _redirect(UNCONFIGURED)
        return
    try:
        check_local(url)
    except UnsafeTestDatabase as e:
        raise pytest.UsageError(str(e))  # stop the whole run, before any test connects
    _redirect(url)


def _redirect(url: str) -> None:
    civ_config.DATABASE_URL = url
    os.environ["DATABASE_URL"] = url


@pytest.fixture(scope="session")
def test_db_url():
    """The test database's URL, once it's known to be reachable."""
    try:
        psycopg.connect(civ_config.DATABASE_URL, connect_timeout=2).close()
    except psycopg.OperationalError:
        if os.environ.get("CIV_REQUIRE_DB"):  # CI: a missing DB is a failure, not a skip
            raise
        pytest.skip("test database unavailable: set TEST_DATABASE_URL and run docker compose up -d postgres")
    return civ_config.DATABASE_URL
