"""Personal account preferences and curated integration discovery."""
import re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.database import get_db
from app.models.user import User
from app.models.preferences import AccountPreferences
from app.models.auth_session import OAuthIdentity, ServiceAPIKey
from app.core.sessions import utc_now

router = APIRouter(prefix="/settings", tags=["Settings"])


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(max_length=80)
    theme: Literal["light", "dark"] = "light"
    provider_mode: Literal["server", "personal", "local"] = "server"
    page_size: Literal[10, 25, 50, 100] = 25

    @field_validator("display_name")
    @classmethod
    def clean_name(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Display name cannot contain control characters")
        return value


def profile_payload(db, user):
    p = db.get(AccountPreferences, user.id)
    identities = db.query(OAuthIdentity.provider).filter_by(user_id=user.id).all()
    return {"id": user.id, "username": user.username, "email": user.email, "role": user.role,
            "display_name": p.display_name if p else "", "theme": p.theme if p else "light",
            "provider_mode": p.provider_mode if p else "server", "page_size": p.page_size if p else 25,
            "sign_in_methods": sorted({r[0] for r in identities}) or ["password"]}


@router.get("/profile")
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return profile_payload(db, user)


@router.put("/profile")
def update_profile(request: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # No client-supplied email, role, identity or account ID.
    conflicting = db.query(User.id).filter(func.lower(User.username) == request.username.lower(), User.id != user.id).first()
    if conflicting:
        raise HTTPException(409, "That username is already taken")
    user.username = request.username
    row = db.get(AccountPreferences, user.id)
    if row is None:
        row = AccountPreferences(user_id=user.id)
        db.add(row)
    for name in ("display_name", "theme", "provider_mode", "page_size"):
        setattr(row, name, getattr(request, name))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Profile conflict; reload and try again") from None
    return profile_payload(db, user)


@router.get("/integrations")
def integrations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.api.routes.providers import provider_status
    status = provider_status(user, db)
    active_keys = db.query(ServiceAPIKey.id).filter_by(user_id=user.id).filter(ServiceAPIKey.expires_at > utc_now()).count()
    return {"providers": status, "active_service_keys": active_keys,
            "catalog": [
                {"id": "groq", "name": "Groq", "type": "AI provider", "configured": status["personal"]["groq"]},
                {"id": "gemini", "name": "Google Gemini", "type": "AI provider", "configured": status["personal"]["gemini"]},
                {"id": "openai", "name": "OpenAI", "type": "AI provider", "configured": status["personal"]["openai"]},
                {"id": "local", "name": "Local model", "type": "AI provider", "configured": status["local"]},
                {"id": "rest", "name": "External applications / REST API", "type": "Read-only connector", "configured": active_keys > 0},
                {"id": "spreadsheet", "name": "Excel and Google Sheets", "type": "CSV / XLSX file export", "configured": True},
            ]}
