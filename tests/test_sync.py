"""civ/sync.py's write path against the test database. Each test runs in a transaction that
is rolled back, so the local database (which may double as a dev database) is left as it was."""
import psycopg
import pytest

from civ import sync


@pytest.fixture
def conn(test_db_url):
    with psycopg.connect(test_db_url) as c:
        yield c
        c.rollback()


def _records(conn, ds, raws):
    fields = sync.table_fields(conn, ds)
    return [sync.to_record(ds, fields, {":updated_at": r.pop("_updated_at"), **r}) for r in raws]


def test_mirrored_dataset_syncs_every_table_column_except_bookkeeping(conn):
    fields = sync.table_fields(conn, sync.DATASETS["oath_hearings"])
    assert fields["ticket_number"] == "ticket_number"
    assert "charge_10_infraction_amount" in fields  # the last published column
    assert not set(sync.BOOKKEEPING_COLUMNS) & set(fields)


def test_explicit_field_mapping_is_used_as_is(conn):
    ds = sync.DATASETS["hpd_violations"]
    assert sync.table_fields(conn, ds) is ds.fields


def test_dob_now_keeps_each_renewal_and_unissued_permits(conn):
    ds = sync.DATASETS["dob_now_permits"]
    permit = "Q00000001-I1-SH"
    written = sync.upsert(conn, ds, _records(conn, ds, [
        {"tracking_number": "900000001", "work_permit": permit, "sequence_number": "1",
         "permit_status": "Issued", "_updated_at": "2026-01-01T00:00:00Z"},
        {"tracking_number": "900000002", "work_permit": permit, "sequence_number": "2",
         "permit_status": "Issued", "_updated_at": "2026-01-01T00:00:00Z"},
        # the same row twice in one batch: the newer version wins
        {"tracking_number": "900000002", "work_permit": permit, "sequence_number": "2",
         "permit_status": "Expired", "_updated_at": "2026-02-01T00:00:00Z"},
        # as published for a permit not yet issued (seen in rbx6-tga4)
        {"tracking_number": "900000003", "work_permit": "Permit is not yet issued", "sequence_number": None,
         "permit_status": "Signed-off", "_updated_at": "2026-01-01T00:00:00Z"},
    ]))
    assert written == 3
    rows = conn.execute("SELECT tracking_number, permit_status FROM src_dob_now_permits "
                        "WHERE tracking_number BETWEEN '900000001' AND '900000003' ORDER BY 1").fetchall()
    assert [s for _, s in rows] == ["Issued", "Expired", "Signed-off"]


def test_upsert_counts_inserts_and_updates(conn):
    ds = sync.DATASETS["hpd_registration_contacts"]
    row = {"registrationcontactid": "880001", "registrationid": "990001", "type": "CorporateOwner"}
    assert sync.upsert(conn, ds, _records(conn, ds, [{**row, "_updated_at": "2026-01-01T00:00:00Z"}])) == 1
    assert sync.upsert(conn, ds, _records(conn, ds, [{**row, "type": "HeadOfficer",
                                                      "_updated_at": "2026-02-01T00:00:00Z"}])) == 1
    assert conn.execute("SELECT type FROM src_hpd_registration_contacts "
                        "WHERE registrationcontactid = 880001").fetchall() == [("HeadOfficer",)]


def test_311_filter_lists_each_complaint_type_once_and_quotes_them():
    types = sync.COMPLAINT_TYPES_311
    assert len(types) == len(set(types))
    assert "complaint_type IN ('HEAT/HOT WATER', " in sync.DATASETS["311"].where
    assert sync._soql_list(["O'Brien"]) == "'O''Brien'"
