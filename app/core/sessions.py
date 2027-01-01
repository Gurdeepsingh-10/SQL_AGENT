"""Revocable, opaque browser sessions and session-bound CSRF tokens."""
from datetime import datetime, timezone, timedelta
import hashlib
import secrets
from fastapi import HTTPException, Request, Response
from app.config import settings
from app.models.auth_session import AuthSession

SESSION_COOKIE = "sql_agent_session"
CSRF_COOKIE = "sql_agent_csrf"


def utc_now():
    # Database stores UTC without timezone for portability with SQLite.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def require_same_origin(request: Request):
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-origin request rejected")
    if origin and origin.rstrip("/") not in {o.rstrip("/") for o in settings.ALLOWED_ORIGINS}:
        own_origin = f"{request.url.scheme}://{request.url.netloc}"
        if origin.rstrip("/") != own_origin:
            raise HTTPException(403, "Cross-origin request rejected")


def create_browser_session(db, user_id: int, request: Request, response: Response):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    # Rotate/revoke any existing browser session at authentication time.
    old = request.cookies.get(SESSION_COOKIE)
    if old:
        db.query(AuthSession).filter_by(token_hash=digest(old)).delete()
    db.query(AuthSession).filter(AuthSession.expires_at <= utc_now()).delete()
    lifetime = settings.SESSION_EXPIRE_MINUTES * 60
    db.add(AuthSession(token_hash=digest(token), csrf_hash=digest(csrf), user_id=user_id,
                       expires_at=utc_now() + timedelta(seconds=lifetime)))
    db.commit()
    cookie = dict(max_age=lifetime, secure=settings.AUTH_COOKIE_SECURE, samesite="lax", path="/")
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **cookie)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **cookie)


def authenticate_session(request: Request, db) -> int | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    session = db.query(AuthSession).filter_by(token_hash=digest(token)).first()
    if session is None or session.expires_at <= utc_now():
        return None
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        require_same_origin(request)
        csrf = request.headers.get("X-CSRF-Token", "")
        if not csrf or len(csrf) > 128 or not secrets.compare_digest(session.csrf_hash, digest(csrf)):
            raise HTTPException(403, "Missing or invalid CSRF token")
    return session.user_id


def revoke_session(db, request, response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.query(AuthSession).filter_by(token_hash=digest(token)).delete()
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/", secure=settings.AUTH_COOKIE_SECURE, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.AUTH_COOKIE_SECURE, samesite="lax")
