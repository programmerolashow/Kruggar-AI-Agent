"""Live task events over WebSocket.

1. POST /v1/ws-ticket (normal bearer auth) -> {"ticket", "expires_in"}: a 60-second credential.
2. Open  ws(s)://<core>/v1/ws?ticket=<ticket>. The server sends {"type": "hello"}, then every event
   for the user (see kruggar.events), and {"type": "ping"} every PING_S. Clients may send
   {"type": "ping"} and get {"type": "pong"}.
The session behind the ticket is rechecked every RECHECK_S; if it was revoked the socket closes
with code 4401. A browser Origin not in KRUGGAR_CORS_ORIGINS is refused (4403).
"""

import asyncio
import contextlib
import json
import uuid

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from kruggar.deps import current_auth, live_session
from kruggar.models import Session, User
from kruggar.security.tokens import TokenError, create_ws_ticket, decode_token

router = APIRouter(prefix="/v1", tags=["events"])

TICKET_TTL_S = 60
PING_S = 25
RECHECK_S = 60


class WsTicketOut(BaseModel):
    ticket: str
    expires_in: int


@router.post("/ws-ticket", response_model=WsTicketOut)
async def ws_ticket(request: Request, auth: tuple[User, Session] = Depends(current_auth)):
    user, sess = auth
    return WsTicketOut(ticket=create_ws_ticket(request.app.state.settings.jwt_secret, user.id, sess.id, TICKET_TTL_S),
                       expires_in=TICKET_TTL_S)


async def _session_ok(app, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
    async with app.state.sessionmaker() as db:
        user, _ = await live_session(db, user_id, session_id)
        return user is not None


@router.websocket("/ws")
async def events_ws(websocket: WebSocket, ticket: str = ""):
    app = websocket.app
    settings = app.state.settings
    origin = websocket.headers.get("origin")
    if origin and settings.cors_origins and origin not in settings.cors_origins:
        await websocket.close(code=4403)
        return
    try:
        claims = decode_token(settings.jwt_secret, ticket, "ws")
        user_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (TokenError, KeyError, ValueError):
        await websocket.close(code=4401)
        return
    if not await _session_ok(app, user_id, session_id):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    send_lock = asyncio.Lock()

    async def send(event: dict) -> None:
        async with send_lock:
            await websocket.send_text(json.dumps(event, default=str))

    async def forward() -> None:
        async for event in app.state.events.subscribe(user_id):
            await send(event)

    async def heartbeat() -> None:
        since_check = 0
        while True:
            await asyncio.sleep(PING_S)
            await send({"type": "ping"})
            since_check += PING_S
            if since_check >= RECHECK_S:
                since_check = 0
                if not await _session_ok(app, user_id, session_id):
                    await websocket.close(code=4401)
                    return

    async def receive() -> None:
        while True:
            msg = await websocket.receive_text()
            with contextlib.suppress(ValueError, AttributeError):
                if json.loads(msg).get("type") == "ping":
                    await send({"type": "pong"})

    await send({"type": "hello", "user_id": user_id})
    tasks = [asyncio.create_task(c()) for c in (forward, heartbeat, receive)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, Exception):
                await t
