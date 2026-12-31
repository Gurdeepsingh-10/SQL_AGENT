import socket
import pytest
from app.config import settings
from app.core.connection_manager import target_options, TargetPolicyError


@pytest.mark.parametrize("url", [
    "sqlite:////etc/passwd",
    "postgresql://user:pass@db.example.com/db?host=/var/run/postgresql",
    "postgresql://user:pass@db.example.com/db?sslmode=disable",
    "postgresql://user:pass@db.example.com:22/db",
    "mysql://user:pass@db.example.com/db",
])
def test_restricted_target_options(url):
    with pytest.raises(TargetPolicyError):
        target_options(url)


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_private_resolution_rejected(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kw: [(0, 0, 0, "", (address, 5432))])
    with pytest.raises(TargetPolicyError):
        target_options("postgresql://user:pass@db.example.com/db")


def test_tls_and_ssrf_pin(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kw: [(0, 0, 0, "", ("8.8.8.8", 5432))])
    url, args = target_options("postgresql://user:pass@db.example.com/db?sslmode=require")
    assert url.query["sslmode"] == "verify-full"
    assert url.drivername == "postgresql+psycopg2"
    assert url.host == "db.example.com"
    assert args["hostaddr"] == "8.8.8.8"
    assert "default_transaction_read_only=on" in args["options"]


def test_mixed_dns_resolution_rejected(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kw: [
        (0, 0, 0, "", ("8.8.8.8", 5432)), (0, 0, 0, "", ("10.0.0.5", 5432))
    ])
    with pytest.raises(TargetPolicyError):
        target_options("postgresql://user:pass@db.example.com/db")


def test_sqlite_directory_boundary(tmp_path, monkeypatch):
    root = tmp_path / "allowed"
    root.mkdir()
    inside = root / "demo.db"
    inside.touch()
    outside = tmp_path / "outside.db"
    outside.touch()
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(root))
    url, _ = target_options(f"sqlite:///{inside}")
    assert url.query["mode"] == "ro"
    with pytest.raises(TargetPolicyError):
        target_options(f"sqlite:///{outside}")
