import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.db import get_db
from kruggar.models import Session, User
from kruggar.security.tokens import TokenError, decode_token

_bearer = HTTPBearer(auto_error=False)


async def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        claims = decode_token(request.app.state.settings.jwt_secret, creds.credentials, "access")
        user_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (TokenError, KeyError, ValueError):
        raise unauthorized
    sess = await db.get(Session, session_id)
    if sess is None or sess.revoked_at is not None or sess.user_id != user_id:
        raise unauthorized
    user = await db.get(User, user_id)
    if user is None or user.disabled_at is not None:
        raise unauthorized
    return user


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
