from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar import audit
from kruggar.db import get_db
from kruggar.deps import client_ip, current_user
from kruggar.models import Session, User, UserSettings, as_utc, utcnow
from kruggar.schemas import LoginIn, RefreshIn, RegisterIn, SettingsOut, SettingsPatch, StepUpIn, StepUpOut, TokenPair, UserOut
from kruggar.security.passwords import hash_password, verify_password
from kruggar.security.tokens import create_access_token, create_step_up_token, hash_refresh_token, new_refresh_token

router = APIRouter(prefix="/v1", tags=["auth"])
# Verified against when the email is unknown, so response time does not reveal which emails exist.
_DUMMY_HASH = hash_password("kruggar-timing-equaliser")


def _limit(request: Request, key: str) -> None:
    if not request.app.state.auth_limiter.allow(f"{client_ip(request)}:{key}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many attempts, try again shortly")


async def _issue(request: Request, db: AsyncSession, user: User) -> TokenPair:
    s = request.app.state.settings
    refresh = new_refresh_token()
    sess = Session(
        user_id=user.id,
        refresh_token_hash=hash_refresh_token(refresh),
        expires_at=utcnow() + timedelta(seconds=s.refresh_token_ttl_seconds),
        user_agent=(request.headers.get("user-agent") or "")[:400],
        ip=client_ip(request),
    )
    db.add(sess)
    await db.flush()
    access = create_access_token(s.jwt_secret, user.id, sess.id, s.access_token_ttl_seconds)
    return TokenPair(access_token=access, refresh_token=refresh, expires_in=s.access_token_ttl_seconds)


@router.post("/auth/register", response_model=TokenPair, status_code=201)
async def register(body: RegisterIn, request: Request, db: AsyncSession = Depends(get_db)):
    _limit(request, "register")
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "an account with this email already exists")
    user = User(email=email, password_hash=hash_password(body.password), display_name=body.display_name)
    db.add(user)
    await db.flush()
    db.add(UserSettings(user_id=user.id, timezone="UTC", auto_approved_tools=[], memory_enabled=True))
    tokens = await _issue(request, db, user)
    audit.record(db, user_id=user.id, actor="user", action="auth.registered", ip=client_ip(request))
    await db.commit()
    return tokens


@router.post("/auth/login", response_model=TokenPair)
async def login(body: LoginIn, request: Request, db: AsyncSession = Depends(get_db)):
    email = body.email.lower()
    _limit(request, f"login:{email}")
    user = await db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(user.password_hash if user else _DUMMY_HASH, body.password)
    if user is None or user.disabled_at is not None or not password_ok:
        audit.record(db, user_id=user.id if user else None, actor="user", action="auth.login_failed", ip=client_ip(request))
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    tokens = await _issue(request, db, user)
    audit.record(db, user_id=user.id, actor="user", action="auth.login", ip=client_ip(request))
    await db.commit()
    return tokens


@router.post("/auth/refresh", response_model=TokenPair)
async def refresh(body: RefreshIn, request: Request, db: AsyncSession = Depends(get_db)):
    _limit(request, "refresh")
    sess = await db.scalar(select(Session).where(Session.refresh_token_hash == hash_refresh_token(body.refresh_token)))
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token")
    if sess is None:
        raise invalid
    if sess.revoked_at is not None:
        # Reuse of a rotated token: assume theft, revoke every session for this user.
        await db.execute(update(Session).where(Session.user_id == sess.user_id, Session.revoked_at.is_(None)).values(revoked_at=utcnow()))
        audit.record(db, user_id=sess.user_id, actor="system", action="auth.refresh_reuse_detected", ip=client_ip(request))
        await db.commit()
        raise invalid
    if as_utc(sess.expires_at) < utcnow():
        raise invalid
    user = await db.get(User, sess.user_id)
    if user is None or user.disabled_at is not None:
        raise invalid
    sess.revoked_at = utcnow()
    tokens = await _issue(request, db, user)
    await db.commit()
    return tokens


@router.post("/auth/logout", status_code=204)
async def logout(body: RefreshIn, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    sess = await db.scalar(
        select(Session).where(Session.refresh_token_hash == hash_refresh_token(body.refresh_token), Session.user_id == user.id)
    )
    if sess and sess.revoked_at is None:
        sess.revoked_at = utcnow()
        audit.record(db, user_id=user.id, actor="user", action="auth.logout")
        await db.commit()


@router.post("/auth/step-up", response_model=StepUpOut)
async def step_up(body: StepUpIn, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    _limit(request, f"stepup:{user.id}")
    if not verify_password(user.password_hash, body.password):
        audit.record(db, user_id=user.id, actor="user", action="auth.step_up_failed", ip=client_ip(request))
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid password")
    s = request.app.state.settings
    audit.record(db, user_id=user.id, actor="user", action="auth.step_up", ip=client_ip(request))
    await db.commit()
    return StepUpOut(step_up_token=create_step_up_token(s.jwt_secret, user.id, s.step_up_ttl_seconds), expires_in=s.step_up_ttl_seconds)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.get("/me/settings", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    return await db.get(UserSettings, user.id)


@router.patch("/me/settings", response_model=SettingsOut)
async def patch_settings(body: SettingsPatch, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    s = await db.get(UserSettings, user.id)
    changes = body.model_dump(exclude_unset=True)
    if "timezone" in changes:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(changes["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, "unknown timezone")
    if "auto_approved_tools" in changes:
        registry = request.app.state.registry
        for name in changes["auto_approved_tools"]:
            tool = registry.get(name)
            if tool is None:
                raise HTTPException(422, f"unknown tool {name!r}")
            if int(tool.risk) != 2:
                raise HTTPException(422, f"only sensitive (category 2) tools can be auto-approved; {name!r} is category {int(tool.risk)}")
    for k, v in changes.items():
        setattr(s, k, v)
    s.updated_at = utcnow()
    audit.record(db, user_id=user.id, actor="user", action="settings.updated", detail={"fields": sorted(changes)})
    await db.commit()
    return s
