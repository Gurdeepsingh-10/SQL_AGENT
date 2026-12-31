"""Public-only compression, metadata backup and local cache tests."""
import gzip
import sqlite3
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.core.static_assets import CompressedStaticFiles
from app.core import distributed
from app.backup import backup_sqlite
from app.config import settings
import pytest


def test_public_compression_negotiation(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    raw = b"const x = 1;\n" * 100
    (assets / "index-hashed.js").write_bytes(raw)
    (assets / "index-hashed.js.gz").write_bytes(gzip.compress(raw))
    # Test representation selection without requiring a Brotli decoder.
    (assets / "index-hashed.js.br").write_bytes(b"brotli-fixture")
    app = FastAPI()
    app.mount("/static", CompressedStaticFiles(directory=tmp_path))
    with TestClient(app) as client:
        url = "/static/assets/index-hashed.js"
        response = client.get(url, headers={"Accept-Encoding": "gzip, br;q=0"})
        assert response.content == raw and response.headers["content-encoding"] == "gzip"
        assert response.headers["vary"] == "Accept-Encoding"
        assert client.head(url, headers={"Accept-Encoding": "br, gzip"}).headers["content-encoding"] == "br"
        response = client.get(url, headers={"Accept-Encoding":"identity, gzip;q=0, br;q=0"})
        assert response.content == raw and "content-encoding" not in response.headers


def test_metadata_backup_without_overwrite(tmp_path):
    target = tmp_path / "metadata.db"
    saved = tmp_path / "backup.db"
    with sqlite3.connect(target) as conn:
        conn.execute("CREATE TABLE items (value INTEGER)")
        conn.execute("INSERT INTO items VALUES (42)")
    backup_sqlite(target, saved)
    with sqlite3.connect(saved) as conn:
        assert conn.execute("SELECT value FROM items").fetchone()[0] == 42
    with pytest.raises(ValueError):
        backup_sqlite(target, saved)
    with pytest.raises(ValueError):
        backup_sqlite(target, target)


def test_local_cache_scoped_and_invalidated(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", False)
    distributed.save_schema(987, 654, "test-fingerprint", {"tables": ["items"]})
    assert distributed.cached_schema(987, 654, "test-fingerprint") == {"tables": ["items"]}
    assert distributed.cached_schema(989, 654, "test-fingerprint") is None
    distributed.invalidate_schema(987, 654, "test-fingerprint")
    assert distributed.cached_schema(987, 654, "test-fingerprint") is None


def test_sensitive_responses_are_not_compressed(client):
    response = client.get("/health", headers={"Accept-Encoding": "br, gzip"})
    assert "content-encoding" not in response.headers
    assert response.headers["X-Request-ID"]
