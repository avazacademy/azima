import hmac
from collections import deque
from datetime import datetime, timedelta
from fastapi import APIRouter, Request, Depends, Form, Body, Header, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from ..db import get_db
from .. import live, models as m, services as sv, tg
from ..config import settings
from ..web import render, redirect, flash, current_user, sign_in, ROLE_HOME

router = APIRouter(prefix="/tg")

INIT_AGE = 24 * 3600
CONTACT_AGE = 15 * 60
BLOCKED = "Hisobingiz bloklangan. Admin bilan bog'laning."


def _link(db, u: m.User, tg_id: int):
    if u.telegram_id == tg_id:
        return
    db.execute(update(m.User).where(m.User.telegram_id == tg_id).values(telegram_id=None))
    u.telegram_id = tg_id
    db.flush()
    sv.notify(db, u.id, f"{u.first_name}, hisobingiz Telegramga ulandi. Yozilish, buyurtma va eslatmalar shu yerga keladi.")


def _login(request: Request, u: m.User):
    return {"ok": True, "url": sign_in(request, u)}


@router.post("/kirish")
def tg_login(request: Request, init: str = Form(""), manual: int = Form(0), db: Session = Depends(get_db)):
    data = tg.verify(init, INIT_AGE)
    if not data or "user" not in data:
        return {"ok": False, "msg": "Ilovani yopib, botdan qaytadan oching"}
    if request.session.get("tg_off") and not manual:  # o'zi chiqib ketgan — avtomatik qayta kiritmaymiz
        return {"ok": False, "need_phone": True}
    u = db.scalar(select(m.User).where(m.User.telegram_id == data["user"]["id"], m.User.role != m.ADMIN))
    if not u:
        return {"ok": False, "need_phone": True}
    if u.is_blocked:
        return {"ok": False, "msg": BLOCKED}
    return _login(request, u)


@router.post("/telefon")
def tg_phone(request: Request, init: str = Form(""), contact: str = Form(""), db: Session = Depends(get_db)):
    data, c = tg.verify(init, INIT_AGE), tg.verify(contact, CONTACT_AGE)
    if not data or not c or "user" not in data or "contact" not in c:
        return {"ok": False, "msg": "Raqam tasdiqlanmadi. Ilovani yopib, botdan qaytadan oching"}
    who, card = data["user"], c["contact"]
    if card.get("user_id") != who["id"]:
        return {"ok": False, "msg": "Faqat o'zingizning raqamingizni ulashing"}
    ph = sv.normalize_phone(str(card.get("phone_number", "")))
    if not ph:
        return {"ok": False, "msg": "Telefon raqam kelmadi. Qayta urinib ko'ring"}
    u = db.scalar(select(m.User).where(m.User.phone == ph))
    if u:
        if u.role == m.ADMIN:
            return {"ok": False, "msg": "Admin login va parol bilan kiradi"}
        if u.is_blocked:
            return {"ok": False, "msg": BLOCKED}
        _link(db, u, who["id"])
        db.commit()
        return _login(request, u)
    request.session["tg_reg"] = {"id": who["id"], "phone": ph, "first_name": (who.get("first_name") or "")[:60],
                                 "last_name": (who.get("last_name") or "")[:60]}
    return {"ok": True, "url": "/tg/royxat"}


@router.post("/ulash")
def tg_link(request: Request, init: str = Form(""), db: Session = Depends(get_db)):
    """Login-parol bilan kirgan foydalanuvchi Telegramini o'z hisobiga ulaydi."""
    user, data = current_user(request, db), tg.verify(init, INIT_AGE)
    if not user or user.role == m.ADMIN or not data or "user" not in data:
        return {"ok": False, "msg": "Ulanmadi. Ilovani yopib, botdan qaytadan oching"}
    _link(db, user, data["user"]["id"])
    db.commit()
    return {"ok": True}


@router.get("/royxat")
def tg_register(request: Request, db: Session = Depends(get_db)):
    reg = request.session.get("tg_reg")
    if not reg:
        return redirect("/kirish")
    return render(request, "public/tg_register.html", db, None, reg=reg, phone=sv.pretty_phone(reg["phone"]),
                  regions=sv.REGIONS)


@router.post("/royxat")
def tg_register_finish(request: Request, first_name: str = Form(""), last_name: str = Form(""), district: str = Form(""),
                       referral: str = Form(""), agree: str = Form(""), db: Session = Depends(get_db)):
    reg = dict(request.session.get("tg_reg") or {})
    if not reg:
        return redirect("/kirish")
    reg.update(first_name=first_name.strip()[:60], last_name=last_name.strip()[:60], district=district,
               referral=referral.strip().upper()[:20])
    request.session["tg_reg"] = reg
    region = next((r for r, ds in sv.REGIONS.items() if district in ds), None)
    problem = ("Ismingizni kiriting" if not reg["first_name"] else "Tumanni tanlang" if not region
               else "Davom etish uchun roziligingizni belgilang" if not agree else "")
    if problem:
        flash(request, problem, "err")
        return redirect("/tg/royxat")
    if db.scalar(select(m.User.id).where(m.User.phone == reg["phone"])):
        request.session.pop("tg_reg")
        flash(request, sv.PHONE_TAKEN, "err")
        return redirect("/kirish")
    u = m.User(phone=reg["phone"], role=m.CLIENT, first_name=reg["first_name"], last_name=reg["last_name"],
               region=region, district=district, referral_code=sv.gen_code(6))
    sv.create_client(db, u, reg["referral"])
    _link(db, u, reg["id"])
    sv.notify_new_user(db, u)
    db.commit()
    home = sign_in(request, u)
    return redirect("/royxat/tayyor" if home == ROLE_HOME[u.role] else home)


