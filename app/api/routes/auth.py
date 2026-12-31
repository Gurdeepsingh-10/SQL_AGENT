"""
Authentication routes for user registration and login.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from sqlalchemy.orm import Session
from datetime import timedelta
from app.database import get_db
from app.schemas.auth import UserCreate, UserLogin, Token, UserResponse
from app.models.user import User
from app.core.security import get_password_hash, verify_password, create_access_token, pwd_context
from app.config import settings
from app.utils.logger import get_logger
from app.api.deps import get_current_user
from app.core.sessions import create_browser_session, revoke_session, require_same_origin
from app.core.oauth import start_oauth, finish_oauth

logger = get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_data: UserCreate, request: Request, db: Session = Depends(get_db)):
    """
    Register a new user account.
    
    Args:
        user_data: User registration data (email, username, password)
        db: Database session
        
    Returns:
        Created user information
        
    Raises:
        HTTPException: If email or username already exists
    """
    require_same_origin(request)
    email = str(user_data.email).lower()
    # Check if email already exists
    existing_user = db.query(User).filter(func.lower(User.email) == email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # Check if username already exists
    existing_username = db.query(User).filter(User.username == user_data.username).first()
    if existing_username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already taken"
        )
    
    # Create new user
    hashed_password = get_password_hash(user_data.password)
    
    new_user = User(
        email=email,
        username=user_data.username,
        hashed_password=hashed_password,
        is_active=True
    )
    
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Account already exists") from None
    db.refresh(new_user)
    
    logger.info("New user registered: user_id=%s", new_user.id)
    
    return new_user


@router.post("/login", response_model=Token)
def login(credentials: UserLogin, request: Request, db: Session = Depends(get_db)):
    """
    Login and receive JWT access token.
    
    Args:
        credentials: Login credentials (email, password)
        db: Database session
        
    Returns:
        JWT access token
        
    Raises:
        HTTPException: If credentials are invalid
    """
    require_same_origin(request)
    user = _authenticate_password(credentials, db)
    return {"access_token": create_access_token({"sub": user.email}), "token_type": "bearer"}


def _authenticate_password(credentials, db):
    user = db.query(User).filter(func.lower(User.email) == str(credentials.email).lower()).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # Verify password
    if not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # Check if user is active
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account"
        )
    
    if pwd_context.needs_update(user.hashed_password):
        user.hashed_password = get_password_hash(credentials.password)
        db.commit()
    return user


@router.post("/session/login", response_model=UserResponse)
def browser_login(credentials: UserLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    require_same_origin(request)
    user = _authenticate_password(credentials, db)
    create_browser_session(db, user.id, request, response)
    return user


@router.post("/session/logout", status_code=204)
def browser_logout(request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    revoke_session(db, request, response)


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: User = Depends(get_current_user)):
    """
    Get current authenticated user information.
    
    Args:
        current_user: Current authenticated user from JWT token
        
    Returns:
        User information
    """
    return current_user


@router.get("/providers")
def providers():
    return {"google": bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),
            "github": bool(settings.GITHUB_CLIENT_ID and settings.GITHUB_CLIENT_SECRET)}


@router.get("/github/login")
def github_login(request: Request, db: Session = Depends(get_db)):
    return start_oauth("github", request, db)


@router.get("/github/callback")
async def github_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)):
    return await finish_oauth("github", code, state, request, db)


@router.get("/google/login")
def google_login(request: Request, db: Session = Depends(get_db)):
    return start_oauth("google", request, db)


@router.get("/google/callback")
async def google_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)):
    return await finish_oauth("google", code, state, request, db)
