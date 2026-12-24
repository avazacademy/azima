"""To'lovlar.

PAYMENT_MODE=test — Click/Payme o'rniga sinov sahifasi, pul yechilmaydi.
PAYMENT_MODE=live — faqat .env da kalitlari bor provayderlar ko'rinadi; to'lovni routers/pay.py dagi so'rovlar tasdiqlaydi.
"""
import base64
from datetime import datetime, timedelta
from urllib.parse import urlencode
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from . import models as m, services as sv
from .config import settings

NAMES = {"click": "Click", "payme": "Payme", "naqd": "Naqd", "uzum": "Uzum"}
NO_CARD = "Karta orqali to'lov hali ulanmagan. Admin bilan bog'laning."


def configured() -> list[str]:
    """Kalitlari to'liq kiritilgan provayderlar."""
    out = []
    if settings.CLICK_SERVICE_ID and settings.CLICK_MERCHANT_ID and settings.CLICK_SECRET_KEY:
        out.append("click")
    if settings.PAYME_MERCHANT_ID and settings.PAYME_KEY:
        out.append("payme")
    return out


def card_methods() -> list[str]:
    return ["click", "payme"] if settings.PAYMENT_MODE == "test" else configured()


def create_payment(db: Session, user: m.User, purpose: str, amount: int, description: str,
                   provider: str = "click", ref_id: int | None = None, meta: str = "") -> m.Payment:
    p = m.Payment(user_id=user.id, purpose=purpose, amount=amount, description=description,
                  provider=provider, ref_id=ref_id, meta=meta)
    db.add(p)
    db.commit()
    return p


def checkout_url(p: m.Payment) -> str:
    if settings.PAYMENT_MODE == "test":
        return f"/tolov/{p.id}"
    back = f"{settings.PUBLIC_URL.rstrip('/')}/tolov/{p.id}/holat"
    if p.provider == "payme":
        raw = f"m={settings.PAYME_MERCHANT_ID};ac.payment_id={p.id};a={p.amount * 100};l=uz;c={back}"
        return "https://checkout.paycom.uz/" + base64.b64encode(raw.encode()).decode()
    return "https://my.click.uz/services/pay?" + urlencode({
        "service_id": settings.CLICK_SERVICE_ID, "merchant_id": settings.CLICK_MERCHANT_ID,
        "amount": p.amount, "transaction_param": p.id, "return_url": back})


def _meta(p: m.Payment):
    out = {}
    for part in (p.meta or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k] = v
    return out


def payment_orders(db: Session, p: m.Payment) -> list[m.Order]:
    ids = [int(i) for i in _meta(p).get("orders", "").split(",") if i] or [p.ref_id]
    return [o for o in (db.get(m.Order, i) for i in ids if i) if o and o.client_id == p.user_id]


def payable(db: Session, p: m.Payment) -> bool:
    """Shu to'lovni hozir qabul qilsa bo'ladimi (buyurtma bekor bo'lgan bo'lsa — yo'q)."""
    if p.status not in ("pending", "processing", "failed"):
        return False
    if p.purpose == "order":
        orders = payment_orders(db, p)
        return bool(orders) and all(o.status != "cancelled" and not o.paid for o in orders)
    if p.purpose == "salon_join":
        s = db.get(m.Salon, p.ref_id)
        return bool(s and s.status != "deleted" and not s.join_paid_at)
    return True


def apply_paid(db: Session, p: m.Payment):
    # bir to'lov ikki marta qo'llanmasin: holat bazaning o'zida shartli o'zgaradi
    if db.execute(update(m.Payment).where(m.Payment.id == p.id, m.Payment.status != "paid").values(status="paid", error="")
                  .execution_options(synchronize_session=False)).rowcount != 1:
        db.rollback()
        return
    db.refresh(p)
    meta = _meta(p)
    user = db.get(m.User, p.user_id)
    if p.purpose == "subscription":
        sv.extend_subscription(db, user, meta.get("plan", "premium"), int(meta.get("days", 30)), p.provider)
        sv.notify(db, user.id, f"Obuna faollashdi: {meta.get('plan', 'premium').capitalize()}")
    elif p.purpose == "salon_plan":
        salon = db.get(m.Salon, int(meta["salon"]))
        salon.plan = meta.get("plan", "standard")
        base = salon.plan_paid_until if salon.plan_paid_until and salon.plan_paid_until > datetime.now() else datetime.now()
        salon.plan_paid_until = base + timedelta(days=30)
        if salon.plan == "business":
            salon.top_until = salon.plan_paid_until
    elif p.purpose == "salon_join":
        salon = db.get(m.Salon, p.ref_id)
        salon.join_paid_at = datetime.now()
        if salon.status == "unpaid":
            salon.status = "active"
            sv.notify(db, salon.owner_id, f"Qo'shilish to'lovi qabul qilindi. «{salon.name}» endi mijozlarga ko'rinadi.")
        sv.notify_admins(db, f"«{salon.name}» qo'shilish to'lovini qildi: {sv.money(p.amount)} so'm", user)
    elif p.purpose == "order":
        for order in payment_orders(db, p):
            order.paid = True
            sv.notify(db, order.seller_id, f"Yangi buyurtma #{order.id} to'landi")
    elif p.purpose == "question":
        db.add(m.ChatMessage(client_id=user.id, from_client=True, text=p.meta, paid_extra=True))
    elif p.purpose == "deposit":
        b = db.get(m.Booking, p.ref_id)
        if b:
            sv.notify(db, b.salon.owner_id, f"To'y paketi uchun oldindan to'lov: {sv.money(p.amount)} so'm")
    db.commit()


def refund(db: Session, p: m.Payment) -> bool:
    """Provayder pulni qaytarganda. Faqat hali yetkazilmagan buyurtmalar uchun mumkin."""
    if p.purpose != "order":
        return False
    orders = payment_orders(db, p)
    if any(o.status == "delivered" for o in orders):
        return False
    for o in orders:
        sv.cancel_order(db, o, ("new", "accepted", "shipping"))
        o.paid, o.refund = False, "done"
        sv.notify(db, o.client_id, f"Buyurtma #{o.id} bekor qilindi, pul kartangizga qaytariladi")
        sv.notify(db, o.seller_id, f"Buyurtma #{o.id} to'lovi qaytarildi, buyurtma bekor")
    p.status, p.error = "refunded", "Pul qaytarilgan"
    db.commit()
    return True


def mark_failed(db: Session, p: m.Payment, reason: str = "Kartada mablag' yetmadi"):
    if p.status == "paid":
        return
    p.status = "failed"
    p.error = reason
    db.commit()


def expire_orders(db: Session, minutes: int = 60):
    """Karta bilan to'lanmay qolgan buyurtmalarni bekor qiladi: mahsulot omborga, bonus mijozga qaytadi."""
    now = datetime.now()
    rows = db.scalars(select(m.Order).where(m.Order.status == "new", m.Order.paid == False, m.Order.method != "naqd",  # noqa: E712
                                            m.Order.created_at < now - timedelta(minutes=minutes))).all()
    if not rows:
        return
    busy = {o.id for p in db.scalars(select(m.Payment).where(
        m.Payment.purpose == "order", m.Payment.status == "processing", m.Payment.created_at > now - timedelta(hours=13)))
        for o in payment_orders(db, p)}
    for o in rows:
        if o.id not in busy and sv.cancel_order(db, o, ("new",)):
            sv.notify(db, o.client_id, f"Buyurtma #{o.id} to'lanmagani uchun bekor qilindi")
    db.commit()
