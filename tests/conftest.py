import os
import sys
import shutil
import secrets
import tempfile
import socket
import ipaddress
from threading import local
from pathlib import Path
import pytest
from cryptography.fernet import Fernet

# Stop app/config.py from loading the real .env during tests;
# this must happen before any app.* import so load_dotenv() is a no-op.
# Ignore host proxy configuration (tests must never reach external services).
for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(key, None)

_ORIGINAL_CONNECT = socket.socket.connect
_ORIGINAL_CONNECT_EX = socket.socket.connect_ex
_ORIGINAL_SOCKETPAIR = socket.socketpair
_SOCKETPAIR = local()

def _guard_network(connect):
    def guarded(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            # Windows implements asyncio's private socketpair with a loopback
            # TCP connection. Allow only that standard-library operation,
            # never ordinary application loopback or external sockets.
            allowed = getattr(_SOCKETPAIR, "active", False) and ipaddress.ip_address(address[0]).is_loopback
            if not allowed:
                raise AssertionError("External network access is disabled in tests")
        return connect(sock, address)
    return guarded

def _guarded_socketpair(*args, **kwargs):
    _SOCKETPAIR.active = True
    try:
        return _ORIGINAL_SOCKETPAIR(*args, **kwargs)
    finally:
        _SOCKETPAIR.active = False


socket.socketpair = _guarded_socketpair
socket.socket.connect = _guard_network(_ORIGINAL_CONNECT)
socket.socket.connect_ex = _guard_network(_ORIGINAL_CONNECT_EX)

import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False

_TEST_TEMP_DIR = tempfile.mkdtemp(prefix="sqlagent_tests_")
_TEST_DB_PATH = Path(_TEST_TEMP_DIR) / "test.db"

os.environ["SECRET_KEY"] = secrets.token_hex(32)
os.environ["CONNECTION_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
os.environ["ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "30"
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_MODEL"] = ""
os.environ["GEMINI_FAST_MODEL"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["OPENAI_MODEL"] = ""
os.environ["OPENAI_FAST_MODEL"] = ""
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
os.environ["LLM_ROUTING_MODE"] = "priority"
os.environ["LOCAL_LLM_URL"] = ""
os.environ["LOCAL_LLM_MODEL"] = ""
os.environ["LOCAL_LLM_API_KEY"] = ""
os.environ["GROQ_API_KEY"] = "dummy-not-a-key"
os.environ["GROQ_MODEL"] = "test-model-primary"
os.environ["GROQ_FAST_MODEL"] = "test-model-fast"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_API_KEY"] = ""
os.environ["LANGCHAIN_API_KEY"] = ""
os.environ["LANGSMITH_ENDPOINT"] = "https://api.smith.langchain.com"
os.environ["LANGSMITH_PROJECT"] = "sqlagent-tests"
os.environ["APP_NAME"] = "AI SQL Agent"
os.environ["DEBUG"] = "false"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:8000"
os.environ["ALLOW_PRIVATE_TARGET_DATABASES"] = "false"
os.environ["LOCAL_SQLITE_DIRECTORY"] = ""
os.environ["ENABLE_SQL_MUTATIONS"] = "false"
os.environ["ENABLE_BACKGROUND_JOBS"] = "false"
os.environ["REDIS_URL"] = ""
os.environ["REDIS_REQUIRED"] = "false"
os.environ["METRICS_SCRAPE_TOKEN"] = ""
os.environ["WRITE_SQLITE_DIRECTORY"] = ""
os.environ["TARGET_POSTGRES_PORTS"] = "5432"
os.environ["TARGET_DATABASE_CA_FILE"] = ""
os.environ["ENABLE_MYSQL_TARGETS"] = "false"
os.environ["TARGET_MYSQL_PORTS"] = "3306"
os.environ["LOCAL_DUCKDB_DIRECTORY"] = ""
os.environ["MAX_QUERY_COMPLEXITY"] = "100"
os.environ["QUERY_TIMEOUT_SECONDS"] = "30"
os.environ["ENABLE_WRITE_OPERATIONS"] = "false"
os.environ["ENABLE_DELETE_OPERATIONS"] = "false"
os.environ["ENABLE_DDL_OPERATIONS"] = "false"
os.environ["AUTH_COOKIE_SECURE"] = "false"
os.environ["SESSION_EXPIRE_MINUTES"] = "480"
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["GOOGLE_REDIRECT_URI"] = "http://localhost:8000/auth/google/callback"
os.environ["GITHUB_CLIENT_ID"] = ""
os.environ["GITHUB_CLIENT_SECRET"] = ""
os.environ["GITHUB_REDIRECT_URI"] = "http://localhost:8000/auth/github/callback"


@pytest.fixture
def valid_secret_key() -> str:
    return secrets.token_hex(32)


@pytest.fixture
def valid_fernet_key() -> str:
    return Fernet.generate_key().decode()


def pytest_sessionfinish(session, exitstatus):
    if "app.database" in sys.modules:
        sys.modules["app.database"].engine.dispose()
    socket.socket.connect = _ORIGINAL_CONNECT
    socket.socket.connect_ex = _ORIGINAL_CONNECT_EX
    socket.socketpair = _ORIGINAL_SOCKETPAIR
    shutil.rmtree(_TEST_TEMP_DIR, ignore_errors=True)


@pytest.fixture
def client(tmp_path):
    """Fresh SQLite database and TestClient for every test; nothing is written to the repo."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.main import app
    from app.database import Base, get_db

    db_file = tmp_path / "test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    testing_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    from app.core.middleware import _auth_attempts
    _auth_attempts.clear()
    from app.core.request_budget import _local
    _local.clear()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
