"""Assistant context, data isolation, metrics, and reviewed write integration."""
import pytest
from sqlalchemy import create_engine, text
from app.config import settings
from app.core.llm_gateway import gateway
from app.core.agent.nodes import nlp, sql_gen
from tests.test_workspace import register


def test_chat_followup_is_connection_scoped_and_mutations_need_approval(client, tmp_path, monkeypatch):
    root = tmp_path / "chat"
    root.mkdir()
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(root))
    monkeypatch.setattr(settings, "WRITE_SQLITE_DIRECTORY", str(root))
    monkeypatch.setattr(settings, "ENABLE_SQL_MUTATIONS", True)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-only")
    owner = register(client, "chatowner")
    other = register(client, "chatother")
    ids = []
    for name in ("first", "second"):
        url = f"sqlite:///{root / (name + '.db')}"
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, value INTEGER)"))
            conn.execute(text("INSERT INTO items VALUES (1, 10), (2, 20)"))
        engine.dispose()
        added = client.post("/connections/add", headers=owner, json={"connection_name": name, "connection_url": url})
        assert added.status_code == 201, added.text
        ids.append(added.json()["id"])
    seen = []
    def classify(question, schema, history):
        seen.append(history)
        intent = "UPDATE" if "change" in question else "QUERY"
        return {"intent": intent, "confidence": .99, "entities": {"tables": ["items"]},
                "resolved_query": question, "reasoning": "", "sub_tasks": []}
    monkeypatch.setattr(nlp, "classify_intent", classify)
    def generate(**kwargs):
        return {"sql": "UPDATE items SET value = 40 WHERE id = 1" if kwargs["intent"] == "UPDATE" else "SELECT id, value FROM items ORDER BY id"}
    monkeypatch.setattr(sql_gen, "generate_sql", generate)
    def ask(cid, question):
        result = client.post("/agent/query", headers=owner, json={"query": question, "connection_id": cid, "allow_external_ai": True, "confirmed": True})
        assert result.status_code == 200, result.text
        return result.json()
    first, second = ids
    path = f"/agent/conversations/{first}"
    assert ask(first, "Show my items")["result_count"] == 2
    assert ask(first, "Sort those again")["success"]
    assert seen[0] == [] and any("Show my items" in m["content"] for m in seen[1])
    assert ask(second, "Show my second items")["success"]
    assert seen[2] == []
    assert client.get(path, headers=other).status_code == 404
    assert client.get(path + "/metrics", headers=other).status_code == 404
    assert client.delete(path, headers=other).status_code == 404
    turns = client.get(path, headers=owner).json()
    assert len(turns) == 2 and "results" not in turns[0]
    assert client.get(path + "/metrics", headers=owner).json()["assistant"]["requests"] == 2
    proposed = ask(first, "change value to 40 for id 1")
    assert proposed["success"] and proposed["requires_confirmation"] and proposed["confirmation_risk"] == "CONFIRM"
    url = f"sqlite:///{root / 'first.db'}"
    engine = create_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM items WHERE id=1")).scalar() == 10
    base = f"/mutations/{first}"
    assert client.put(base+"/credentials", headers=owner, json={"connection_url":url}).status_code == 200
    preview = client.post(base+"/preview", headers=owner,json={"sql":proposed["pending_sql"]})
    assert preview.status_code == 200, preview.text
    assert client.post(base+"/execute",headers=owner,json={"token":preview.json()["token"]}).status_code == 200
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM items WHERE id=1")).scalar() == 40
    assert client.get(path + "/metrics", headers=owner).json()["database"]["committed_changes"] == 1
    assert client.delete(path,headers=owner).status_code == 204
    assert client.get(path,headers=owner).json() == []
    assert ask(first,"Show items after reset")["success"] and seen[-1] == []
    assert len(client.get(f"/agent/conversations/{second}",headers=owner).json()) == 1
    engine.dispose()


def test_transaction_plan_atomic_commit_and_rollback(tmp_path, monkeypatch):
    from app.core.mutations import validate_mutation_plan, execute_mutation, write_target
    root = tmp_path / "transaction"
    root.mkdir()
    url = f"sqlite:///{root / 'target.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, value INTEGER)"))
        conn.execute(text("INSERT INTO items VALUES (1,10),(2,20)"))
    monkeypatch.setattr(settings,"LOCAL_SQLITE_DIRECTORY",str(root))
    monkeypatch.setattr(settings,"WRITE_SQLITE_DIRECTORY",str(root))
    monkeypatch.setattr(settings,"ENABLE_SQL_MUTATIONS",True)
    target,args=write_target(url,url)
    def commit(sql):
        canonical, risk, kind = validate_mutation_plan(sql,"sqlite",False)
        assert kind == "Transaction"
        return execute_mutation(target,args,canonical,kind)
    assert commit("BEGIN; UPDATE items SET value=30 WHERE id=1; UPDATE items SET value=40 WHERE id=2; COMMIT;")["affected_rows"] == 2
    with pytest.raises(Exception):
        commit("BEGIN; UPDATE items SET value=999 WHERE id=1; INSERT INTO items VALUES (2,0); COMMIT;")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT SUM(value) FROM items")).scalar() == 70
    for sql in ("BEGIN; DELETE FROM items; COMMIT;", "BEGIN; UPDATE items SET value=0 WHERE id=1; ROLLBACK;",
                "BEGIN; GRANT ALL ON items TO alice; COMMIT;", "BEGIN; CREATE TABLE test (id INTEGER); COMMIT;",
                "UPDATE items SET value=99 WHERE id=1; UPDATE items SET value=99 WHERE id=2"):
        with pytest.raises((ValueError,PermissionError)):
            validate_mutation_plan(sql,"sqlite",False)
    engine.dispose()
