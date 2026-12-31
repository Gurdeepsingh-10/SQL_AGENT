from tests.test_workspace import register


def test_keys_scoped_revocable(client):
    owner, other = register(client, "keyowner"), register(client, "keyother")
    response = client.post("/api-keys", headers=owner, json={"label": "CLI"})
    assert response.status_code == 201
    key = response.json()
    service = {"Authorization": "Bearer " + key["token"]}
    assert client.get("/connections/list", headers=service).status_code == 200
    assert client.post("/analytics/convert", headers=service, json={"sql": "SELECT 1", "source": "sqlite", "target": "postgresql"}).status_code == 200
    assert client.get("/api-keys", headers=service).status_code == 401
    assert client.get("/providers/status", headers=service).status_code == 401
    assert client.post("/mutations/1/execute", headers=service, json={"token": "t" * 40}).status_code == 401
    assert client.get("/workspace/999/schema", headers=service).status_code == 404
    assert client.delete(f"/api-keys/{key['id']}", headers=other).status_code == 404
    assert "token" not in client.get("/api-keys", headers=owner).json()[0]
    assert client.delete(f"/api-keys/{key['id']}", headers=owner).status_code == 204
    assert client.get("/connections/list", headers=service).status_code == 401
