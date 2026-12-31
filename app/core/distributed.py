"""Optional Redis coordination. Never cache query results, credentials or prompts."""
import hashlib
import json
from functools import lru_cache
import time
from app.config import settings
from redis import Redis
from cachetools import TTLCache
from threading import RLock

_local_schema = TTLCache(maxsize=128, ttl=30)
_schema_lock = RLock()


@lru_cache(maxsize=2)
def _redis(url):
    return Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1,
                          decode_responses=True, max_connections=12)


def redis_client():
    return _redis(settings.REDIS_URL) if settings.REDIS_URL else None


def rate_limit(peer, maximum=12, interval=60):
    """Atomic window across replicas; None signals no distributed backend."""
    client = redis_client()
    if client is None:
        if settings.REDIS_REQUIRED:
            raise RuntimeError("Required rate-limit service is not configured")
        return None
    identity = hashlib.sha256(peer.encode()).hexdigest()
    window = int(time.time()) // interval
    key = f"sqla:v2:auth:{identity}:{window}"
    try:
        value = client.eval(
            "local n=redis.call('INCR',KEYS[1]); "
            "if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n",
            1, key, interval + 1)
        return int(value) <= maximum
    except Exception:
        if settings.REDIS_REQUIRED:
            raise
        return None


def _schema_key(user_id, connection_id, fingerprint):
    return f"sqla:v2:schema:{user_id}:{connection_id}:{hashlib.sha256(fingerprint.encode()).hexdigest()}"


def cached_schema(user_id, connection_id, fingerprint):
    client = redis_client()
    if client:
        try:
            value = client.get(_schema_key(user_id, connection_id, fingerprint))
            if value and len(value) <= 512_000:
                return json.loads(value)
        except Exception:
            pass
    elif not settings.REDIS_REQUIRED:
        with _schema_lock:
            value = _local_schema.get(_schema_key(user_id, connection_id, fingerprint))
        return json.loads(value) if value else None
    return None


def save_schema(user_id, connection_id, fingerprint, schema):
    client = redis_client()
    if client:
        try:
            value = json.dumps(schema, ensure_ascii=False)
            if len(value.encode()) <= 512_000:
                client.setex(_schema_key(user_id, connection_id, fingerprint), 30, value)
        except Exception:
            pass


    elif not settings.REDIS_REQUIRED:
        value = json.dumps(schema, ensure_ascii=False)
        if len(value.encode()) <= 512_000:
            with _schema_lock:
                _local_schema[_schema_key(user_id, connection_id, fingerprint)] = value


def invalidate_schema(user_id, connection_id, fingerprint):
    with _schema_lock:
        _local_schema.pop(_schema_key(user_id, connection_id, fingerprint), None)
    client = redis_client()
    if client:
        try:
            client.delete(_schema_key(user_id, connection_id, fingerprint))
        except Exception:
            pass


def check_redis():
    if settings.REDIS_REQUIRED:
        client = redis_client()
        if client is None or not client.ping():
            raise RuntimeError("Required coordination service is unavailable")