# ---------------- Botga yozilgan xabarlar ----------------
_seen: deque = deque(maxlen=500)  # Telegram javob ololmasa bir xabarni qayta yuboradi


@router.post("/webhook")
def tg_webhook(upd: dict = Body(...), x_telegram_bot_api_secret_token: str = Header(""), db: Session = Depends(get_db)):
    if not tg.settings.TELEGRAM_BOT_TOKEN or not hmac.compare_digest(
            x_telegram_bot_api_secret_token.encode(), tg.webhook_secret().encode()):
        raise HTTPException(403)
    uid, msg = upd.get("update_id"), upd.get("message") or {}
    chat = msg.get("chat") or {}
    if uid in _seen or chat.get("type") != "private":
        return {"ok": True}
    if msg.get("contact"):
        _on_contact(db, chat["id"], (msg.get("from") or {}).get("id"), msg["contact"])
    else:
        _on_message(db, chat["id"], (msg.get("text") or msg.get("caption") or "").strip(), "text" in msg)
    db.commit()
    _seen.append(uid)
    return {"ok": True}


ASK_PHONE = {"keyboard": [[{"text": "📱 Raqamimni yuborish", "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}


def _on_contact(db, chat_id: int, sender: int | None, card: dict):
    """Saytdagi ro'yxatni faqat raqamning haqiqiy egasi tasdiqlaydi."""
    say = lambda t, kb={"remove_keyboard": True}: tg.queue_message(db, chat_id, t, kb)  # noqa: E731
    if not sender or card.get("user_id") != sender:
        return say("Faqat o'zingizning raqamingizni pastdagi tugma orqali yuboring.", ASK_PHONE)
    ph = sv.normalize_phone(str(card.get("phone_number", "")))
    done, answer = sv.confirm_signup(db, ph, sender)
    say(answer) if done else say(answer, ASK_PHONE)


def _on_message(db, chat_id: int, text: str, is_text: bool):
    say = lambda t: tg.queue_message(db, chat_id, t)  # noqa: E731
    if text.startswith("/start"):
        if text[6:].strip().startswith("royxat_"):
            row = sv.open_signup_link(db, text[6:].strip()[7:], chat_id)
            if not row:
                return say("Havola eskirgan. Saytga qaytib, «Telegram orqali tasdiqlash» tugmasini qayta bosing.")
            return tg.queue_message(db, chat_id, f"Azima saytida {sv.pretty_phone(row.phone)} raqamiga hisob ochilmoqda.\n\n"
                                    "Tasdiqlash uchun pastdagi «Raqamimni yuborish» tugmasini bosing. "
                                    "Saytda o'zingiz ro'yxatdan o'tmayotgan bo'lsangiz, raqamni yubormang.", ASK_PHONE)
        aid = tg.read_admin_code(text[6:].strip())
        admin = db.get(m.User, aid) if aid else None
        if admin and admin.role == m.ADMIN:
            admin.notify_tg = chat_id
            return say("Tayyor! Yangi foydalanuvchilar va ularning javoblari haqida xabarlar endi shu yerga keladi.")
        return tg.queue_message(db, chat_id, "Assalomu alaykum! Azima — salonlarga onlayn yozilish.\n\nBoshlash uchun pastdagi tugmani bosing. "
                                "Savolingiz bo'lsa, shu yerga yozing — admin javob beradi.", {"inline_keyboard": [
                                    [{"text": "AZIMA'ni ochish", "web_app": {"url": settings.PUBLIC_URL}}],
                                    [{"text": "📲 Android ilovani yuklab olish", "url": settings.PUBLIC_URL.rstrip("/") + "/ilova?tur=android"}]]})
    u = db.scalar(select(m.User).where(m.User.telegram_id == chat_id))
    if not u:
        if db.scalar(select(m.User.id).where(m.User.notify_tg == chat_id, m.User.role == m.ADMIN)):
            return say("Foydalanuvchiga javobni admin paneldagi \"Yozishmalar\" bo'limidan yozing.")
        return say("Avval ro'yxatdan o'ting: pastdagi tugmani bosing. Keyin shu yerdan adminga yozishingiz mumkin.")
    if u.is_blocked:
        return
    if not text:
        return say("Hozircha faqat matnli xabar yubora olasiz.")
    text = text[:3500]
    last = db.scalar(select(m.AdminMessage).where(m.AdminMessage.user_id == u.id).order_by(m.AdminMessage.id.desc()))
    db.add(m.AdminMessage(user_id=u.id, from_user=True, text=text))
    live.poke(db, *sv.admin_ids(db))
    sv.notify_admins(db, f"{u.full_name} yozdi:\n{text}", u)
    if not is_text:
        say("Adminga faqat matn yuborildi, rasm va fayllar hozircha yetib bormaydi.")
    elif not last or not last.from_user or last.created_at < datetime.now() - timedelta(minutes=30):
        say("Xabaringiz adminga yetdi. Javob shu yerga keladi.")
