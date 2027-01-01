"""Per-account limits for expensive endpoints, shared via Redis when enabled."""
import re
import time
from threading import RLock
from cachetools import TTLCache
from fastapi import HTTPException
from app.core.distributed import rate_limit

_lock = RLock()
_local = TTLCache(maxsize=8192, ttl=60)


def enforce_budget(request, user):
    path = request.url.path
    if request.method == "GET" and path.startswith("/rooms"):
        group, maximum = "room-read", 120
    elif request.method == "GET" and re.fullmatch(r"/workspace/\d+/schema", path):
        group, maximum = "catalog", 60
    elif request.method not in {"POST", "PUT", "DELETE"}:
        return
    elif path == "/agent/query" or re.fullmatch(r"/analytics/\d+/report", path):
        group, maximum = "ai", 10
    elif (re.fullmatch(r"/workspace/\d+/(query|explain)", path)
          or re.fullmatch(r"/analytics/\d+/(profile|advisor|export-xlsx|import-draft|migration-draft|metrics/\d+/run|dashboards/\d+/run)", path)
          or path.startswith(("/files/analyze/", "/mutations/", "/jobs/", "/rooms", "/settings", "/providers/keys", "/api-keys"))):
        group, maximum = "database", 60
    else:
        return
    key = f"account:{user.id}:{group}"
    try:
        allowed = rate_limit(key, maximum, 60)
    except Exception:
        raise HTTPException(503, "Request coordination unavailable") from None
    if allowed is None:
        with _lock:
            window = int(time.monotonic()) // 60
            count, previous = _local.get(key, (0, window))
            if previous != window:
                count = 0
            count += 1
            _local[key] = (count, window)
            allowed = count <= maximum
    if not allowed:
        raise HTTPException(429, "Request budget exceeded", headers={"Retry-After": "60"})
