import pytest
from sqlalchemy import create_engine, text
from app.core.sql_guard import classify_sql_risk, inject_row_limit
from app.core.agent.executor import SQLExecutor


@pytest.mark.parametrize("sql", [
    "SELECT 1; DROP TABLE example",
    "SELECT * INTO new_table FROM example",
    "SELECT * FROM example FOR UPDATE",
    "WITH changed AS (DELETE FROM example RETURNING *) SELECT * FROM changed",
    "GRANT ALL ON example TO public",
    "SET ROLE admin",
    "COPY example TO '/tmp/ignored'",
    "EXPLAIN ANALYZE DELETE FROM example",
    "SELECT pg_sleep(1)",
    "SELECT unknown_function(1)",
    "SELECT public.custom_function(1)",
    "SELECT * FROM read_csv('data.csv')",
    "SELECT 1 FROM",
    "",
])
def test_guard_blocks_unsupported_and_side_effecting_sql(sql):
    assert classify_sql_risk(sql)[0] == "BLOCKED"


@pytest.mark.parametrize("sql", [
    "SELECT id FROM example",
    "WITH x AS (SELECT 1 AS id) SELECT * FROM x",
    "SELECT 1 UNION ALL SELECT 2",
    "SELECT COUNT(*) FROM example",
    "SELECT ROW_NUMBER() OVER (ORDER BY id) FROM example",
    "SELECT 'delete  from table'",
])
def test_read_only_queries_supported(sql):
    assert classify_sql_risk(sql)[0] == "SAFE"


def test_mutation_risks_are_not_safe():
    assert classify_sql_risk("UPDATE example SET id=1")[0] == "CONFIRM"
    assert classify_sql_risk("DROP TABLE example")[0] == "DANGER"


def test_row_cap_applies_to_outer_query_and_preserves_literals():
    result = inject_row_limit("WITH t AS (SELECT 'LIMIT 999' AS value LIMIT 4) SELECT * FROM t", 2)
    assert "'LIMIT 999'" in result
    assert "LIMIT 4" in result
    assert result.endswith("LIMIT 2")


def test_smaller_limit_remains():
    assert inject_row_limit("SELECT 1 LIMIT 1", 5).endswith("LIMIT 1")


def test_executor_filters_mutations_even_without_graph(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INT)"))
        conn.execute(text("INSERT INTO items VALUES (1), (2), (3)"))
    executor = SQLExecutor(engine)
    assert not executor.execute_query("DELETE FROM items")["success"]
    assert not executor.execute_query("PRAGMA writable_schema = ON")["success"]
    assert not executor.execute_query("SELECT load_extension('ignored')")["success"]
    read = executor.execute_query("SELECT id FROM items ORDER BY id", max_rows=2)
    assert read["success"] and read["truncated"]
    assert read["data"] == [{"id": 1}, {"id": 2}]
    # Verify SQLite query_only is restored when returning a pooled connection.
    with engine.begin() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM items")).scalar() == 3
        conn.execute(text("INSERT INTO items VALUES (4)"))
    engine.dispose()


def test_duplicate_column_names_not_lost():
    engine = create_engine("sqlite://")
    result = SQLExecutor(engine).execute_query("SELECT 1 AS n, 2 AS n")
    assert result["data"] == [{"n": 1, "n_2": 2}]
    engine.dispose()


def test_executor_limits_large_cells_and_binary():
    engine=create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE blobs (data TEXT, payload BLOB)"))
        connection.execute(text("INSERT INTO blobs VALUES (:data, :payload)"),
                           {"data":"x"*100000, "payload":b"\xff\x00"})
    result=SQLExecutor(engine).execute_query("SELECT data, payload FROM blobs")
    assert result["success"] and result["truncated"]
    assert len(result["data"][0]["data"]) <= 32769
    assert result["data"][0]["payload"] == "base64:/wA="
    engine.dispose()
