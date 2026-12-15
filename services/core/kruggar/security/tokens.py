import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt

ALGORITHM = "HS256"


class TokenError(Exception):
    pass


def _encode(secret: str, claims: dict, ttl: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {**claims, "iat": now, "exp": now + timedelta(seconds=ttl)}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def create_access_token(secret: str, user_id: uuid.UUID, session_id: uuid.UUID, ttl: int) -> str:
    return _encode(secret, {"sub": str(user_id), "sid": str(session_id), "typ": "access"}, ttl)


def create_step_up_token(secret: str, user_id: uuid.UUID, ttl: int) -> str:
    return _encode(secret, {"sub": str(user_id), "typ": "step_up", "jti": secrets.token_hex(8)}, ttl)


def create_ws_ticket(secret: str, user_id: uuid.UUID, session_id: uuid.UUID, ttl: int = 60) -> str:
    """Short-lived credential for opening the event WebSocket (browsers can't set headers on it)."""
    return _encode(secret, {"sub": str(user_id), "sid": str(session_id), "typ": "ws"}, ttl)


def decode_token(secret: str, token: str, expected_type: str) -> dict:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM], options={"require": ["exp", "sub", "typ"]})
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e
    if claims.get("typ") != expected_type:
        raise TokenError("wrong token type")
    return claims


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
