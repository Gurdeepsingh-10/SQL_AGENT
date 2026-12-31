"""Encrypted connection management with bounded pools and target policy.

Public SaaS accepts PostgreSQL TCP targets on the configured allowed ports.
Private hosts require an explicit self-hosted opt-in. SQLite is only accepted
from a configured local data directory, and opened in read-only mode.
"""
from collections import OrderedDict
import hashlib
import ipaddress
from pathlib import Path
import socket
from threading import RLock
from urllib.parse import quote

import certifi
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.pool import NullPool

from app.config import settings
from app.utils.logger import logger

MAX_ENGINES = 16


class TargetPolicyError(ValueError):
    """Safe validation message for rejected database destinations."""


def resolve_target(host: str, port: int) -> str:
    """Resolve once, reject any prohibited address, pin the approved IP."""
    try:
        addresses = {
            ipaddress.ip_address(record[4][0])
            for record in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        }
    except (OSError, ValueError):
        raise TargetPolicyError("Database hostname could not be resolved.") from None
    if not addresses:
        raise TargetPolicyError("Database hostname has no addresses.")
    for address in addresses:
        if address.is_unspecified or address.is_multicast or address.is_link_local:
            raise TargetPolicyError("Database destination is not permitted.")
        if not settings.ALLOW_PRIVATE_TARGET_DATABASES and not address.is_global:
            raise TargetPolicyError("Private, loopback and reserved database addresses are not permitted.")
    # Prefer IPv4 for environments that lack IPv6 connectivity.
    return str(sorted(addresses, key=lambda addr: (addr.version, int(addr)))[0])


def target_options(connection_url: str):
    try:
        url = make_url(connection_url)
    except Exception:
        raise TargetPolicyError("Invalid database connection URL.") from None
    if url.drivername in {"postgresql", "postgresql+psycopg2"}:
        if not url.host or not url.username or not url.database:
            raise TargetPolicyError("A PostgreSQL hostname, user and database are required.")
        # Reject query-string overrides of host, port, socket, service, options,
        # password files, libpq SSL file paths and other driver options.
        if any(key != "sslmode" for key in url.query):
            raise TargetPolicyError("Unsupported PostgreSQL connection URL options.")
        sslmode = url.query.get("sslmode")
        if sslmode is not None and sslmode not in {"require", "verify-ca", "verify-full"}:
            raise TargetPolicyError("Remote connections require TLS.")
        port = url.port or 5432
        allowed_ports = {int(p.strip()) for p in settings.TARGET_POSTGRES_PORTS.split(",") if p.strip()}
        if port not in allowed_ports:
            raise TargetPolicyError("This PostgreSQL port is not permitted.")
        address = resolve_target(url.host, port)
        url = url.set(port=port, query={"sslmode": "verify-full"})
        return url, {
            "hostaddr": address, "sslrootcert": certifi.where(),
            "connect_timeout": 10,
            "options": f"-c statement_timeout={settings.QUERY_TIMEOUT_SECONDS * 1000} -c default_transaction_read_only=on",
        }
    if url.drivername == "sqlite":
        # Never expose arbitrary local files to hosted users.
        if not settings.LOCAL_SQLITE_DIRECTORY:
            raise TargetPolicyError("Local SQLite connections are disabled.")
        if url.query or not url.database or url.database == ":memory:":
            raise TargetPolicyError("Use an existing SQLite file in the configured data directory.")
        root = Path(settings.LOCAL_SQLITE_DIRECTORY).resolve()
        path = Path(url.database).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise TargetPolicyError("SQLite file is outside the configured directory or does not exist.")
        # Do not allow access to the application's own metadata database.
        internal = make_url(settings.DATABASE_URL)
        if internal.get_backend_name() == "sqlite" and internal.database and path == Path(internal.database).resolve():
            raise TargetPolicyError("The application's internal database is not a permitted target.")
        return make_url("sqlite:///file:" + quote(str(path), safe="/:") + "?mode=ro&uri=true"), {"check_same_thread": False}
    raise TargetPolicyError("Supported databases: PostgreSQL and opt-in local SQLite.")


class ConnectionManager:
    def __init__(self):
        self.encryption_key = settings.CONNECTION_ENCRYPTION_KEY.encode()
        self.cipher = Fernet(self.encryption_key)
        self._engine_cache: OrderedDict[int, tuple[str, Engine]] = OrderedDict()
        self._lock = RLock()

    def encrypt_connection_url(self, url: str) -> str:
        return self.cipher.encrypt(url.encode()).decode()

    def decrypt_connection_url(self, encrypted_url: str) -> str:
        return self.cipher.decrypt(encrypted_url.encode()).decode()

    def test_connection(self, connection_url: str) -> tuple[bool, str | None]:
        engine = None
        try:
            url, args = target_options(connection_url)
            engine = create_engine(url, poolclass=NullPool, connect_args=args, hide_parameters=True)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True, None
        except TargetPolicyError as exc:
            return False, str(exc)
        except Exception as exc:
            logger.warning("Connection test failed (%s)", type(exc).__name__)
            return False, "Database connectivity or TLS validation failed."
        finally:
            if engine:
                engine.dispose()

    def get_engine(self, connection_id: int, connection_url: str) -> Engine:
        fingerprint = hashlib.sha256(connection_url.encode()).hexdigest()
        with self._lock:
            cached = self._engine_cache.get(connection_id)
            if cached and cached[0] == fingerprint:
                self._engine_cache.move_to_end(connection_id)
                return cached[1]
            url, args = target_options(connection_url)
            engine = create_engine(
                url, connect_args=args, hide_parameters=True, pool_size=2, max_overflow=1,
                pool_pre_ping=True, pool_timeout=5, pool_recycle=300,
            )
            if cached:
                cached[1].dispose()
            self._engine_cache[connection_id] = (fingerprint, engine)
            self._engine_cache.move_to_end(connection_id)
            while len(self._engine_cache) > MAX_ENGINES:
                _, (_, old_engine) = self._engine_cache.popitem(last=False)
                old_engine.dispose()
            return engine

    def close_connection(self, connection_id: int):
        with self._lock:
            cached = self._engine_cache.pop(connection_id, None)
            if cached:
                cached[1].dispose()

    def close_all_connections(self):
        with self._lock:
            for _, engine in self._engine_cache.values():
                engine.dispose()
            self._engine_cache.clear()


connection_manager = ConnectionManager()
