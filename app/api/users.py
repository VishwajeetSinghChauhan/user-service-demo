from typing import Optional
import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Path, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.security import (
    SecurityConfigError,
    create_access_token,
    decode_access_token,
    is_valid_internal_service_token,
)
from app.database import get_db
from app.models.user import User
from app.schemas.user import (
    LoginRequest,
    PrivateUserProfile,
    PublicUserProfile,
    TokenResponse,
    UserCreateRequest,
)
from app.services.user_service import authenticate_user, get_user_by_id, register_user

router = APIRouter(prefix="/api/v1", tags=["Users"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def _resolve_authenticated_user(token: str, db: Session) -> User:
    try:
        claims = decode_access_token(token)
        sub = claims.get("sub")
        if sub is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_id = int(sub)
    except SecurityConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.post(
    "/users",
    response_model=PrivateUserProfile,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
def create_user(
    payload: UserCreateRequest,
    db: Session = Depends(get_db),
) -> User:
    return register_user(db, payload)


@router.post(
    "/auth/login",
    response_model=TokenResponse,
    summary="Authenticate user and issue JWT access token",
)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user = authenticate_user(db, payload.username, payload.password)
    try:
        token = create_access_token(user_id=user.id, username=user.username)
    except SecurityConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return TokenResponse(access_token=token, token_type="bearer", user=user)


@router.get(
    "/users/me",
    response_model=PrivateUserProfile,
    summary="Retrieve authenticated user's own private profile",
)
def get_my_profile(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _resolve_authenticated_user(token, db)


@router.get(
    "/users/{user_id}",
    response_model=PublicUserProfile | PrivateUserProfile,
    summary="Retrieve user profile (public non-PII, or full profile for owner / internal service)",
)
def get_user_profile(
    user_id: int = Path(..., ge=1),
    token: Optional[str] = Depends(oauth2_scheme),
    x_internal_service_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> PublicUserProfile | PrivateUserProfile:
    """Returns non-PII public profile publicly; returns full private profile (with email/full_name)
    only to the authenticated profile owner or an authorized sibling microservice.
    """
    if x_internal_service_token is not None:
        if not is_valid_internal_service_token(x_internal_service_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid internal service token.",
            )
        user = get_user_by_id(db, user_id)
        return PrivateUserProfile.model_validate(user)

    if token is not None:
        caller = _resolve_authenticated_user(token, db)
        target = get_user_by_id(db, user_id)
        if caller.id == target.id:
            return PrivateUserProfile.model_validate(target)
        return PublicUserProfile.model_validate(target)

    user = get_user_by_id(db, user_id)
    return PublicUserProfile.model_validate(user)
