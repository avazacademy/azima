import os
from datetime import datetime, timezone
from fastapi import APIRouter, Request, Depends, Form
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import cardpay, models as m, services as sv, payments as pay, releases as rel
from ..config import settings
from ..web import render, redirect, flash, current_user, sign_in, app_offer, ROLE_HOME

router = APIRouter()

ADMIN_PHONE = "+998 95 074 02 45"  # salonchi/sotuvchi bo'lmoqchilar shu yerga yozadi
ADMIN_TG = "https://t.me/AvazCoder_uz"


@router.get("/")
def landing(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user:
        return redirect(ROLE_HOME[user.role])
    stats = dict(
        salons=db.scalar(select(func.count(m.Salon.id)).where(m.Salon.status == "active")) or 0,
    )
    return render(request, "public/landing.html", db, user, stats=stats,
                  prices=sv.PLAN_PRICES)


@router.get("/ilova")
def apps_page(request: Request, tur: str = "", db: Session = Depends(get_db)):
    return render(request, "public/apps.html", db, None, tur=tur if tur in rel.KINDS else app_offer(request) or "android", hide_offer=True)


@router.get("/ilova/{tur}")
def app_file(tur: str, db: Session = Depends(get_db)):
    if tur not in rel.KINDS:
        return redirect("/ilova")
    name, mime = rel.KINDS[tur]
    return FileResponse(rel.current(db, tur)["path"], media_type=mime, filename=name, headers={"Cache-Control": "no-cache"})


@router.get("/ilova/{tur}/versiya")
def app_version(tur: str, db: Session = Depends(get_db)):
    """O'rnatilgan ilovalar shu yerdan yangi versiya borligini biladi."""
    if tur not in rel.KINDS:
        return redirect("/ilova")
    now = rel.current(db, tur)
    return JSONResponse({k: now[k] for k in ("code", "version", "size", "sha256", "notes")}, headers={"Cache-Control": "no-cache"})


@router.get("/xarita")
def map_page(request: Request, s: int = 0, d: int = 0, db: Session = Depends(get_db)):
    """Ochiq sahifa: Yandex kaliti bepul bo'lishi uchun xarita hammaga ochiq turishi kerak."""
    places = sv.map_places(db)
    focus = f"salon-{s}" if s else f"shop-{d}" if d else ""
    x = db.get(m.Salon, s) if s else db.get(m.Shop, d) if d else None
    missing = x if x and x.status == "active" and all(p["id"] != focus for p in places) else None
    return render(request, "public/map.html", db, current_user(request, db), "salonlar", places=places, focus=focus, missing=missing)


@router.get("/kirish")
def login_page(request: Request, rol: str = "", db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user:
        return redirect("/app/salon-ochish" if rol == "salon" and user.role == m.CLIENT else ROLE_HOME[user.role])
    if rol:  # "Salonni ro'yxatdan o'tkazish" tugmasidan kelgan
        request.session["want"] = rol[:10]
    return render(request, "public/login.html", db, None, admin_phone=ADMIN_PHONE, admin_tg=ADMIN_TG)


def find_login_user(db, login: str):
    """Login (username) yoki telefon raqam bo'yicha foydalanuvchini topadi."""
    login = login.strip().lstrip("@")
    if login and all(ch.isdigit() or ch in "+ -()" for ch in login):
        return db.scalar(select(m.User).where(m.User.phone == sv.normalize_phone(login)))
    return db.scalar(select(m.User).where(m.User.username == login.lower()))


@router.post("/kirish")
def login_submit(request: Request, login: str = Form(""), password: str = Form(""), db: Session = Depends(get_db)):
    ip, key = request.client.host if request.client else "", login.strip().lstrip("@").lower()[:40]
    if sv.too_many_fails(ip, key):
        flash(request, sv.TOO_MANY, "err")
        return redirect("/kirish")
    user = find_login_user(db, login)
    if not user or not user.password_hash or not sv.verify_password(password, user.password_hash):
        sv.add_fail(ip, key)
        request.session["last_login"] = login.strip()[:40]
        flash(request, "Login yoki parol noto'g'ri", "err")
        return redirect("/kirish")
    if user.is_blocked:
        flash(request, "Hisobingiz bloklangan. Admin bilan bog'laning.", "err")
        return redirect("/kirish")
    sv.clear_fails(ip, key)
    return redirect(sign_in(request, user))


REG_STEPS = {1: "Ma'lumotlar", 2: "Hisob sozlamalari", 3: "Tasdiqlash"}


@router.get("/royxat")
def register_page(request: Request, qadam: int = 1, db: Session = Depends(get_db)):
    reg = request.session.get("reg") or {}
    if qadam >= 2 and not reg.get("first_name"):
        return redirect("/royxat")
    if qadam >= 3 and not reg.get("password_hash"):
        return redirect("/royxat?qadam=2")
    step = qadam if qadam in REG_STEPS else 1
    ph = reg.get("phone", "")
    channel, bot_url = sv.code_channel(), ""
    if step == 3 and channel == "telegram":
        if not sv.find_signup(db, reg.get("token", "")):
            reg = {**reg, "token": sv.start_signup(db, reg)}
            request.session["reg"] = reg
        bot_url = f"https://t.me/{settings.TELEGRAM_BOT_NAME}?start=royxat_{reg['token']}"
    return render(request, "public/register.html", db, None, phone=sv.pretty_phone(ph) if ph else "",
                  admin_phone=ADMIN_PHONE, admin_tg=ADMIN_TG, step=step, channel=channel,
                  bot_url=bot_url, steps=REG_STEPS, reg=reg, regions=sv.REGIONS)


@router.post("/royxat/1")
async def register_step1(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    reg = dict(request.session.get("reg") or {})
    keys = ["first_name", "last_name", "phone", "birth_date", "region", "district", "referral"]
    reg.update({k: (form.get(k) or "").strip() for k in keys})
    reg["referral"] = reg["referral"].upper()
    reg["agree"] = bool(form.get("agree"))
    ph = sv.normalize_phone(reg.get("phone", ""))
    reg["phone"] = ph
    sv.drop_signup(db, reg.pop("token", ""))
    request.session["reg"] = reg
    if not reg["first_name"]:
        flash(request, "Ismingizni kiriting", "err")
        return redirect("/royxat")
    if len(ph) != 13:
        flash(request, "Telefon raqamni to'liq kiriting: +998 XX XXX XX XX", "err")
        return redirect("/royxat")
    if reg["district"] not in sv.REGIONS.get(reg["region"], []):
        flash(request, "Tumanni tanlang", "err")
        return redirect("/royxat")
    if sv.phone_taken(db, ph):
        flash(request, "Bu raqamda hisob mavjud. Kirish sahifasidan kiring yoki boshqa raqam yozing.", "err")
        return redirect("/royxat")
    if not reg["agree"]:
        flash(request, "Davom etish uchun roziligingizni belgilang", "err")
        return redirect("/royxat")
    return redirect("/royxat?qadam=2")


def _username_problem(db, username: str) -> str:
    if not sv.USERNAME_RE.match(username):
        return "Login 3–30 belgi: kichik lotin harflari, raqam, _ yoki ."
    if db.scalar(select(m.User.id).where(m.User.username == username)):
        return "Bu login band. Boshqasini tanlang"
    return ""


@router.get("/royxat/login-tekshir")
def username_check(u: str = "", db: Session = Depends(get_db)):
    msg = _username_problem(db, u.strip().lstrip("@").lower())
    return {"ok": not msg, "msg": msg}


@router.post("/royxat/2")
def register_step2(request: Request, username: str = Form(""), password: str = Form(""), password2: str = Form(""),
                   db: Session = Depends(get_db)):
    reg = dict(request.session.get("reg") or {})
    ph = reg.get("phone", "")
    if not ph or not reg.get("first_name"):
        return redirect("/royxat")
    username = username.strip().lstrip("@").lower()
    reg["username"] = username
    sv.drop_signup(db, reg.pop("token", ""))
    request.session["reg"] = reg
    problem = _username_problem(db, username)
    if not problem and len(password) < 6:
        problem = "Parol kamida 6 belgidan iborat bo'lsin"
    if not problem and password != password2:
        problem = "Parollar mos kelmadi"
    if problem:
        flash(request, problem, "err")
        return redirect("/royxat?qadam=2")
    reg["password_hash"] = sv.hash_password(password)
    request.session["reg"] = reg
    channel = sv.code_channel()
    code = sv.send_sms_code(db, ph) if channel != "telegram" else ""
    if channel == "test":
        flash(request, f"Sinov rejimi: tasdiqlash kodi — {code}", "info")
    return redirect("/royxat?qadam=3")


@router.post("/royxat/kod")
def register_resend(request: Request, db: Session = Depends(get_db)):
    reg = request.session.get("reg") or {}
    ph = reg.get("phone", "")
    channel = sv.code_channel()
    if not ph or channel == "telegram":
        return redirect("/royxat?qadam=3" if ph else "/royxat")
    code = sv.send_sms_code(db, ph)
    flash(request, f"Yangi kod: {code}" if channel == "test" else "Kod qayta yuborildi", "info")
    return redirect("/royxat?qadam=3")


@router.post("/royxat/holat")
def register_status(request: Request, db: Session = Depends(get_db)):
    """3-qadam sahifasi kutadi: botda raqam tasdiqlansa, shu brauzer hisobga kiradi."""
    reg = request.session.get("reg") or {}
    row = sv.find_signup(db, reg.get("token", ""))
    if not row:
        return {"url": "/app" if current_user(request, db) else "/royxat?qadam=3"}
    if row.user_id:
        u = db.get(m.User, row.user_id)
        if not u or u.is_blocked:
            request.session.pop("reg")
            return {"url": "/kirish"}
        home = sign_in(request, u)
        return {"url": "/royxat/tayyor" if home == ROLE_HOME[u.role] else home}
    if sv.phone_taken(db, row.phone):
        flash(request, sv.PHONE_TAKEN, "err")
        return {"url": "/kirish"}
    if _username_problem(db, reg.get("username", "")):
        flash(request, "Bu login band bo'lib qoldi. Boshqasini tanlang", "err")
        return {"url": "/royxat?qadam=2"}
    return {"url": ""}


@router.post("/royxat/3")
def register_finish(request: Request, code: str = Form(""), db: Session = Depends(get_db)):
    reg = request.session.get("reg") or {}
    ph = reg.get("phone", "")
    if not ph or not reg.get("password_hash"):
        return redirect("/kirish")
    if sv.code_channel() == "telegram":  # kod yo'q: raqam faqat botda tasdiqlanadi
        return redirect("/royxat?qadam=3")
    ip, key = request.client.host if request.client else "", "sms:" + ph
    if sv.too_many_fails(ip, key):
        flash(request, sv.TOO_MANY, "err")
        return redirect("/royxat?qadam=3")
    if not sv.check_sms_code(db, ph, code):
        sv.add_fail(ip, key)
        flash(request, "Kod noto'g'ri yoki eskirgan", "err")
        return redirect("/royxat?qadam=3")
    if sv.phone_taken(db, ph):
        flash(request, sv.PHONE_TAKEN, "err")
        return redirect("/kirish")
    if _username_problem(db, reg.get("username", "")):
        flash(request, "Bu login band bo'lib qoldi. Boshqasini tanlang", "err")
        return redirect("/royxat?qadam=2")
    u = sv.open_account(db, reg)
    db.commit()
    home = sign_in(request, u)
    return redirect("/royxat/tayyor" if home == ROLE_HOME[u.role] else home)


@router.get("/royxat/tayyor")
def register_done(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect("/kirish")
    return render(request, "public/register_done.html", db, None, home=ROLE_HOME[user.role], role=user.role,
                  admin_phone=ADMIN_PHONE, admin_tg=ADMIN_TG)


@router.get("/chiqish")
def logout(request: Request):
    request.session.clear()
    request.session["tg_off"] = 1
    return redirect("/")


# ---------- To'lov sahifasi (sinov rejimi) ----------
@router.get("/tolov/{pid}")
def pay_page(pid: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    p = db.get(m.Payment, pid)
    if settings.PAYMENT_MODE != "test" or not user or not p or p.user_id != user.id or p.provider == "karta":
        return redirect("/")
    return render(request, "public/pay.html", db, user, p=p, back=request.session.get("pay_back", "/"))


@router.post("/tolov/{pid}")
def pay_do(pid: int, request: Request, result: str = Form("ok"), db: Session = Depends(get_db)):
    user = current_user(request, db)
    p = db.get(m.Payment, pid)
    # Haqiqiy rejimda to'lovni faqat Click/Payme tasdiqlaydi, mijozning o'zi emas
    if settings.PAYMENT_MODE != "test" or not user or not p or p.user_id != user.id or p.provider == "karta":
        return redirect("/")
    back = request.session.pop("pay_back", None) or ROLE_HOME[user.role]
    if result == "ok":
        pay.apply_paid(db, p)
        flash(request, f"To'lov qabul qilindi: {sv.money(p.amount)} so'm", "ok")
        nxt = request.session.pop("pay_next", None)
        return redirect(nxt or back)
    pay.mark_failed(db, p)
    flash(request, "To'lov o'tmadi: kartada mablag' yetmadi", "err")
    return redirect(back)


@router.get("/tolov/{pid}/holat")
def pay_status(pid: int, request: Request, db: Session = Depends(get_db)):
    """Click/Payme sahifasidan qaytganda: natijani provayder serveri alohida yuboradi."""
    user = current_user(request, db)
    p = db.get(m.Payment, pid)
    if not user or not p or p.user_id != user.id:
        return redirect("/")
    if p.status == "paid":
        flash(request, f"To'lov qabul qilindi: {sv.money(p.amount)} so'm", "ok")
        back = request.session.pop("pay_back", None) or ROLE_HOME[user.role]
        return redirect(request.session.pop("pay_next", None) or back)
    return render(request, "public/pay_status.html", db, user, p=p, back=request.session.get("pay_back", "/"))


def _card_payment(pid: int, request: Request, db: Session):
    user = current_user(request, db)
    p = db.get(m.Payment, pid)
    return (user, p) if user and p and p.user_id == user.id and p.provider == "karta" else (user, None)


@router.get("/tolov/{pid}/karta")
def card_page(pid: int, request: Request, db: Session = Depends(get_db)):
    """Karta raqami va aynan o'tkaziladigan summa."""
    user, p = _card_payment(pid, request, db)
    if not p:
        return redirect("/")
    x, problem = None, ""
    if p.status != "paid":
        if not pay.payable(db, p):
            problem = "Buyurtma bekor qilingan, pul o'tkazmang."
        elif "karta" not in pay.card_methods() and not cardpay.last_tx(db, p):
            problem = "Bu to'lov usuli hozir o'chirilgan. Boshqa usulni tanlang."
        else:
            try:
                x = cardpay.invoice(db, p)
            except cardpay.CardPayError as e:
                problem = str(e)
            db.refresh(p)
    if p.status == "paid":
        return redirect(f"/tolov/{p.id}/holat")
    left = max(0, int((datetime.fromisoformat(x["amal_qiladi"]) - datetime.now(timezone.utc)).total_seconds())) if x else 0
    resp = render(request, "public/pay_card.html", db, user, p=p, x=x, left=left, problem=problem, back=request.session.get("pay_back", "/"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@router.post("/tolov/{pid}/karta")
def card_renew(pid: int, request: Request, db: Session = Depends(get_db)):
    """Vaqti tugagach yangi summa oladi."""
    _, p = _card_payment(pid, request, db)
    if not p:
        return redirect("/")
    if "karta" in pay.card_methods() and pay.payable(db, p):
        try:
            cardpay.invoice(db, p, renew=True)
        except cardpay.CardPayError as e:
            flash(request, str(e), "err")
    return redirect(f"/tolov/{p.id}/karta")


@router.get("/tolov/{pid}/karta/holat")
def card_state(pid: int, request: Request, db: Session = Depends(get_db)):
    _, p = _card_payment(pid, request, db)
    return {"tolandi": bool(p and p.status == "paid")}


@router.get("/xabarlar")
def notifications(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect("/kirish")
    rows = db.scalars(select(m.Notification).where(m.Notification.user_id == user.id)
                      .order_by(m.Notification.id.desc()).limit(50)).all()
    resp = render(request, "public/notifications.html", db, user, rows=rows)
    for r in rows:
        r.read = True
    db.commit()
    return resp
