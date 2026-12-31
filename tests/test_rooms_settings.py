"""Disposable end-to-end tests for settings and collaborative room boundaries."""
from sqlalchemy import create_engine, text
from app.config import settings
from app.core.security import get_password_hash
from tests.test_workspace import register


def test_profile_and_provider_settings(client):
    owner = register(client, "profileowner")
    other = register(client, "profileother")
    profile = {"username": "GurdeepTest", "display_name": "Gurdeep Test", "theme": "dark",
               "provider_mode": "personal", "page_size": 50}
    assert client.put("/settings/profile", headers=owner, json={**profile, "role": "admin"}).status_code == 422
    response = client.put("/settings/profile", headers=owner, json=profile)
    assert response.status_code == 200, response.text
    assert response.json()["username"] == profile["username"]
    assert response.json()["role"] == "user"
    assert client.get("/settings/profile", headers=owner).json()["page_size"] == 50
    assert client.get("/settings/profile", headers=other).json()["username"] == "profileother"
    assert client.put("/settings/profile", headers=other, json=profile).status_code == 409
    secret = "test-secret-not-real"
    assert client.put("/providers/keys/openai", headers=owner, json={"api_key": secret, "model": "test-model"}).status_code == 200
    status = client.get("/providers/status", headers=owner)
    assert status.json()["personal"]["openai"] and status.json()["models"]["openai"] == "test-model"
    assert secret not in status.text
    assert not client.get("/providers/status", headers=other).json()["personal"]["openai"]
    assert client.get("/settings/integrations", headers=owner).status_code == 200
    assert get_password_hash("test-password").startswith("$argon2id$")


