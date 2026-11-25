import pytest

from db_guard import UnsafeTestDatabase, check_local


@pytest.mark.parametrize("url", [
    "postgresql://civ:civ@localhost:5433/civ_memory",
    "postgresql://civ:civ@127.0.0.1:5433/civ_memory",
    "postgresql://civ:civ@[::1]:5433/civ_memory",
    "host=localhost port=5433 dbname=civ_memory user=civ",
])
def test_local_urls_allowed(url):
    check_local(url)


@pytest.mark.parametrize("url", [
    "postgresql://u:secret@ep-cool-river-123456-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require",
    "postgresql://u:secret@localhost,ep-x.neon.tech/db",           # multi-host: any remote host fails
    "postgresql://u:secret@localhost/db?hostaddr=203.0.113.7",     # hostaddr wins over host in libpq
    "postgresql://u:secret@/db",                                    # no host: libpq would use PGHOST
    "dbname=civ_memory",
])
def test_remote_or_implicit_hosts_rejected(url):
    with pytest.raises(UnsafeTestDatabase):
        check_local(url)


def test_message_never_contains_password():
    with pytest.raises(UnsafeTestDatabase) as e:
        check_local("postgresql://u:hunter2@db.example.com/x")
    assert "hunter2" not in str(e.value)
