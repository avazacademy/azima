"""Jonli yangilanish: ochiq sahifaga "nimadir o'zgardi" deb turtki boradi, sahifa kerakli qismini o'zi qayta oladi (SSE).

Turtkilar shu jarayon xotirasida, shuning uchun uvicorn bitta worker bilan ishlashi kerak (hozir shunday).
"""
import asyncio, signal, threading
from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import event, func, select
from .db import SessionLocal

router = APIRouter()
PING, LIFE, PER_USER = 20, 600, 8
_subs: dict[int, list[asyncio.Event]] = {}
_loop: asyncio.AbstractEventLoop | None = None
_stop = False


def poke(db, *user_ids):
    """Tranzaksiya saqlangach shu odamlarning ochiq sahifalari yangilanadi."""
    db.info.setdefault("live", set()).update(i for i in user_ids if i)


def _wake(ids=None):
    for uid in list(_subs) if ids is None else ids:
        for ev in _subs.get(uid, ()):
            ev.set()


@event.listens_for(SessionLocal, "after_commit")
def _flush(session):
    ids = session.info.pop("live", None)
    if ids and _loop and not _loop.is_closed():
        _loop.call_soon_threadsafe(_wake, ids)


@event.listens_for(SessionLocal, "after_rollback")
def _drop(session):
    session.info.pop("live", None)


def start():
    """Server to'xtatilganda ochiq ulanishlar uni ushlab turmasin: signal kelishi bilan yopiladi."""
    global _loop, _stop
    _loop, _stop = asyncio.get_running_loop(), False
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in (signal.SIGTERM, signal.SIGINT):
        prev = signal.getsignal(sig)
        if callable(prev):
            signal.signal(sig, lambda s, f, prev=prev: (_close(), prev(s, f)))


def _close():
    global _stop
    _stop = True
    _loop.call_soon_threadsafe(_wake)


def _state(request: Request) -> tuple[int, int]:
    from . import models as m
    from .web import current_user
    with SessionLocal() as db:
        u = current_user(request, db)
        if not u:
            return 0, 0
        return u.id, db.scalar(select(func.count(m.Notification.id)).where(
            m.Notification.user_id == u.id, m.Notification.read == False)) or 0  # noqa: E712


async def stream(uid: int):
    ev, mine = asyncio.Event(), _subs.setdefault(uid, [])
    mine.append(ev)
    end = asyncio.get_running_loop().time() + LIFE
    try:
        yield "retry: 3000\n\n"
        while not _stop and ev in mine[-PER_USER:] and asyncio.get_running_loop().time() < end:
            try:
                await asyncio.wait_for(ev.wait(), PING)
                ev.clear()
                yield "data: 1\n\n"
            except asyncio.TimeoutError:
                yield ": \n\n"
    finally:
        mine.remove(ev)
        if not mine and _subs.get(uid) is mine:
            del _subs[uid]


@router.get("/jonli")
async def live(request: Request):
    uid, _ = await run_in_threadpool(_state, request)
    if not uid or _stop:
        return Response(status_code=204 if not uid else 503)  # 204: brauzer qayta ulanmaydi
    return StreamingResponse(stream(uid), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/jonli/soni")
def unread_count(request: Request):
    return {"n": _state(request)[1]}
