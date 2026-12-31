import pytest
from sqlalchemy import create_engine, text
from app.config import settings
from app.core.mutations import validate_mutation
from app.database import get_db
from app.models.auth_session import RoleAssignment
from app.models.user import User
from tests.test_workspace import register


def test_mutations_require_opt_in_owner_and_one_time_approval(client, tmp_path, monkeypatch):
    root = tmp_path / "write"
    root.mkdir()
    path = root / "target.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INT PRIMARY KEY, value INT)"))
        conn.execute(text("INSERT INTO items VALUES (1,10), (2,20)"))
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(root))
    monkeypatch.setattr(settings, "WRITE_SQLITE_DIRECTORY", str(root))
    owner = register(client, "writeowner")
    other = register(client, "writeother")
    connection = client.post("/connections/add", headers=owner, json={"connection_name": "Target", "connection_url": url})
    assert connection.status_code == 201
    cid = connection.json()["id"]
    base = f"/mutations/{cid}"
    assert client.put(base + "/credentials", headers=owner, json={"connection_url": url}).status_code == 422
    monkeypatch.setattr(settings, "ENABLE_SQL_MUTATIONS", True)
    assert client.put(base + "/credentials", headers=owner, json={"connection_url": url}).status_code == 200
    assert client.put(base + "/credentials", headers=other, json={"connection_url": url}).status_code == 404
    assert client.post(base + "/preview", headers=owner, json={"sql": "DROP TABLE items"}).status_code == 403
    assert client.post(base + "/preview", headers=owner, json={"sql": "DELETE FROM items WHERE id = 1"}).status_code == 403
    assert client.post(base + "/preview", headers=owner, json={"sql": "UPDATE items SET value = 99"}).status_code == 403
    assert client.post(base + "/preview", headers=owner, json={"sql": "UPDATE items SET value = 99 WHERE id = 1; DELETE FROM items"}).status_code == 422
    def preview(sql):
        response = client.post(base + "/preview", headers=owner, json={"sql": sql})
        assert response.status_code == 200, response.text
        return response.json()["token"]
    token = preview("UPDATE items SET value = 99 WHERE id = 1")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM items WHERE id=1")).scalar() == 10
    assert client.post(base + "/execute", headers=other, json={"token": token}).status_code == 404
    assert not client.post(f"/workspace/{cid}/query", headers=owner, json={"sql": "UPDATE items SET value=99 WHERE id=1"}).json()["success"]
    response = client.post(base + "/execute", headers=owner, json={"token": token})
    assert response.status_code == 200, response.text
    assert response.json()["affected_rows"] == 1
    assert client.post(base + "/execute", headers=owner, json={"token": token}).status_code == 409
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM items WHERE id=1")).scalar() == 99
    stale = preview("UPDATE items SET value=10 WHERE id=1")
    assert client.put(base + "/credentials", headers=owner, json={"connection_url": url}).status_code == 200
    assert client.post(base + "/execute", headers=owner, json={"token": stale}).status_code == 409
    db = next(client.app.dependency_overrides[get_db]())
    user = db.query(User).filter_by(username="writeowner").one()
    db.add(RoleAssignment(user_id=user.id, role="admin"))
    db.commit()
    db.close()
    token = preview("CREATE TABLE demo (id INTEGER PRIMARY KEY)")
    assert client.post(base + "/execute", headers=owner, json={"token": token}).status_code == 200
    token = preview("DELETE FROM items WHERE id = 2")
    assert client.post(base + "/execute", headers=owner, json={"token": token}).status_code == 200
    assert any(r["status"] == "committed" for r in client.get(base + "/audit", headers=owner).json())
    engine.dispose()


@pytest.mark.parametrize("sql", ["CREATE TABLE x AS SELECT 1", "GRANT ALL ON x TO y",
    "DROP TABLE x CASCADE", "UPDATE x SET y=pg_read_file('/etc/passwd') WHERE id=1",
    "INSERT INTO x VALUES (1) RETURNING *", "CREATE FUNCTION foo() RETURNS INT LANGUAGE SQL AS 'SELECT 1'"])
def test_mutation_policy_blocks_unsafe_statements(sql):
    with pytest.raises(ValueError):
        validate_mutation(sql, "postgresql", True)


def test_mutation_row_budget_rollback(tmp_path, monkeypatch):
    from app.core.mutations import execute_mutation, write_target
    root = tmp_path / "data"
    root.mkdir()
    path = root / "big.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER, value INTEGER)"))
        conn.execute(text("INSERT INTO items VALUES (:id, 1)"), [{"id": i} for i in range(1001)])
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(root))
    monkeypatch.setattr(settings, "WRITE_SQLITE_DIRECTORY", str(root))
    monkeypatch.setattr(settings, "ENABLE_SQL_MUTATIONS", True)
    target, args = write_target(url, url)
    with pytest.raises(ValueError):
        execute_mutation(target, args, "UPDATE items SET value=2", "Update")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT SUM(value) FROM items")).scalar() == 1001
    engine.dispose()
