from tests.test_workspace import register


def test_team_roles_and_versioned_sql(client):
    owner = register(client, "teamowner")
    other = register(client, "teammember")
    stranger = register(client, "teamstranger")
    other_id = client.get("/auth/me", headers=other).json()["id"]
    team = client.post("/teams", headers=owner, json={"name": "Analytics"}).json()
    base = "/teams/" + str(team["id"])
    assert client.get(base + "/queries", headers=stranger).status_code == 404
    assert client.put(base + "/members", headers=owner, json={"user_id": other_id, "role": "viewer"}).status_code == 200
    q = {"name": "Revenue", "sql": "SELECT 1"}
    assert client.post(base + "/queries", headers=other, json=q).status_code == 403
    row = client.post(base + "/queries", headers=owner, json=q).json()
    assert client.get(base + "/queries", headers=other).json() == [row]
    assert client.put(base + "/members", headers=other, json={"user_id": other_id, "role": "editor"}).status_code == 403
    assert client.put(base + "/members", headers=owner, json={"user_id": other_id, "role": "editor"}).status_code == 200
    endpoint = base + "/queries/" + str(row["id"])
    assert client.put(endpoint, headers=other, json={**q, "sql": "SELECT 2", "expected_version": 1}).json()["version"] == 2
    assert client.put(endpoint, headers=owner, json={**q, "expected_version": 1}).status_code == 409
    assert len(client.get(endpoint + "/versions", headers=owner).json()) == 2
    assert client.delete(base, headers=other).status_code == 403
    assert client.delete(base, headers=owner).status_code == 204
    assert client.get(base + "/queries", headers=other).status_code == 404
