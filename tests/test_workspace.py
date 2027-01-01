from sqlalchemy import create_engine, text
from app.config import settings


def register(client, username):
    body = {"email": f"{username}@example.com", "username": username, "password": "safe-test-password"}
    assert client.post("/auth/register", json=body).status_code == 201
    token = client.post("/auth/login", json={"email": body["email"], "password": body["password"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_workspace_end_to_end(client, tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    path = data_dir / "items.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, title TEXT)"))
        conn.execute(text("INSERT INTO items VALUES (1, 'hello'), (2, 'world')"))
    engine.dispose()
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(data_dir))
    owner = register(client, "workspaceowner")
    other = register(client, "workspaceother")
    response = client.post("/connections/add", headers=owner,
                           json={"connection_name": "Test data", "connection_url": f"sqlite:///{path}"})
    assert response.status_code == 201, response.text
    prefix = f"/workspace/{response.json()['id']}"
    assert client.get(prefix + "/schema", headers=other).status_code == 404
    assert client.get(prefix + "/schema").status_code == 401
    schema = client.get(prefix + "/schema", headers=owner).json()
    assert schema["tables"][0]["name"] == "items"
    result = client.post(prefix + "/query", headers=owner, json={"sql": "SELECT * FROM items ORDER BY id"}).json()
    assert result["success"] and result["data"][0]["title"] == "hello"
    blocked = client.post(prefix + "/query", headers=owner, json={"sql": "DELETE FROM items"}).json()
    assert not blocked["success"]
    assert client.post(prefix + "/query", headers=other, json={"sql": "SELECT 1"}).status_code == 404
    assert client.post(prefix + "/explain", headers=owner, json={"sql": "SELECT * FROM items"}).json()["success"]
    assert len(client.get(prefix + "/history", headers=owner).json()) == 2
    saved = client.post(prefix + "/saved", headers=owner, json={"name": "All items", "sql": "SELECT * FROM items"})
    assert saved.status_code == 201
    saved = saved.json()
    endpoint = prefix + f"/saved/{saved['id']}"
    assert client.get(endpoint + "/versions", headers=other).status_code == 404
    update = {"name": "Updated", "sql": "SELECT title FROM items", "expected_version": 1}
    assert client.put(endpoint, headers=owner, json=update).json()["version"] == 2
    assert client.put(endpoint, headers=owner, json=update).status_code == 409
    assert [v["version"] for v in client.get(endpoint + "/versions", headers=owner).json()] == [2, 1]
    assert client.delete(endpoint, headers=owner).status_code == 204
    assert client.delete(prefix + "/history", headers=owner).status_code == 204
    assert client.get(prefix + "/history", headers=owner).json() == []
    assert client.delete(f"/connections/{response.json()['id']}", headers=owner).status_code == 204
