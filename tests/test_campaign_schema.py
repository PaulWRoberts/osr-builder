from aose.campaigns.repository import ensure_schema, initialize_schema
from aose.characters.database import Database


def _tables(conn):
    return {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def _seed(conn):
    conn.execute("INSERT INTO campaigns(id,name,referee_uid,status) VALUES('c1','C','u1','active')")
    conn.execute("INSERT INTO operations(id,campaign_id,actor_uid,kind,created_at,payload)"
                 " VALUES('op1','c1','u1','award',1,'{}')")


def test_existing_db_gains_new_tables_and_keeps_rows(tmp_path):
    database = Database(tmp_path / "a.sqlite3")
    with database.transaction() as conn:
        initialize_schema(conn)
        _seed(conn)
        conn.execute("DROP TABLE operation_stash")
        conn.execute("DROP TABLE treasure_packages")
    ensure_schema(database)
    with database.connect() as conn:
        assert {"operation_stash", "treasure_packages"} <= _tables(conn)
        assert conn.execute("SELECT id FROM operations").fetchone()["id"] == "op1"
        assert conn.execute("SELECT id FROM campaigns").fetchone()["id"] == "c1"
    ensure_schema(database)
    with database.connect() as conn:
        assert {"operation_stash", "treasure_packages"} <= _tables(conn)
        assert conn.execute("SELECT COUNT(*) n FROM operations").fetchone()["n"] == 1


def test_package_operation_link_nulls_on_operation_delete(tmp_path):
    database = Database(tmp_path / "b.sqlite3")
    with database.transaction() as conn:
        initialize_schema(conn)
        _seed(conn)
        conn.execute(
            "INSERT INTO treasure_packages(id,campaign_id,name,status,awarded_operation_id,"
            "created_at,updated_at) VALUES('p1','c1','Hoard','awarded','op1',1,1)")
        conn.execute("DELETE FROM operations WHERE id='op1'")
    with database.connect() as conn:
        row = conn.execute("SELECT awarded_operation_id FROM treasure_packages").fetchone()
        assert row["awarded_operation_id"] is None


def test_existing_db_gains_treasure_hauls_and_magic_item_xp(tmp_path):
    """A DB from before 2026-12-10: no treasure_hauls, no campaigns.magic_item_xp."""
    from aose.campaigns.repository import add_campaign_columns
    database = Database(tmp_path / "c.sqlite3")
    with database.transaction() as conn:
        initialize_schema(conn)
        conn.execute("DROP TABLE treasure_hauls")
        conn.execute("ALTER TABLE campaigns DROP COLUMN magic_item_xp")
        _seed(conn)
    ensure_schema(database)
    with database.transaction() as conn:
        add_campaign_columns(conn)
    with database.connect() as conn:
        assert "treasure_hauls" in _tables(conn)
        assert conn.execute("SELECT magic_item_xp FROM campaigns").fetchone()["magic_item_xp"] == 0
