import socket
import duckdb
import pytest
from app.config import settings
from app.core.connection_manager import target_options, TargetPolicyError, connection_manager, engine_options
from app.core.agent.executor import SQLExecutor
from tests.test_workspace import register


def test_duckdb_workspace_readonly(client, tmp_path, monkeypatch):
    path = tmp_path / "analytics.duckdb"
    db = duckdb.connect(str(path))
    db.execute("CREATE TABLE items(id INTEGER, title VARCHAR)")
    db.execute("INSERT INTO items VALUES (1, 'one'), (2, 'two')")
    db.close()
    monkeypatch.setattr(settings, "LOCAL_DUCKDB_DIRECTORY", str(tmp_path))
    owner = register(client, "duckowner")
    url = f"duckdb:///{path.as_posix()}"
    response = client.post("/connections/add", headers=owner, json={"connection_name": "DuckDB", "connection_url": url})
    assert response.status_code == 201, response.text
    cid = response.json()["id"]
    base = f"/workspace/{cid}"
    schema = client.get(base + "/schema", headers=owner)
    assert schema.status_code == 200, schema.text
    assert schema.json()["dialect"] == "duckdb"
    response = client.post(base + "/query", headers=owner, json={"sql": "SELECT * FROM items ORDER BY id"})
    assert response.json()["data"] == [{"id": 1, "title": "one"}, {"id": 2, "title": "two"}]
    assert client.post(base + "/explain", headers=owner, json={"sql": "SELECT * FROM items"}).json()["success"]
    assert not client.post(base + "/query", headers=owner, json={"sql": "SELECT * FROM read_csv('/etc/passwd')"}).json()["success"]
    assert not client.post(base + "/query", headers=owner, json={"sql": "DELETE FROM items"}).json()["success"]
    engine = connection_manager.get_engine(cid, url)
    with engine.connect() as conn:
        with pytest.raises(Exception):
            conn.exec_driver_sql("DELETE FROM items")
    assert client.delete(f"/connections/{cid}", headers=owner).status_code == 204


def test_mysql_target_requires_optin_verified_tls_and_pinned_address(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_MYSQL_TARGETS", True)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kw: [(0, 0, 0, "", ("8.8.8.8", 3306))])
    url, args = target_options("mysql://reader:password@db.example.com/analytics")
    assert url.drivername == "mysql+pymysql"
    assert args["pinned_address"] == "8.8.8.8"
    fake = {}
    class FakeConnection:
        def __init__(self, **kwargs):
            fake.update(kwargs)
        def connect(self, sock):
            fake["sock"] = sock
        def cursor(self):
            return self
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def execute(self, sql):
            fake["sql"] = sql
    import pymysql
    monkeypatch.setattr(pymysql, "Connection", FakeConnection)
    monkeypatch.setattr(socket, "create_connection", lambda addr, timeout: (addr, timeout))
    engine_options(url, args)["creator"]()
    assert fake["host"] == "db.example.com"
    assert fake["sock"][0] == ("8.8.8.8", 3306)
    assert fake["ssl_verify_identity"] and fake["ssl_verify_cert"]
    assert not fake["local_infile"]
    assert fake["sql"] == "SET SESSION TRANSACTION READ ONLY"
    with pytest.raises(TargetPolicyError):
        target_options("mysql://reader:password@db.example.com/analytics?ssl_disabled=true")
