from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, parse_qs

import pytest
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization
from jwt.utils import base64url_encode

from app.config import settings
from app.core import oauth
from app.core.sessions import SESSION_COOKIE, CSRF_COOKIE


def create_user(client, email="session@example.com", username="sessionuser"):
    response = client.post("/auth/register", json={"email": email, "username": username,
                                                    "password": "test-password-123"})
    assert response.status_code == 201
    return response.json()


def test_session_csrf_logout_and_revocation(client):
    user = create_user(client)
    response = client.post("/auth/session/login", json={"email": user["email"], "password": "test-password-123"})
    assert response.status_code == 200 and "access_token" not in response.json()
    token = client.cookies.get(SESSION_COOKIE)
    csrf = client.cookies.get(CSRF_COOKIE)
    assert token and csrf
    assert "httponly" in response.headers.get_list("set-cookie")[0].lower()
    assert client.get("/auth/me").json()["role"] == "user"
    assert client.get("/agent/cache/stats").status_code == 403
    assert client.post("/auth/session/logout").status_code == 403
    assert client.post("/auth/session/logout", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert client.post("/auth/session/logout", headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/auth/session/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/auth/me").status_code == 401


def test_admin_granted_only_by_server(client):
    from app.main import app
    from app.database import get_db
    from app.models.auth_session import RoleAssignment
    user = create_user(client, "admin@example.com", "adminuser")
    result = client.post("/auth/session/login", json={"email": user["email"], "password":"test-password-123"})
    assert result.status_code == 200
    assert client.get("/agent/cache/stats").status_code == 403
    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    db.add(RoleAssignment(user_id=user["id"], role="admin"))
    db.commit()
    db_gen.close()
    assert client.get("/auth/me").json()["role"] == "admin"
    assert client.get("/agent/cache/stats").status_code == 200


def configure_provider(monkeypatch, provider):
    monkeypatch.setattr(settings, provider.upper() + "_CLIENT_ID", "test-client")
    monkeypatch.setattr(settings, provider.upper() + "_CLIENT_SECRET", "test-secret")


@pytest.mark.parametrize("provider", ["google", "github"])
def test_oauth_state_pkce_identity_and_replay(client, monkeypatch, provider):
    configure_provider(monkeypatch, provider)

    async def mocked_exchange(p, code, verifier, nonce):
        assert p == provider
        assert code == "test-code"
        assert len(verifier) >= 43 and len(nonce) >= 43
        return "provider-subject-1", "verified@example.com", "User"

    monkeypatch.setattr(oauth, "exchange_identity", mocked_exchange)
    started = client.get(f"/auth/{provider}/login", follow_redirects=False)
    assert started.status_code == 303
    params = parse_qs(urlsplit(started.headers["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    state = params["state"][0]
    assert client.get(f"/auth/{provider}/callback", params={"code":"test-code","state":"bad"}, follow_redirects=False).status_code == 400
    completed = client.get(f"/auth/{provider}/callback", params={"code":"test-code","state":state}, follow_redirects=False)
    assert completed.status_code == 303
    assert client.get("/auth/me").json()["email"] == "verified@example.com"
    client.cookies.set(oauth.STATE_COOKIE, state, path="/auth")
    assert client.get(f"/auth/{provider}/callback", params={"code":"test-code","state":state}, follow_redirects=False).status_code == 400


def test_oauth_never_links_email_without_proof_of_existing_account(client, monkeypatch):
    create_user(client, "existing@example.com", "existinguser")
    configure_provider(monkeypatch, "github")
    async def mocked_exchange(*args):
        return "different-provider-subject", "existing@example.com", "Other"
    monkeypatch.setattr(oauth, "exchange_identity", mocked_exchange)
    start = client.get("/auth/github/login", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    assert client.get("/auth/github/callback", params={"code":"test","state":state}, follow_redirects=False).status_code == 409
    assert client.get("/auth/me").status_code == 401


def test_google_oidc_signature_audience_nonce_and_verified_email():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    enc = lambda value: base64url_encode(value.to_bytes((value.bit_length()+7)//8, "big")).decode()
    jwks = {"keys":[{"kid":"test-kid","kty":"RSA","n":enc(numbers.n),"e":enc(numbers.e)}]}
    private = key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    now = datetime.now(timezone.utc)
    claims = {"iss":"https://accounts.google.com","aud":"test-client","sub":"subject","nonce":"nonce",
              "email":"verified@example.com","email_verified":True,"iat":int(now.timestamp()),
              "exp":int((now+timedelta(minutes=5)).timestamp())}
    token = jwt.encode(claims,private,algorithm="RS256",headers={"kid":"test-kid"})
    assert oauth.verify_google_id_token(token,jwks,"test-client","nonce")[0] == "subject"
    with pytest.raises(Exception):
        oauth.verify_google_id_token(token,jwks,"wrong-client","nonce")
    with pytest.raises(Exception):
        oauth.verify_google_id_token(token,jwks,"test-client","wrong-nonce")
    unverified = jwt.encode({**claims,"email_verified":False},private,algorithm="RS256",headers={"kid":"test-kid"})
    with pytest.raises(Exception):
        oauth.verify_google_id_token(unverified,jwks,"test-client","nonce")


def test_metrics_not_public(client):
    assert client.get("/metrics").status_code == 401
    user=create_user(client, "metrics@example.com", "metricsuser")
    login=client.post("/auth/session/login",json={"email":user["email"],"password":"test-password-123"})
    assert login.status_code == 200
    assert client.get("/metrics").status_code == 403
