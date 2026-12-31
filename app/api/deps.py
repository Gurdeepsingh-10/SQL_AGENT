"""Authentication and authorization dependencies."""
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.database import get_db
from app.core.security import decode_access_token
from app.core.sessions import authenticate_session
from app.models.user import User

security = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    # Explicit bearer credentials are retained for the CLI/legacy API.
    if credentials is not None:
        if credentials.credentials.startswith("sqla_"):
            from app.core.api_keys import authenticate_api_key
            user_id = authenticate_api_key(request, db, credentials.credentials)
            user = db.get(User, user_id) if user_id is not None else None
        else:
            email = decode_access_token(credentials.credentials)
            user = db.query(User).filter_by(email=email).first() if email else None
    else:
        user_id = authenticate_session(request, db)
        user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(401, "Invalid authentication credentials", headers={"WWW-Authenticate": "Bearer"})
    if not user.is_active:
        raise HTTPException(403, "Inactive user account")
    from app.core.request_budget import enforce_budget
    enforce_budget(request, user)
    return user


def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    return current_user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return current_user


def require_metrics_access(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(security),
                           db: Session = Depends(get_db)):
    import secrets
    from app.config import settings
    if (settings.METRICS_SCRAPE_TOKEN and credentials and len(credentials.credentials) <= 256
            and secrets.compare_digest(credentials.credentials, settings.METRICS_SCRAPE_TOKEN)):
        return
    require_admin(get_current_user(request, credentials, db))
