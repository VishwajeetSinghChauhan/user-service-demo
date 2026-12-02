import hmac
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from app.config import settings

password_hash_engine = PasswordHash((Argon2Hasher(),))
# Precomputed dummy Argon2id hash used when username is unknown to reduce timing differences.
DUMMY_HASH = password_hash_engine.hash("timing_protection_dummy_password")


class SecurityConfigError(RuntimeError):
    """Raised when required authentication secrets are missing or placeholders."""


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash_engine.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return password_hash_engine.hash(password)


def _get_jwt_secret() -> str:
    secret = (settings.JWT_SECRET_KEY or "").strip()
    if not secret or "replace_with_" in secret:
        raise SecurityConfigError(
            "JWT_SECRET_KEY is not configured. Set a strong secret in the environment."
        )
    return secret


def create_access_token(
    user_id: int,
    username: str,
    expires_delta: Optional[timedelta] = None,
) -> str:
    secret = _get_jwt_secret()
    expire = datetime.now(timezone.utc) + (
        expires_delta if expires_delta else timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, secret, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    secret = _get_jwt_secret()
    return jwt.decode(token, secret, algorithms=[settings.JWT_ALGORITHM])


def is_valid_internal_service_token(provided_token: Optional[str]) -> bool:
    """Constant-time verification for sibling microservice authentication (e.g. product-service)."""
    configured = (settings.INTERNAL_SERVICE_TOKEN or "").strip()
    if not provided_token or not configured or "replace_with_" in configured:
        return False
    return hmac.compare_digest(provided_token.strip(), configured)