def test_shared_room_permissions_and_drafts(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(settings, "WRITE_SQLITE_DIRECTORY", str(tmp_path))
    url = f"sqlite:///{tmp_path / 'shared.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, title TEXT)"))
        conn.execute(text("INSERT INTO items VALUES (1, 'private-row-sentinel')"))
    owner = register(client, "roomowner")
    editor = register(client, "roomeditor")
    viewer = register(client, "roomviewer")
    outsider = register(client, "roomoutsider")
    response = client.post("/connections/add", headers=owner, json={"connection_name": "Shared DB", "connection_url": url})
    assert response.status_code == 201, response.text
    cid = response.json()["id"]
    body = {"name": "Shared analysis", "connection_id": cid, "share_read_access": True, "allow_ai": False}
    assert client.post("/rooms", headers=outsider, json=body).status_code == 404
    h = {**owner, "Idempotency-Key": "test-key-123"}
    response = client.post("/rooms", headers=h, json=body)
    assert response.status_code == 201, response.text
    rid = response.json()["id"]
    assert client.post("/rooms", headers=h, json=body).json()["id"] == rid
    assert client.post("/rooms", headers=h, json={**body, "name": "Different"}).status_code == 409
    base = f"/rooms/{rid}"
    assert client.get(base, headers=outsider).status_code == 404
    for member, role in [(editor, "editor"), (viewer, "viewer")]:
        invite = client.post(base+"/invites", headers=owner, json={"role": role})
        assert invite.status_code == 201, invite.text
        token = invite.json()["token"]
        assert client.post("/rooms/join", headers=member, json={"token": token}).json()["role"] == role
        assert client.post("/rooms/join", headers=outsider, json={"token": token}).status_code == 404
    state = client.get(base, headers=editor)
    assert state.status_code == 200, state.text
    assert len(state.json()["members"]) == 3 and url not in state.text
    assert client.get(base+"/schema", headers=viewer).json()["tables"][0]["name"] == "items"
    draft = {"sql": "SELECT * FROM items", "expected_version": 1}
    assert client.put(base+"/draft", headers=viewer, json=draft).status_code == 403
    assert client.put(base+"/draft", headers=editor, json=draft).json()["draft_version"] == 2
    assert client.put(base+"/draft", headers=owner, json=draft).status_code == 409
    assert client.post(base+"/query", headers=viewer, json={"sql":"SELECT 1"}).status_code == 403
    result = client.post(base+"/query", headers=editor, json={"sql":"SELECT * FROM items"})
    assert result.status_code == 200, result.text
    assert result.json()["data"][0]["title"] == "private-row-sentinel"
    assert not client.post(base+"/query", headers=editor, json={"sql":"DELETE FROM items"}).json()["success"]
    history = client.get(base+"/turns", headers=viewer)
    assert len(history.json()) == 2 and "private-row-sentinel" not in history.text
    assert client.post("/agent/query", headers=editor, json={"room_id":rid,"query":"show items","allow_external_ai":True}).status_code == 403
    assert client.get(f"/workspace/{cid}/schema", headers=editor).status_code == 404
    assert client.delete(f"/connections/{cid}", headers=owner).status_code == 409
    eid = client.get("/auth/me", headers=editor).json()["id"]
    assert client.put(base+f"/members/{eid}",headers=owner,json={"role":"viewer"}).status_code==200
    assert client.post(base+"/query",headers=editor,json={"sql":"SELECT 1"}).status_code==403
    assert client.put(base+f"/members/{eid}",headers=editor,json={"role":"editor"}).status_code==403
    token=client.post(base+"/invites",headers=owner,json={"role":"editor"}).json()["token"]
    assert client.delete(base+"/invites",headers=owner).status_code==204
    assert client.post("/rooms/join",headers=outsider,json={"token":token}).status_code==404
    assert client.delete(base+f"/members/{eid}", headers=owner).status_code == 204
    assert client.get(base, headers=editor).status_code == 404
    assert client.delete(base, headers=owner).status_code == 204
    assert client.get(base, headers=viewer).status_code == 404
    assert client.post(f"/mutations/{cid}/enable-local", headers=owner).status_code == 403
    monkeypatch.setattr(settings, "ENABLE_SQL_MUTATIONS", True)
    assert client.post(f"/mutations/{cid}/enable-local", headers=owner).status_code == 200
    assert client.get(f"/mutations/{cid}/status", headers=owner).json()["configured"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM items")).scalar() == 1
    engine.dispose()


def test_room_ai_context_is_shared_but_private_connection_isolated(client, tmp_path, monkeypatch):
    from app.core.agent.nodes import nlp, sql_gen
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(tmp_path))
    url = f"sqlite:///{tmp_path / 'ai.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, value INTEGER)"))
        conn.execute(text("INSERT INTO items VALUES (1, 10)"))
    owner = register(client, "airoomowner")
    editor = register(client, "airoomeditor")
    cid = client.post("/connections/add", headers=owner, json={"connection_name":"AI DB","connection_url":url}).json()["id"]
    rid = client.post("/rooms",headers=owner,json={"name":"AI room","connection_id":cid,"share_read_access":True,"allow_ai":True}).json()["id"]
    token = client.post(f"/rooms/{rid}/invites",headers=owner,json={"role":"editor"}).json()["token"]
    assert client.post("/rooms/join",headers=editor,json={"token":token}).status_code == 200
    seen = []
    def classify(question, schema, history):
        seen.append(history)
        return {"intent":"UPDATE" if "change" in question else "QUERY","confidence":.99,"entities":{"tables":["items"]},"resolved_query":question,"reasoning":"","sub_tasks":[]}
    monkeypatch.setattr(nlp, "classify_intent", classify)
    monkeypatch.setattr(sql_gen, "generate_sql", lambda **kw: {"sql":"UPDATE items SET value=99 WHERE id=1" if kw["intent"]=="UPDATE" else "SELECT * FROM items"})
    def ask(headers, **kwargs):
        response=client.post("/agent/query",headers=headers,json={"allow_external_ai":True,**kwargs})
        assert response.status_code == 200, response.text
        return response.json()
    assert ask(owner,connection_id=cid,query="Private context")["success"]
    assert ask(owner,room_id=rid,query="Shared first")["success"]
    assert seen[-1] == []
    assert ask(editor,room_id=rid,query="Shared followup")["success"]
    assert any("Shared first" in message["content"] for message in seen[-1])
    assert not any("Private context" in message["content"] for message in seen[-1])
    proposal=ask(editor,room_id=rid,query="change value")
    assert proposal["requires_confirmation"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM items")).scalar()==10
    assert len(client.get(f"/rooms/{rid}/turns",headers=owner).json())==3
    assert len(client.get(f"/agent/conversations/{cid}",headers=owner).json())==1
    engine.dispose()
