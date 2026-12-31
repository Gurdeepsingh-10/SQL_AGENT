"""User-scoped encrypted keys, with an explicit provider mode and no URL input."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.config import settings
from app.core.connection_manager import connection_manager
from app.core.llm_gateway import Provider
from app.database import get_db
from app.models.user import User
from app.models.workspace import PersonalLLMKey
from app.models.preferences import ProviderPreference

router = APIRouter(prefix="/providers", tags=["AI providers"])
ProviderMode = Literal["server", "personal", "local"]


def choose_providers(db, user, mode):
    if mode == "server":
        return None
    if mode == "local":
        if not settings.LOCAL_LLM_URL or not settings.LOCAL_LLM_MODEL:
            raise HTTPException(409, "Local LLM is not configured")
        return [Provider("local", settings.LOCAL_LLM_URL, settings.LOCAL_LLM_API_KEY,
                         settings.LOCAL_LLM_MODEL, settings.LOCAL_LLM_MODEL)]
    providers = []
    rows = {r.provider: r for r in db.query(PersonalLLMKey).filter_by(user_id=user.id)}
    overrides = {r.provider: r.model for r in db.query(ProviderPreference).filter_by(user_id=user.id)}
    for name, endpoint, model, fast in [
        ("groq", "https://api.groq.com/openai/v1/chat/completions", settings.GROQ_MODEL, settings.GROQ_FAST_MODEL),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", settings.GEMINI_MODEL, settings.GEMINI_FAST_MODEL),
        ("openai", "https://api.openai.com/v1/chat/completions", settings.OPENAI_MODEL, settings.OPENAI_FAST_MODEL),
    ]:
        if name in overrides:
            model, fast = overrides[name], overrides[name]
        if name in rows and model:
            try:
                key = connection_manager.decrypt_connection_url(rows[name].encrypted_key)
            except Exception:
                raise HTTPException(503, "Stored AI credential could not be decrypted") from None
            providers.append(Provider(name, endpoint, key, model, fast))
    if not providers:
        raise HTTPException(409, "No personal provider key with a configured model is available")
    return providers


class KeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=8, max_length=2048)
    model: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_./:-]+$")


@router.get("/status")
def provider_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = {r.provider for r in db.query(PersonalLLMKey).filter_by(user_id=user.id)}
    models = {"groq": settings.GROQ_MODEL, "gemini": settings.GEMINI_MODEL, "openai": settings.OPENAI_MODEL}
    models.update({r.provider:r.model for r in db.query(ProviderPreference).filter_by(user_id=user.id)})
    return {"personal": {name: name in rows for name in ("groq", "gemini", "openai")},
            "server": bool(settings.GROQ_API_KEY and settings.GROQ_MODEL or settings.GEMINI_API_KEY and settings.GEMINI_MODEL or settings.OPENAI_API_KEY and settings.OPENAI_MODEL),
            "local": bool(settings.LOCAL_LLM_URL and settings.LOCAL_LLM_MODEL),
            "models": {**models, "local": settings.LOCAL_LLM_MODEL}}


@router.put("/keys/{provider}")
def save_key(provider: Literal["groq", "gemini", "openai"], request: KeyRequest, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    row = db.query(PersonalLLMKey).filter_by(user_id=user.id, provider=provider).first()
    encrypted = connection_manager.encrypt_connection_url(request.api_key)
    if row:
        row.encrypted_key = encrypted
    else:
        db.add(PersonalLLMKey(user_id=user.id, provider=provider, encrypted_key=encrypted))
    if request.model:
        preference = db.get(ProviderPreference, (user.id, provider))
        if preference:
            preference.model = request.model
        else:
            db.add(ProviderPreference(user_id=user.id, provider=provider, model=request.model))
    db.commit()
    return {"provider": provider, "configured": True}


@router.delete("/keys/{provider}", status_code=204)
def delete_key(provider: Literal["groq", "gemini", "openai"], user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(PersonalLLMKey).filter_by(user_id=user.id, provider=provider).delete()
    db.query(ProviderPreference).filter_by(user_id=user.id, provider=provider).delete()
    db.commit()
