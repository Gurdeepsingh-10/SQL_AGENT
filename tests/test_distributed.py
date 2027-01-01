from app.config import settings
from app.core import distributed


class FakeRedis:
    def __init__(self):
        self.entries = {}
    def eval(self, code, key_count, key, ttl):
        self.entries[key] = self.entries.get(key, 0) + 1
        return self.entries[key]
    def get(self, key):
        return self.entries.get(key)
    def setex(self, key, ttl, value):
        assert ttl == 30
        self.entries[key] = value
    def delete(self, key):
        self.entries.pop(key, None)
    def ping(self):
        return True


def test_shared_rate_limit_and_schema_cache(monkeypatch):
    cache = FakeRedis()
    monkeypatch.setattr(distributed, "redis_client", lambda: cache)
    monkeypatch.setattr(settings, "REDIS_REQUIRED", True)
    assert distributed.rate_limit("peer", 2)
    assert distributed.rate_limit("peer", 2)
    assert not distributed.rate_limit("peer", 2)
    assert distributed.rate_limit("other", 2)
    distributed.save_schema(1, 3, "encrypted-url", {"tables": ["items"]})
    assert distributed.cached_schema(1, 3, "encrypted-url") == {"tables": ["items"]}
    assert distributed.cached_schema(2, 3, "encrypted-url") is None
    assert distributed.cached_schema(1, 3, "different") is None
    distributed.invalidate_schema(1, 3, "encrypted-url")
    assert distributed.cached_schema(1, 3, "encrypted-url") is None
    distributed.check_redis()


def test_required_rate_limit_fails_closed(monkeypatch):
    import pytest
    monkeypatch.setattr(settings, "REDIS_REQUIRED", True)
    monkeypatch.setattr(distributed, "redis_client", lambda: None)
    with pytest.raises(RuntimeError):
        distributed.rate_limit("peer")


def test_metrics_scrape_token_is_scoped(client, monkeypatch):
    token = "a" * 64
    monkeypatch.setattr(settings, "METRICS_SCRAPE_TOKEN", token)
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer " + token}).status_code == 200
    assert client.get("/connections/list", headers={"Authorization": "Bearer " + token}).status_code == 401
