"""Issue revocable read-only API tokens; the plaintext is returned once."""
import secrets
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.core.sessions import digest, utc_now
from app.database import get_db
from app.models.auth_session import ServiceAPIKey
from app.models.user import User

router = APIRouter(prefix="/api-keys", tags=["API keys"])


class KeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=120)
    expires_days: int = Field(default=30, ge=1, le=90)


@router.get("")
def list_keys(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(ServiceAPIKey).filter_by(user_id=user.id).order_by(ServiceAPIKey.id.desc()).limit(50)
    return [{"id": r.id, "label": r.label, "expires_at": r.expires_at, "created_at": r.created_at,
             "active": r.expires_at > utc_now(), "scope": "read-only workspace"} for r in rows]


@router.post("", status_code=201)
def create_key(request: KeyRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(ServiceAPIKey).filter_by(user_id=user.id).filter(ServiceAPIKey.expires_at <= utc_now()).delete()
    if db.query(ServiceAPIKey).filter_by(user_id=user.id).count() >= 10:
        raise HTTPException(409, "API key limit reached")
    token = "sqla_" + secrets.token_urlsafe(32)
    expires = utc_now() + timedelta(days=request.expires_days)
    row = ServiceAPIKey(user_id=user.id, token_hash=digest(token), label=request.label,
                        created_at=utc_now(), expires_at=expires)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "token": token, "expires_at": expires, "scope": "read-only workspace"}


@router.delete("/{key_id}", status_code=204)
def revoke_key(key_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.query(ServiceAPIKey).filter_by(user_id=user.id, id=key_id).delete() != 1:
        raise HTTPException(404, "API key not found")
    db.commit()
