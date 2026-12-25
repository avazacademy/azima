"""Card Pay (cardpay.cyberrs.uz): mijoz pulni kartaga o'tkazadi, to'lov aynan summasidan taniladi.

Faqat CARDPAY_API_KEY kerak. Pul tushganini fon oqimi API'dan so'rab turadi, tashqaridan hech kim "to'landi" deya olmaydi.
PaymentTx: tid — Card Pay to'lovi, amount — mijoz o'tkazadigan summa, provider_time — muddati (ms), state 1 — hali kuzatilmoqda.
"""
import logging, threading, time
from datetime import datetime
import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from . import models as m, payments as pay, services as sv
from .config import settings
from .db import SessionLocal

log = logging.getLogger("azima")
LATE = 25 * 3600 * 1000  # muddati o'tgan to'lovga pul 24 soatgacha kechikib tushishi mumkin
DOWN = "Karta orqali to'lov hozir ishlamayapti. Birozdan keyin urinib ko'ring yoki boshqa usulni tanlang."
_lock, _stop = threading.Lock(), threading.Event()
_next: dict[int, float] = {}  # tx.id -> keyingi tekshiruv


class CardPayError(Exception):
    def __init__(self, text: str, code: str = ""):
        super().__init__(text)
        self.code = code


def _call(method: str, path: str, body: dict | None = None) -> dict:
    try:
        r = httpx.request(method, f"{settings.CARDPAY_URL.rstrip('/')}/api/v1/{path}", json=body, timeout=8,
                          headers={"Authorization": f"Bearer {settings.CARDPAY_API_KEY}"})
        data = r.json()
        if not isinstance(data, dict):
            raise ValueError
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Card Pay: %s", type(e).__name__)
        raise CardPayError(DOWN, "aloqa")
    if r.status_code >= 400:
        code = str(data.get("xato", ""))
        log.warning("Card Pay: %s %s", r.status_code, code)
        raise CardPayError(str(data.get("matn", "")) if code == "summa" else DOWN, code)
    return data


def check() -> str:
    """Admin tugmasi: kalit va aloqa joyidami. Bo'sh qaytsa — joyida."""
    try:
        _call("GET", "tolovlar")
        return ""
    except CardPayError as e:
        return {"kalit": "API kalit noto'g'ri", "bloklangan": "Card Pay hisobi bloklangan", "aloqa": "Card Pay saytiga ulanib bo'lmadi"}.get(e.code, str(e))


def _ms(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def last_tx(db: Session, p: m.Payment) -> m.PaymentTx | None:
    return db.scalar(select(m.PaymentTx).where(m.PaymentTx.payment_id == p.id, m.PaymentTx.provider == "karta").order_by(m.PaymentTx.id.desc()))


def invoice(db: Session, p: m.Payment, renew: bool = False) -> dict:
    """Mijozga ko'rsatiladigan to'lov. Birinchi marta yoki muddati o'tgach (renew) yangi summa olinadi."""
    tx = last_tx(db, p)
    if tx:
        data = _call("GET", f"tolovlar/{tx.tid}")
        settle(db, tx, data)
        if not renew or data["holat"] in ("kutilmoqda", "tolandi"):
            return data
    # bir xil order_id: tugma ikki marta bosilsa ham Card Pay o'sha ochiq to'lovni qaytaradi
    data = _call("POST", "tolovlar", {"summa": p.amount, "order_id": f"azima-{p.id}", "izoh": p.description[:100]})
    if data.get("summa") != p.amount or not data.get("id"):
        raise CardPayError(DOWN, "javob")
    with _lock:
        tx = db.scalar(select(m.PaymentTx).where(m.PaymentTx.provider == "karta", m.PaymentTx.tid == str(data["id"])))
        if not tx:
            tx = m.PaymentTx(payment_id=p.id, provider="karta", tid=str(data["id"]), amount=int(data["tolash_kerak"]), state=1,
                             create_time=int(time.time() * 1000), provider_time=_ms(data["amal_qiladi"]))
            db.add(tx)
            db.commit()
    settle(db, tx, data)
    return data


def settle(db: Session, tx: m.PaymentTx, data: dict):
    with _lock:  # sahifa va fon oqimi bir vaqtda kelishi mumkin
        db.expire_all()
        _settle(db, tx, data)


def _settle(db: Session, tx: m.PaymentTx, data: dict):
    """Card Pay javobini qo'llaydi. Bitta tranzaksiya bir marta hisoblanadi."""
    now = int(time.time() * 1000)
    if data.get("id") != tx.tid or data.get("summa") != db.get(m.Payment, tx.payment_id).amount:
        log.warning("Card Pay: javob to'lovga mos emas, tx %s", tx.id)
        return
    if data["holat"] != "tolandi":
        if data["holat"] != "kutilmoqda" and now > tx.provider_time + LATE:
            tx.state, tx.cancel_time = -1, now
            db.commit()
        return
    if db.execute(update(m.PaymentTx).where(m.PaymentTx.id == tx.id, m.PaymentTx.state != 2).values(state=2, perform_time=now)
                  .execution_options(synchronize_session=False)).rowcount != 1:
        db.rollback()
        return
    p = db.get(m.Payment, tx.payment_id)
    db.refresh(p)
    if p.status != "paid" and pay.payable(db, p):
        pay.apply_paid(db, p)  # tranzaksiya holati bilan birga saqlanadi
        return
    user = db.get(m.User, p.user_id)
    if p.status == "paid":
        sv.notify_admins(db, f"Ikki marta to'landi: {p.description}. Karta orqali yana {sv.money(tx.amount)} so'm tushdi, mijozga qaytaring.", user)
    else:  # buyurtma bekor bo'lgandan keyin tushgan pul
        for o in pay.payment_orders(db, p):
            if o.status == "cancelled" and not o.paid:
                o.paid, o.refund = True, "due"
        p.status = "paid"
        sv.notify_admins(db, f"Bekor bo'lgan buyurtmaga pul tushdi: {p.description}, {sv.money(tx.amount)} so'm. Mijozga qaytaring.", user)
    db.commit()


def tick(now: float | None = None) -> int:
    """Kuzatuvdagi to'lovlarni tekshiradi: ochiqlarini har safar, muddati o'tganlarini 5 daqiqada bir."""
    now = now or time.time()
    if not settings.CARDPAY_API_KEY:
        return 0
    done = 0
    with SessionLocal() as db:
        rows = db.scalars(select(m.PaymentTx).where(m.PaymentTx.provider == "karta", m.PaymentTx.state == 1).order_by(m.PaymentTx.id.desc())).all()
        for gone in set(_next) - {t.id for t in rows}:
            _next.pop(gone, None)
        for t in sorted((t for t in rows if _next.get(t.id, 0) <= now), key=lambda t: _next.get(t.id, 0))[:10]:
            _next[t.id] = now + (0 if now * 1000 < t.provider_time + 120_000 else 300)
            try:
                settle(db, t, _call("GET", f"tolovlar/{t.tid}"))
            except CardPayError as e:
                if e.code != "topilmadi":
                    raise
                t.state = -1  # Card Pay'da o'chirilgan
                db.commit()
            done += 1
    return done


def _loop():
    wait = 8
    while not _stop.wait(wait):
        wait = 8
        try:
            tick()
        except CardPayError:
            wait = 30
        except Exception:
            log.exception("Card Pay tekshiruvi")


def start():
    _stop.clear()
    threading.Thread(target=_loop, daemon=True, name="cardpay").start()


def stop():
    _stop.set()
