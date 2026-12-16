import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.db import get_db
from kruggar.models import Session, User
from kruggar.security.tokens import TokenError, decode_token

_bearer = HTTPBearer(auto_error=False)


async def current_auth(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> tuple[User, Session]:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        claims = decode_token(request.app.state.settings.jwt_secret, creds.credentials, "access")
        user_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (TokenError, KeyError, ValueError):
        raise unauthorized
    user, sess = await live_session(db, user_id, session_id)
    if user is None:
        raise unauthorized
    return user, sess


async def current_user(auth: tuple[User, Session] = Depends(current_auth)) -> User:
    return auth[0]


async def live_session(db: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID) -> tuple[User | None, Session | None]:
    """The user and session, or (None, None) if the session is revoked or the user disabled."""
    sess = await db.get(Session, session_id)
    if sess is None or sess.revoked_at is not None or sess.user_id != user_id:
        return None, None
    user = await db.get(User, user_id)
    if user is None or user.disabled_at is not None:
        return None, None
    return user, sess


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
