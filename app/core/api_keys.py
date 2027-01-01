"""Service keys authorize only explicit read-only endpoints."""
import re
from app.core.sessions import digest, utc_now
from app.models.auth_session import ServiceAPIKey

# Never authorize auth/credentials, writes, AI, uploads, teams or saved-object
# changes via a service key. Connection ownership is still checked downstream.
_ALLOWED = {
    "GET": [r"/connections/list", r"/workspace/\d+/schema", r"/workspace/\d+/history",
            r"/workspace/\d+/saved", r"/analytics/\d+/health", r"/analytics/\d+/metrics",
            r"/analytics/\d+/dashboards"],
    "POST": [r"/workspace/\d+/query", r"/workspace/\d+/explain", r"/analytics/convert",
             r"/analytics/\d+/profile", r"/analytics/\d+/advisor",
             r"/analytics/\d+/metrics/\d+/run", r"/analytics/\d+/dashboards/\d+/run"],
}


def authenticate_api_key(request, db, token):
    if not 30 <= len(token) <= 128:
        return None
    if not any(re.fullmatch(pattern, request.url.path) for pattern in _ALLOWED.get(request.method, [])):
        return None
    key = db.query(ServiceAPIKey).filter_by(token_hash=digest(token)).filter(ServiceAPIKey.expires_at > utc_now()).first()
    return key.user_id if key else None
