import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError

from . import db
from .rate_limit import enforce_auth_rate_limit

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

AUTH_COOKIE_NAME = "terravyn_session"
DEFAULT_TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return (
        f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$"
        f"{_b64url_encode(salt)}${_b64url_encode(derived)}"
    )


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        scheme, n_raw, r_raw, p_raw, salt_b64, digest_b64 = encoded_hash.split("$")
        if scheme != "scrypt":
            return False
        n = int(n_raw)
        r = int(r_raw)
        p = int(p_raw)
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
    except (ValueError, TypeError):
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


DUMMY_PASSWORD_HASH = hash_password("terravyn-timing-dummy-password")


_INSECURE_PLACEHOLDER_SECRETS = {
    "change-me-to-a-long-random-secret",
    "change-this-in-production",
}


@lru_cache(maxsize=1)
def _get_fallback_secret() -> str:
    logger.warning(
        "AUTH_SECRET is not set; using an ephemeral per-process signing key."
    )
    return secrets.token_urlsafe(32)


def _get_configured_auth_secret() -> str | None:
    secret = os.getenv("AUTH_SECRET") or os.getenv("JWT_SECRET")
    if secret and secret.strip():
        return secret.strip()
    return None


def validate_auth_configuration() -> None:
    """Ensure production deployments configure a non-placeholder signing secret."""
    env_name = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if env_name not in {"prod", "production"}:
        return
    secret = _get_configured_auth_secret()
    if not secret or secret in _INSECURE_PLACEHOLDER_SECRETS:
        raise RuntimeError(
            "AUTH_SECRET must be set to a strong, unique secret when APP_ENV=production."
        )


def _get_auth_secret() -> bytes:
    secret = _get_configured_auth_secret()
    if not secret:
        secret = _get_fallback_secret()
    return secret.encode("utf-8")


def _get_token_ttl_seconds() -> int:
    raw = os.getenv("AUTH_TOKEN_TTL_SECONDS")
    if raw is None or not raw.strip():
        return DEFAULT_TOKEN_TTL_SECONDS
    try:
        ttl = int(raw)
    except ValueError:
        return DEFAULT_TOKEN_TTL_SECONDS
    return max(60, ttl)


def create_access_token(
    user_id: UUID,
    email: str,
    *,
    ttl_seconds: int | None = None,
) -> str:
    now = int(time.time())
    lifetime = ttl_seconds if ttl_seconds is not None else _get_token_ttl_seconds()
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "email": email,
        "iat": now,
        "exp": now + lifetime,
    }
    encoded_header = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    encoded_payload = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(_get_auth_secret(), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid token format")
    encoded_header, encoded_payload, encoded_signature = parts
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_signature = hmac.new(
        _get_auth_secret(),
        signing_input,
        hashlib.sha256,
    ).digest()

    try:
        provided_signature = _b64url_decode(encoded_signature)
        header = json.loads(_b64url_decode(encoded_header))
        payload = json.loads(_b64url_decode(encoded_payload))
    except (ValueError, json.JSONDecodeError) as error:
        raise ValueError("Malformed token") from error

    if not hmac.compare_digest(provided_signature, expected_signature):
        raise ValueError("Invalid token signature")
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise ValueError("Unsupported token algorithm")
    if not isinstance(payload, dict):
        raise ValueError("Invalid token payload")

    exp = payload.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= int(time.time()):
        raise ValueError("Token has expired")

    sub = payload.get("sub")
    if not isinstance(sub, str):
        raise ValueError("Missing token subject")
    UUID(sub)
    return payload


def _normalize_email(value: str) -> str:
    normalized = value.strip().lower()
    if not EMAIL_PATTERN.match(normalized):
        raise ValueError("Enter a valid email address")
    return normalized


class RegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class UserPublic(BaseModel):
    id: UUID
    name: str
    email: str
    created_at: datetime


class AuthResponse(BaseModel):
    user: UserPublic
    access_token: str
    token_type: str = "bearer"


def get_users_collection() -> Collection[dict[str, Any]]:
    return db.get_db()["users"]


UsersCollection = Annotated[
    Collection[dict[str, Any]],
    Depends(get_users_collection),
]


def _user_from_document(document: dict[str, Any]) -> UserPublic:
    return UserPublic(
        id=UUID(str(document["id"])),
        name=str(document["name"]),
        email=str(document["email"]),
        created_at=document["created_at"],
    )


def _get_cookie_settings() -> tuple[bool, Literal["lax", "strict", "none"]]:
    secure_cookie = os.getenv("AUTH_COOKIE_SECURE", "").strip().lower() == "true"
    samesite_raw = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
    samesite: Literal["lax", "strict", "none"] = (
        samesite_raw if samesite_raw in {"lax", "strict", "none"} else "lax"  # type: ignore[assignment]
    )
    if samesite == "none":
        secure_cookie = True
    return secure_cookie, samesite


def _set_auth_cookie(response: Response, token: str) -> None:
    secure_cookie, samesite = _get_cookie_settings()
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=_get_token_ttl_seconds(),
        httponly=True,
        samesite=samesite,
        secure=secure_cookie,
        path="/",
    )


async def get_current_user(
    request: Request,
    users_collection: UsersCollection,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> UserPublic:
    token: str | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(AUTH_COOKIE_NAME)

    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise unauthorized

    try:
        payload = decode_access_token(token)
        user_id = str(UUID(str(payload["sub"])))
    except ValueError as error:
        raise unauthorized from error

    document = await asyncio.to_thread(users_collection.find_one, {"_id": user_id})
    if document is None:
        raise unauthorized

    return _user_from_document(document)


CurrentUser = Annotated[UserPublic, Depends(get_current_user)]


@auth_router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
async def register(
    request: RegisterRequest,
    response: Response,
    users_collection: UsersCollection,
) -> AuthResponse:
    existing = await asyncio.to_thread(
        users_collection.find_one,
        {"email": request.email},
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user_id = uuid4()
    created_at = datetime.now(timezone.utc)
    user = UserPublic(
        id=user_id,
        name=request.name,
        email=request.email,
        created_at=created_at,
    )
    password_hash = await asyncio.to_thread(hash_password, request.password)
    document = {
        "_id": str(user_id),
        "id": str(user_id),
        "name": user.name,
        "email": user.email,
        "password_hash": password_hash,
        "created_at": created_at.isoformat(),
    }
    try:
        await asyncio.to_thread(users_collection.insert_one, document)
    except DuplicateKeyError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from error
    token = create_access_token(user_id, user.email)
    _set_auth_cookie(response, token)
    return AuthResponse(user=user, access_token=token)


@auth_router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
async def login(
    request: LoginRequest,
    response: Response,
    users_collection: UsersCollection,
) -> AuthResponse:
    document = await asyncio.to_thread(
        users_collection.find_one,
        {"email": request.email},
    )
    if document is None:
        await asyncio.to_thread(verify_password, request.password, DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    is_valid = await asyncio.to_thread(
        verify_password,
        request.password,
        str(document.get("password_hash", "")),
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    user = _user_from_document(document)
    token = create_access_token(user.id, user.email)
    _set_auth_cookie(response, token)
    return AuthResponse(user=user, access_token=token)


@auth_router.post("/logout")
async def logout(response: Response) -> dict[str, str]:
    secure_cookie, samesite = _get_cookie_settings()
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite=samesite,
        secure=secure_cookie,
    )
    return {"status": "ok"}


@auth_router.get("/me", response_model=UserPublic)
async def get_me(current_user: CurrentUser) -> UserPublic:
    return current_user
