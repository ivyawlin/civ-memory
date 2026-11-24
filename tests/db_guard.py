"""Keeps the test suite off shared databases.

Tests read TEST_DATABASE_URL, never DATABASE_URL, and it must name a local host (the Docker
Postgres, or CI's service container). The shared Neon database must never get test writes.
"""
from psycopg.conninfo import conninfo_to_dict

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class UnsafeTestDatabase(ValueError):
    pass


def check_local(url: str) -> None:
    """Raise UnsafeTestDatabase unless `url` can only reach a local host.

    The host must be explicit: with no host, libpq falls back to PGHOST, which could be anything.
    `hostaddr` is checked too, because libpq connects to it instead of `host` when both are set.
    Messages name the host only, never the URL, since the URL contains the password.
    """
    try:
        params = conninfo_to_dict(url)
    except Exception as e:  # psycopg raises ProgrammingError for malformed strings
        raise UnsafeTestDatabase(f"TEST_DATABASE_URL is not a valid connection string ({type(e).__name__})")
    hosts = [h for h in params.get("host", "").split(",") if h]
    addrs = [a for a in params.get("hostaddr", "").split(",") if a]
    if not hosts:
        raise UnsafeTestDatabase("TEST_DATABASE_URL must name its host explicitly (e.g. localhost:5433)")
    for h in hosts + addrs:
        if h not in LOCAL_HOSTS:
            raise UnsafeTestDatabase(
                f"TEST_DATABASE_URL points at {h!r}; tests only run against a local database "
                "(docker compose up -d postgres)")
