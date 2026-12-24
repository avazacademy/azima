"""Click (SHOP API) va Payme (Merchant API) serverlaridan keladigan so'rovlar. To'lovni faqat shular tasdiqlaydi."""
import base64, hashlib, hmac, time
from fastapi import APIRouter, Request, Depends, Form
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..db import get_db
from ..config import settings
from .. import models as m, payments as pay

router = APIRouter(prefix="/tolov")


# ---------------- Click ----------------
def _click(db: Session, action: str, trans: str, service: str, pid: str, prepare: str, amount: str, error: str,
           sign_time: str, sign: str) -> dict:
    out = {"click_trans_id": trans, "merchant_trans_id": pid}

    def fail(code, note):
        return {**out, "error": code, "error_note": note}
    if "click" not in pay.configured():
        return fail(-8, "Click is not configured")
    raw = trans + service + settings.CLICK_SECRET_KEY + pid + (prepare if action == "1" else "") + amount + action + sign_time
    if service != settings.CLICK_SERVICE_ID or not hmac.compare_digest(
            hashlib.md5(raw.encode()).hexdigest().encode(), sign.lower().encode()):
        return fail(-1, "SIGN CHECK FAILED")
    p = db.get(m.Payment, int(pid)) if pid.isdigit() else None
    if not p or p.provider != "click":
        return fail(-5, "Payment does not exist")
    try:
        if abs(float(amount) - p.amount) > 0.01:
            return fail(-2, "Incorrect amount")
    except ValueError:
        return fail(-2, "Incorrect amount")
    if p.status == "paid":
        return fail(-4, "Already paid")
    if not pay.payable(db, p):
        return fail(-9, "Transaction cancelled")
    tx = db.scalar(select(m.PaymentTx).where(m.PaymentTx.provider == "click", m.PaymentTx.tid == trans))
    if action == "0":
        if not tx:
            db.add(m.PaymentTx(payment_id=p.id, provider="click", tid=trans, amount=p.amount, state=1,
                               create_time=int(time.time() * 1000)))
        p.status = "processing"
        db.commit()
        return {**out, "merchant_prepare_id": p.id, "error": 0, "error_note": "Success"}
    if not tx or tx.payment_id != p.id or prepare != str(p.id):
        return fail(-6, "Transaction does not exist")
    if error.lstrip("-").isdigit() and int(error) < 0:
        tx.state, tx.cancel_time = -1, int(time.time() * 1000)
        pay.mark_failed(db, p, "Click: to'lov o'tmadi")
        return fail(-9, "Transaction cancelled")
    tx.state, tx.perform_time = 2, int(time.time() * 1000)
    pay.apply_paid(db, p)
    return {**out, "merchant_confirm_id": p.id, "error": 0, "error_note": "Success"}


@router.post("/click/prepare")
def click_prepare(click_trans_id: str = Form(""), service_id: str = Form(""), merchant_trans_id: str = Form(""),
                  amount: str = Form(""), action: str = Form(""), error: str = Form("0"), sign_time: str = Form(""),
                  sign_string: str = Form(""), db: Session = Depends(get_db)):
    if action != "0":
        return {"error": -3, "error_note": "Action not found"}
    return _click(db, "0", click_trans_id, service_id, merchant_trans_id, "", amount, error, sign_time, sign_string)


@router.post("/click/complete")
def click_complete(click_trans_id: str = Form(""), service_id: str = Form(""), merchant_trans_id: str = Form(""),
                   merchant_prepare_id: str = Form(""), amount: str = Form(""), action: str = Form(""),
                   error: str = Form("0"), sign_time: str = Form(""), sign_string: str = Form(""),
                   db: Session = Depends(get_db)):
    if action != "1":
        return {"error": -3, "error_note": "Action not found"}
    return _click(db, "1", click_trans_id, service_id, merchant_trans_id, merchant_prepare_id, amount, error, sign_time,
                  sign_string)


# ---------------- Payme ----------------
PAYME_TIMEOUT = 12 * 3600 * 1000


class PaymeError(Exception):
    def __init__(self, code: int, text: str, data: str | None = None):
        self.body = {"code": code, "message": {"uz": text, "ru": text, "en": text}, **({"data": data} if data else {})}


def _payme_auth(request: Request) -> bool:
    head = request.headers.get("authorization", "")
    if "payme" not in pay.configured() or not head.startswith("Basic "):
        return False
    try:
        got = base64.b64decode(head[6:])
    except ValueError:
        return False
    return hmac.compare_digest(got, f"Paycom:{settings.PAYME_KEY}".encode())


def _payment(db, params) -> m.Payment:
    pid = str((params.get("account") or {}).get("payment_id", ""))
    p = db.get(m.Payment, int(pid)) if pid.isdigit() else None
    if not p or p.provider != "payme":
        raise PaymeError(-31050, "To'lov topilmadi", "payment_id")
    if params.get("amount") != p.amount * 100:
        raise PaymeError(-31001, "Summa noto'g'ri")
    if p.status == "paid" or not pay.payable(db, p):
        raise PaymeError(-31051, "Bu to'lov yopilgan", "payment_id")
    return p


