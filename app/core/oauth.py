"""OAuth 2.0 authorization code + PKCE, Google OIDC and GitHub identities."""
import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
import jwt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from pydantic import TypeAdapter, EmailStr

from app.config import settings
from app.core.sessions import create_browser_session, digest, utc_now
from app.core.security import get_password_hash
from app.models.auth_session import OAuthAttempt, OAuthIdentity
from app.models.user import User

STATE_COOKIE = "sql_agent_oauth_state"
PROVIDERS = {
    "google": ("https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token", "openid email profile"),
    "github": ("https://github.com/login/oauth/authorize", "https://github.com/login/oauth/access_token", "read:user user:email"),
}


def provider_config(provider):
    if provider not in PROVIDERS:
        raise HTTPException(404, "OAuth provider not found")
    client_id = getattr(settings, provider.upper() + "_CLIENT_ID")
    client_secret = getattr(settings, provider.upper() + "_CLIENT_SECRET")
    redirect = getattr(settings, provider.upper() + "_REDIRECT_URI")
    parsed = urlsplit(redirect)
    if not client_id or not client_secret:
        raise HTTPException(503, "OAuth provider is not configured")
    if parsed.scheme != "https" and not (
        not settings.AUTH_COOKIE_SECURE and parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
    ):
        raise HTTPException(503, "OAuth callback must use HTTPS")
    if parsed.path != f"/auth/{provider}/callback" or parsed.query or parsed.fragment:
        raise HTTPException(503, "OAuth callback configuration is invalid")
    return client_id, client_secret, redirect


def start_oauth(provider, request: Request, db):
    client_id, _, redirect = provider_config(provider)
    state, verifier, nonce = (secrets.token_urlsafe(32) for _ in range(3))
    old = request.cookies.get(STATE_COOKIE)
    if old:
        db.query(OAuthAttempt).filter_by(state_hash=digest(old)).delete()
    db.query(OAuthAttempt).filter(OAuthAttempt.expires_at <= utc_now()).delete()
    db.add(OAuthAttempt(state_hash=digest(state), provider=provider, verifier=verifier,
                        nonce=nonce, expires_at=utc_now() + timedelta(minutes=10)))
    db.commit()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    url, _, scope = PROVIDERS[provider]
    params = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
              "scope": scope, "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    if provider == "google":
        params["nonce"] = nonce
    response = RedirectResponse(url + "?" + urlencode(params), status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=600, secure=settings.AUTH_COOKIE_SECURE,
                        httponly=True, samesite="lax", path="/auth")
    response.headers["Cache-Control"] = "no-store"
    return response


def consume_attempt(db, provider, state, state_cookie):
    if not state or not state_cookie or not secrets.compare_digest(state, state_cookie):
        raise HTTPException(400, "Invalid OAuth state")
    key = digest(state)
    attempt = db.query(OAuthAttempt).filter_by(state_hash=key, provider=provider).first()
    if attempt is None or attempt.expires_at <= utc_now():
        raise HTTPException(400, "OAuth attempt expired or already used")
    verifier, nonce = attempt.verifier, attempt.nonce
    count = db.query(OAuthAttempt).filter_by(state_hash=key, provider=provider).delete(synchronize_session=False)
    if count != 1:
        db.rollback()
        raise HTTPException(400, "OAuth attempt already used")
    db.commit()
    return verifier, nonce


def verify_google_id_token(id_token, jwks, client_id, nonce):
    header = jwt.get_unverified_header(id_token)
    if header.get("alg") != "RS256":
        raise ValueError("Unexpected token signing algorithm")
    key = next((k for k in jwks["keys"] if k.get("kid") == header.get("kid") and k.get("kty") == "RSA"), None)
    if key is None:
        raise ValueError("Unknown signing key")
    claims = jwt.decode(id_token, jwt.PyJWK.from_dict(key).key, algorithms=["RS256"], audience=client_id,
                        issuer=["https://accounts.google.com", "accounts.google.com"],
                        options={"require": ["exp", "iat", "aud", "iss", "sub"]})
    if claims.get("nonce") != nonce or claims.get("email_verified") is not True:
        raise ValueError("Unverified identity")
    if claims.get("azp", client_id) != client_id:
        raise ValueError("Invalid authorized presenter")
    return str(claims["sub"]), claims["email"], claims.get("name", "")


