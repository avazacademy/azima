"""To'lovlar. PAYMENT_MODE=test bo'lsa, Click/Payme o'rniga sinov sahifasi ochiladi.

Haqiqiy ulash uchun: create_checkout_url() ichida provayderning to'lov havolasini qaytaring
va /tolov/click/callback, /tolov/payme/callback yo'llarida apply_paid() ni chaqiring.
"""
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from . import models as m, services as sv
from .config import settings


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
    # Haqiqiy rejim: shu yerda Click yoki Payme havolasini yasang
    if p.provider == "payme":
        return f"https://checkout.paycom.uz/"  # merchant parametrlari bilan to'ldiring
    return f"https://my.click.uz/services/pay"  # service_id, merchant_id, amount, transaction_param


def _meta(p: m.Payment):
    out = {}
    for part in (p.meta or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k] = v
    return out


def apply_paid(db: Session, p: m.Payment):
    if p.status == "paid":
        return
    p.status = "paid"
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
    elif p.purpose == "order":
        ids = [int(i) for i in meta.get("orders", "").split(",") if i] or [p.ref_id]
        for oid in ids:
            order = db.get(m.Order, oid)
            if order and order.client_id == p.user_id:
                order.paid = True
                sv.notify(db, order.seller_id, f"Yangi buyurtma #{order.id} to'landi")
    elif p.purpose == "question":
        db.add(m.ChatMessage(client_id=user.id, from_client=True, text=p.meta, paid_extra=True))
    elif p.purpose == "deposit":
        b = db.get(m.Booking, p.ref_id)
        if b:
            sv.notify(db, b.salon.owner_id, f"To'y paketi uchun oldindan to'lov: {sv.money(p.amount)} so'm")
    db.commit()


def mark_failed(db: Session, p: m.Payment, reason: str = "Kartada mablag' yetmadi"):
    p.status = "failed"
    p.error = reason
    db.commit()
