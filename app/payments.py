"""To'lovlar.

PAYMENT_MODE=test — Click/Payme o'rniga sinov sahifasi, pul yechilmaydi.
PAYMENT_MODE=live — faqat .env da kalitlari bor provayderlar ko'rinadi; to'lovni routers/pay.py dagi so'rovlar tasdiqlaydi.
"karta" — Card Pay (cardpay.py), har ikki rejimda ham haqiqiy pul. Admin istalgan usulni panelda o'chirib qo'ya oladi.
"""
import base64
from datetime import datetime, timedelta
from urllib.parse import urlencode
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from . import models as m, services as sv
from .config import settings
from .db import SessionLocal

NAMES = {"click": "Click", "payme": "Payme", "karta": "Karta", "naqd": "Naqd", "uzum": "Uzum"}
NO_CARD = "Karta orqali to'lov hali ulanmagan. Admin bilan bog'laning."


def configured() -> list[str]:
    """Kalitlari to'liq kiritilgan provayderlar."""
    out = []
    if settings.CLICK_SERVICE_ID and settings.CLICK_MERCHANT_ID and settings.CLICK_SECRET_KEY:
        out.append("click")
    if settings.PAYME_MERCHANT_ID and settings.PAYME_KEY:
        out.append("payme")
    if settings.CARDPAY_API_KEY:
        out.append("karta")
    return out


def switched_off() -> set[str]:
    """Admin vaqtincha o'chirib qo'ygan usullar."""
    with SessionLocal() as db:
        return set(filter(None, sv.get_setting(db, "pay_off").split(",")))


def card_methods() -> list[str]:
    out = configured()
    if settings.PAYMENT_MODE == "test":
        out = ["click", "payme"] + [k for k in out if k == "karta"]
    off = switched_off() if out else set()
    return [k for k in out if k not in off]


def create_payment(db: Session, user: m.User, purpose: str, amount: int, description: str,
                   provider: str = "click", ref_id: int | None = None, meta: str = "") -> m.Payment:
    p = m.Payment(user_id=user.id, purpose=purpose, amount=amount, description=description,
                  provider=provider, ref_id=ref_id, meta=meta)
    db.add(p)
    db.commit()
    return p


def checkout_url(p: m.Payment) -> str:
    if p.provider == "karta":
        return f"/tolov/{p.id}/karta"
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
    elif p.purpose == "order":
        for order in payment_orders(db, p):
            order.paid = True
            sv.notify_order(db, order)
    elif p.purpose == "question":
        db.add(m.ChatMessage(client_id=user.id, from_client=True, text=p.meta, paid_extra=True))
    elif p.purpose == "shop_fee":
        shop = db.get(m.Shop, p.ref_id)
        if shop:
            db.add(m.ShopEntry(shop_id=shop.id, kind="income", amount=p.amount, method=p.provider, note="Onlayn to'lov", payment_id=p.id))
            sv.notify_admins(db, f"«{shop.name}» do'koni {sv.money(p.amount)} so'm to'ladi", user)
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
    # karta orqali summa olgan mijoz hozir pul o'tkazayotgan bo'lishi mumkin
    busy |= {o.id for p in db.scalars(select(m.Payment).join(m.PaymentTx, m.PaymentTx.payment_id == m.Payment.id).where(
        m.Payment.purpose == "order", m.PaymentTx.provider == "karta", m.PaymentTx.state == 1,
        m.PaymentTx.provider_time > now.timestamp() * 1000)) for o in payment_orders(db, p)}
    for o in rows:
        if o.id not in busy and sv.cancel_order(db, o, ("new",)):
            sv.notify(db, o.client_id, f"Buyurtma #{o.id} to'lanmagani uchun bekor qilindi")
    db.commit()