async def exchange_identity(provider, code, verifier, nonce):
    client_id, secret, redirect = provider_config(provider)
    _, endpoint, _ = PROVIDERS[provider]
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        token = await client.post(endpoint, data={"client_id": client_id, "client_secret": secret,
            "redirect_uri": redirect, "code": code, "grant_type": "authorization_code",
            "code_verifier": verifier}, headers={"Accept": "application/json"})
        token.raise_for_status()
        data = token.json()
        if provider == "google":
            keys = await client.get("https://www.googleapis.com/oauth2/v3/certs")
            keys.raise_for_status()
            return verify_google_id_token(data["id_token"], keys.json(), client_id, nonce)
        headers = {"Authorization": "Bearer " + data["access_token"], "Accept": "application/vnd.github+json"}
        profile = await client.get("https://api.github.com/user", headers=headers)
        emails = await client.get("https://api.github.com/user/emails", headers=headers)
        profile.raise_for_status()
        emails.raise_for_status()
        info = profile.json()
        address = next((e["email"] for e in emails.json() if e.get("primary") is True and e.get("verified") is True), None)
        if not address:
            raise ValueError("Verified primary email required")
        return str(info["id"]), address, info.get("login", "")


def resolve_oauth_user(db, provider, subject, email, display_name):
    email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    if not subject or len(subject) > 255:
        raise ValueError("Invalid provider subject")
    identity = db.query(OAuthIdentity).filter_by(provider=provider, subject=subject).first()
    if identity:
        user = db.get(User, identity.user_id)
        if user is None or not user.is_active:
            raise HTTPException(403, "Inactive account")
        return user
    # Verified email alone does not authorize linking to a pre-existing account.
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(409, "An account already exists for this email. Sign in with its existing method.")
    # Prefer the verified provider's name/login, then a short email handle.
    # Never use the email domain or private provider subject as a username.
    import re
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(display_name or email.split("@")[0])).strip("_.-")[:40]
    if len(stem) < 3:
        stem = "member"
    username = stem
    for _ in range(4):
        if not db.query(User.id).filter(func.lower(User.username) == username.lower()).first():
            break
        username = f"{stem}_{secrets.token_hex(3)}"
    else:
        username = f"member_{secrets.token_hex(8)}"
    user = User(email=email, username=username, hashed_password=get_password_hash(secrets.token_urlsafe(48)), is_active=True)
    db.add(user)
    try:
        db.flush()
        db.add(OAuthIdentity(user_id=user.id, provider=provider, subject=subject))
        from app.models.preferences import AccountPreferences
        name = "".join(c for c in str(display_name or "") if ord(c) >= 32 and ord(c) != 127)[:80]
        db.add(AccountPreferences(user_id=user.id, display_name=name))
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Account sign-in conflict; please try again") from None
    return user


async def finish_oauth(provider, code, state, request, db):
    provider_config(provider)
    verifier, nonce = consume_attempt(db, provider, state, request.cookies.get(STATE_COOKIE))
    if not code:
        raise HTTPException(400, "OAuth authorization was cancelled")
    try:
        subject, email, display_name = await exchange_identity(provider, code, verifier, nonce)
        user = resolve_oauth_user(db, provider, subject, email, display_name)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(401, "Provider identity verification failed") from None
    response = RedirectResponse("/", status_code=303)
    create_browser_session(db, user.id, request, response)
    response.delete_cookie(STATE_COOKIE, path="/auth", secure=settings.AUTH_COOKIE_SECURE, httponly=True, samesite="lax")
    return response
