import json
import httpx
import pytest
from app.config import settings
from app.core.llm_gateway import LLMGateway, LLMUnavailable


def configured(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "GROQ_MODEL", "groq-primary")
    monkeypatch.setattr(settings, "GROQ_FAST_MODEL", "groq-fast")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-primary")
    monkeypatch.setattr(settings, "GEMINI_FAST_MODEL", "gemini-fast")


def test_gateway_rate_limit_fallback_and_circuit(monkeypatch):
    configured(monkeypatch)
    calls = []
    def handler(request):
        calls.append((request.url.host, json.loads(request.content)["model"]))
        if request.url.host == "api.groq.com":
            return httpx.Response(429, headers={"Retry-After": "60"})
        return httpx.Response(200,json={"choices":[{"message":{"content":"SELECT 1"}}]})
    gateway=LLMGateway(lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    messages=[{"role":"user","content":"test"}]
    assert gateway.complete("groq-fast",messages) == "SELECT 1"
    assert gateway.complete("groq-fast",messages) == "SELECT 1"
    assert calls == [("api.groq.com","groq-fast"),("generativelanguage.googleapis.com","gemini-fast"),
                     ("generativelanguage.googleapis.com","gemini-fast")]


def test_gateway_opt_in_round_robin(monkeypatch):
    configured(monkeypatch)
    monkeypatch.setattr(settings,"LLM_ROUTING_MODE","round_robin")
    calls=[]
    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(200,json={"choices":[{"message":{"content":"OK"}}]})
    gateway=LLMGateway(lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    for _ in range(4):
        assert gateway.complete("groq-primary",[{"content":"test"}]) == "OK"
    assert calls == ["api.groq.com","generativelanguage.googleapis.com"] * 2


def test_gateway_missing_credentials_and_failure_are_safe(monkeypatch):
    monkeypatch.setattr(settings,"GROQ_API_KEY","")
    monkeypatch.setattr(settings,"GEMINI_API_KEY","")
    with pytest.raises(LLMUnavailable, match="No configured"):
        LLMGateway().complete("test",[{"content":"test"}])


def test_agent_requires_explicit_ai_consent(client):
    body={"email":"ai@example.com","username":"aiuser","password":"test-password"}
    client.post("/auth/register",json=body)
    token=client.post("/auth/login",json={"email":body["email"],"password":body["password"]}).json()["access_token"]
    response=client.post("/agent/query",headers={"Authorization":"Bearer "+token},json={"query":"show all rows"})
    assert response.status_code==400


def test_agent_graph_with_mocked_provider_and_real_read_only_db(client,tmp_path,monkeypatch):
    from sqlalchemy import create_engine, text
    from app.core.llm_gateway import gateway
    from app.config import settings
    directory=tmp_path/"agentdata"
    directory.mkdir()
    dbfile=directory/"demo.db"
    engine=create_engine(f"sqlite:///{dbfile}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE things (id INTEGER PRIMARY KEY, label TEXT)"))
        connection.execute(text("INSERT INTO things VALUES (1,'alpha'),(2,'beta')"))
    engine.dispose()
    monkeypatch.setattr(settings,"LOCAL_SQLITE_DIRECTORY",str(directory))
    body={"email":"agent@example.com","username":"agentuser","password":"test-password"}
    client.post("/auth/register",json=body)
    token=client.post("/auth/login",json={"email":body["email"],"password":body["password"]}).json()["access_token"]
    headers={"Authorization":"Bearer "+token}
    conn=client.post("/connections/add",headers=headers,json={"connection_name":"Agent demo","connection_url":f"sqlite:///{dbfile}"})
    assert conn.status_code==201,conn.text
    monkeypatch.setattr(gateway,"complete",lambda **kw:'{"sql":"SELECT id, label FROM things ORDER BY id","chart_config":null}')
    response=client.post("/agent/query",headers=headers,json={"query":"Show all rows from things","connection_id":conn.json()["id"],"allow_external_ai":True})
    assert response.status_code==200,response.text
    data=response.json()
    assert data["success"] and data["results"]==[{"id":1,"label":"alpha"},{"id":2,"label":"beta"}],data


def test_gateway_bounds_provider_response(monkeypatch):
    configured(monkeypatch)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    gateway = LLMGateway(lambda: httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"x" * 600000))))
    with pytest.raises(LLMUnavailable):
        gateway.complete("groq-primary", [{"content": "test"}])
