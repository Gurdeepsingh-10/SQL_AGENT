import httpx
from app.config import settings
from app.core.llm_gateway import LLMGateway, Provider, provider_scope
from app.api.routes.providers import choose_providers
from app.database import get_db
from app.models.user import User
from app.models.workspace import PersonalLLMKey
from tests.test_workspace import register


def test_personal_keys_encrypted_scoped_no_cloud_fallback(client, monkeypatch):
    owner = register(client, "byokowner")
    other = register(client, "byokother")
    monkeypatch.setattr(settings, "GROQ_MODEL", "test-model")
    assert client.put("/providers/keys/groq", headers=owner, json={"api_key": "private-user-key"}).status_code == 200
    assert client.get("/providers/status", headers=owner).json()["personal"]["groq"]
    assert not client.get("/providers/status", headers=other).json()["personal"]["groq"]
    generator = client.app.dependency_overrides[get_db]()
    db = next(generator)
    row = db.query(PersonalLLMKey).one()
    assert "private-user-key" not in row.encrypted_key
    user = db.query(User).filter_by(username="byokowner").one()
    providers = choose_providers(db, user, "personal")
    generator.close()
    calls = []
    def mock(request):
        calls.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    gateway = LLMGateway(lambda: httpx.Client(transport=httpx.MockTransport(mock)))
    with provider_scope(providers):
        assert gateway.complete("test-model", [{"content": "test"}]) == "ok"
    assert calls == ["Bearer private-user-key"]
    assert client.delete("/providers/keys/groq", headers=other).status_code == 204
    assert client.get("/providers/status", headers=owner).json()["personal"]["groq"]
    assert client.delete("/providers/keys/groq", headers=owner).status_code == 204


def test_local_provider_only_and_circuit_isolation():
    calls = []
    def mock(request):
        calls.append((request.url.host, request.headers.get("authorization")))
        if request.headers.get("authorization") == "Bearer exhausted":
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    gateway = LLMGateway(lambda: httpx.Client(transport=httpx.MockTransport(mock)))
    from app.core.llm_gateway import LLMUnavailable
    import pytest
    with provider_scope([Provider("groq", "https://api.groq.com/", "exhausted", "m", "m")]):
        with pytest.raises(LLMUnavailable):
            gateway.complete("m", [{"content": "a"}])
    with provider_scope([Provider("groq", "https://api.groq.com/", "different", "m", "m")]):
        assert gateway.complete("m", [{"content": "a"}]) == "ok"
    with provider_scope([Provider("local", "http://localhost:11434/v1/chat/completions", "", "m", "m")]):
        assert gateway.complete("m", [{"content": "a"}]) == "ok"
    assert calls[-1] == ("localhost", None)