def _tx(db, params) -> m.PaymentTx:
    t = db.scalar(select(m.PaymentTx).where(m.PaymentTx.provider == "payme", m.PaymentTx.tid == str(params.get("id", ""))))
    if not t:
        raise PaymeError(-31003, "Tranzaksiya topilmadi")
    return t


def _view(t: m.PaymentTx) -> dict:
    return {"create_time": t.create_time, "perform_time": t.perform_time, "cancel_time": t.cancel_time,
            "transaction": str(t.id), "state": t.state, "reason": t.reason}


def _close(db, t: m.PaymentTx, reason):
    t.state, t.reason, t.cancel_time = -1, reason, int(time.time() * 1000)
    pay.mark_failed(db, db.get(m.Payment, t.payment_id), "Payme: to'lov bekor qilindi")


def _payme(db: Session, method: str, q: dict) -> dict:
    now = int(time.time() * 1000)
    if method == "CheckPerformTransaction":
        _payment(db, q)
        return {"allow": True}
    if method == "CreateTransaction":
        t = db.scalar(select(m.PaymentTx).where(m.PaymentTx.provider == "payme", m.PaymentTx.tid == str(q.get("id", ""))))
        if t:
            if t.state == 1 and now - t.create_time > PAYME_TIMEOUT:
                _close(db, t, 4)
            if t.state != 1:
                raise PaymeError(-31008, "Tranzaksiyani bajarib bo'lmaydi")
            return {"create_time": t.create_time, "transaction": str(t.id), "state": 1}
        p = _payment(db, q)
        busy = db.scalar(select(m.PaymentTx).where(m.PaymentTx.payment_id == p.id, m.PaymentTx.state == 1))
        if busy:
            if now - busy.create_time <= PAYME_TIMEOUT:
                raise PaymeError(-31052, "Bu to'lov uchun boshqa tranzaksiya ochiq", "payment_id")
            _close(db, busy, 4)
        t = m.PaymentTx(payment_id=p.id, provider="payme", tid=str(q["id"]), amount=p.amount, state=1, create_time=now,
                        provider_time=int(q.get("time") or now))
        db.add(t)
        p.status = "processing"
        db.commit()
        return {"create_time": t.create_time, "transaction": str(t.id), "state": 1}
    if method == "PerformTransaction":
        t = _tx(db, q)
        if t.state == 1:
            p = db.get(m.Payment, t.payment_id)
            if now - t.create_time > PAYME_TIMEOUT:
                _close(db, t, 4)
                raise PaymeError(-31008, "Tranzaksiya muddati o'tgan")
            if not pay.payable(db, p):
                raise PaymeError(-31008, "Buyurtma bekor qilingan")
            t.state, t.perform_time = 2, now
            pay.apply_paid(db, p)
        elif t.state != 2:
            raise PaymeError(-31008, "Tranzaksiya bekor qilingan")
        return {"transaction": str(t.id), "perform_time": t.perform_time, "state": 2}
    if method == "CancelTransaction":
        t = _tx(db, q)
        if t.state == 1:
            _close(db, t, q.get("reason"))
        elif t.state == 2:
            if not pay.refund(db, db.get(m.Payment, t.payment_id)):
                raise PaymeError(-31007, "Xizmat ko'rsatilgan, bekor qilib bo'lmaydi")
            t.state, t.reason, t.cancel_time = -2, q.get("reason"), now
            db.commit()
        return {"transaction": str(t.id), "cancel_time": t.cancel_time, "state": t.state}
    if method == "CheckTransaction":
        return _view(_tx(db, q))
    if method == "GetStatement":
        rows = db.scalars(select(m.PaymentTx).where(
            m.PaymentTx.provider == "payme", m.PaymentTx.provider_time >= int(q.get("from", 0)),
            m.PaymentTx.provider_time <= int(q.get("to", 0))).order_by(m.PaymentTx.provider_time)).all()
        return {"transactions": [{"id": t.tid, "time": t.provider_time, "amount": t.amount * 100,
                                  "account": {"payment_id": str(t.payment_id)}, **_view(t)} for t in rows]}
    raise PaymeError(-32601, "Metod topilmadi", method)


@router.post("/payme")
async def payme(request: Request, db: Session = Depends(get_db)):
    try:
        body = await request.json()
        rid, method, params = body.get("id"), str(body.get("method", "")), body.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError
    except (ValueError, AttributeError):
        return {"jsonrpc": "2.0", "id": None, "error": PaymeError(-32700, "JSON xato").body}
    if not _payme_auth(request):
        return {"jsonrpc": "2.0", "id": rid, "error": PaymeError(-32504, "Ruxsat yo'q").body}
    try:
        return {"jsonrpc": "2.0", "id": rid, "result": _payme(db, method, params)}
    except PaymeError as e:
        return {"jsonrpc": "2.0", "id": rid, "error": e.body}
    except (KeyError, TypeError, ValueError):
        return {"jsonrpc": "2.0", "id": rid, "error": PaymeError(-32600, "So'rov noto'g'ri").body}
