"""Shablonlar, sessiya, foydalanuvchini aniqlash va rol tekshiruvi."""
import os
from fastapi import Request, Depends
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from .db import get_db
from . import models as m, services as sv, payments as pay, tg
from .config import settings

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals.update(
    place_of=sv.place_of,
    money=sv.money, mln=sv.mln, dayname=sv.dayname, hm=sv.hm, duration_text=sv.duration_text,
    pretty_phone=sv.pretty_phone, masked_phone=sv.masked_phone, WEEKDAYS=sv.WEEKDAYS, ROLE_NAMES=m.ROLE_NAMES, SITE=settings.SITE_NAME,
    MONTHS=sv.MONTHS, card_methods=pay.card_methods, tg_link=tg.link_url, PAY_NAMES=pay.NAMES, test_pay=lambda: settings.PAYMENT_MODE == "test",
)

ROLE_HOME = {
    m.CLIENT: "/app",
    m.SALON_OWNER: "/salon",
    m.SELLER: "/sotuvchi",
    m.ADMIN: "/admin",
    m.MASTER: "/app",  # ustalar login qilsa mijoz sifatida yo'naltiriladi
}

NAV = {
    m.CLIENT: [
        ("bosh", "Asosiy", "/app", "home"),
        ("salonlar", "Salonlar", "/app/salonlar", "scissors"),
        ("dokon", "Do'kon", "/app/dokon", "bag"),
        ("yozilish", "Yozilishlar", "/app/yozilishlarim", "calendar"),
        ("toy", "To'y paketi", "/app/toy", "crown"),
        ("kosmetolog", "Kosmetolog", "/app/kosmetolog", "leaf"),
        ("bonus", "Bonuslar", "/app/bonus", "gift"),
        ("obuna", "Obuna", "/app/obuna", "diamond"),
        ("profil", "Profil", "/app/profil", "user"),
    ],
    m.SALON_OWNER: [
        ("panel", "Panel", "/salon", "home"),
        ("jadval", "Jadval", "/salon/jadval", "calendar"),
        ("mijozlar", "Mijozlar", "/salon/mijozlar", "users"),
        ("statistika", "Statistika", "/salon/statistika", "chart"),
        ("xizmatlar", "Xizmatlar", "/salon/xizmatlar", "list"),
        ("aksiya", "Aksiyalar", "/salon/aksiya", "tag"),
        ("sharhlar", "Sharhlar", "/salon/sharhlar", "star"),
        ("profil", "Salon profili", "/salon/profil", "building"),
    ],
    m.SELLER: [
        ("buyurtmalar", "Buyurtmalar", "/sotuvchi", "bag"),
        ("mahsulotlar", "Mahsulotlar", "/sotuvchi/mahsulotlar", "box"),
        ("kategoriyalar", "Kategoriyalar", "/sotuvchi/kategoriyalar", "tag"),
        ("teri-turlari", "Teri turlari", "/sotuvchi/teri-turlari", "leaf"),
        ("mijozlar", "Mijozlar", "/sotuvchi/mijozlar", "users"),
        ("hisob", "Hisob", "/sotuvchi/hisob", "wallet"),
        ("dokonim", "Do'kon profili", "/sotuvchi/profil", "building"),
    ],
    m.ADMIN: [
        ("panel", "Panel", "/admin", "chart"),
        ("salonlar", "Salonlar", "/admin/salonlar", "building"),
        ("dokonlar", "Do'konlar", "/admin/dokonlar", "bag"),
        ("foydalanuvchilar", "Foydalanuvchilar", "/admin/foydalanuvchilar", "users"),
        ("tolovlar", "To'lovlar", "/admin/tolovlar", "card"),
        ("sovga", "Sovg'a o'yinlari", "/admin/sovga", "gift"),
        ("elon", "E'lon yuborish", "/admin/elon", "bell"),
        ("shikoyatlar", "Shikoyatlar", "/admin/shikoyatlar", "alert"),
        ("mahsulotlar", "Mahsulotlar", "/admin/mahsulotlar", "grid"),
        ("yozishmalar", "Yozishmalar", "/admin/yozishmalar", "send"),
        ("kosmetolog", "Kosmetolog", "/admin/kosmetolog", "chat"),
        ("ilovalar", "Ilovalar", "/admin/ilovalar", "phone"),
    ],
}

TABS = {
    m.CLIENT: ["bosh", "salonlar", "dokon", "yozilish", "profil"],
    m.SALON_OWNER: ["panel", "jadval", "mijozlar", "statistika", "menu"],
    m.SELLER: ["buyurtmalar", "mahsulotlar", "mijozlar", "hisob", "dokonim"],
    m.ADMIN: ["panel", "salonlar", "dokonlar", "foydalanuvchilar", "tolovlar"],
}


class LoginRequired(Exception):
    pass


class Forbidden(Exception):
    def __init__(self, home="/"):
        self.home = home


def flash(request: Request, text: str, kind: str = "ok"):
    request.session.setdefault("flash", []).append([kind, text])


def current_user(request: Request, db: Session = Depends(get_db)) -> m.User | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    u = db.get(m.User, uid)
    if not u or u.is_blocked or request.session.get("v", 0) != u.session_ver:
        request.session.pop("uid", None)
        return None
    return u


def require(*roles):
    def dep(request: Request, db: Session = Depends(get_db)):
        u = current_user(request, db)
        if not u:
            raise LoginRequired()
        if roles and u.role not in roles and not (m.ADMIN in roles and u.is_admin):
            raise Forbidden(ROLE_HOME.get(u.role, "/"))
        return u
    return dep


def app_offer(request: Request) -> str:
    """Qaysi ilova taklif qilinadi: Android telefonga APK, Windows kompyuterga dastur. Ilovaning o'zida taklif yo'q."""
    ua = request.headers.get("user-agent", "")
    if "AzimaApp" in ua or "Telegram" in ua:
        return ""
    return "android" if "Android" in ua else "windows" if "Windows NT 1" in ua else ""


def old_app(request: Request) -> str:
    """1.0 ilova o'zini yangilay olmaydi: undagilarga yangisini qo'lda o'rnatish taklif qilinadi."""
    ua = request.headers.get("user-agent", "")
    return "" if "AzimaApp/1.0" not in ua else "windows" if "Windows" in ua else "android"


def render(request: Request, name: str, db: Session, user: m.User | None = None, active: str = "", **ctx):
    flashes = [] if request.headers.get("x-live") else request.session.pop("flash", [])  # fondagi yangilanish xabarni yutib yubormasin
    plan = sv.user_plan(db, user) if user else ""
    nav, tabs, ui_role, switch, admin_link, cosmet_new = [], [], "", None, False, 0
    if user:
        role = user.role if user.role != m.MASTER else m.CLIENT
        if user.is_admin and request.url.path.startswith("/admin"):
            switch = ({m.SALON_OWNER: "Salon paneli", m.SELLER: "Do'kon paneli"}.get(role, "Mijoz bo'limi"), ROLE_HOME[role], "user")
            role = m.ADMIN
        elif role in (m.SALON_OWNER, m.SELLER):
            if request.url.path.startswith("/app"):
                switch = ("Salon paneli" if role == m.SALON_OWNER else "Do'kon paneli", ROLE_HOME[role],
                          "building" if role == m.SALON_OWNER else "box")
                role = m.CLIENT
            else:
                switch = ("Mijoz bo'limi", "/app", "user")
        admin_link = user.is_admin and role != m.ADMIN
        cosmet = user.is_cosmet and role != m.ADMIN
        ui_role = role
        nav = [n for n in NAV.get(role, []) if n[0] != "ilovalar" or user.role == m.ADMIN]
        tab_ids = TABS.get(role, [])
        if cosmet:  # kosmetologga o'z ish bo'limi, mijozning "savol berish" sahifasi o'rniga
            nav = [n for n in nav if n[0] != "kosmetolog"]
            nav.insert(1, ("savollar", "Mijoz savollari", "/kosmetolog", "chat"))
            tab_ids = tab_ids[:1] + ["savollar"] + tab_ids[1:]
            cosmet_new = sv.waiting_questions(db, user.id)
        menu_item = ("menu", "Ko'proq", "/salon/menu", "menu")
        all_items = {n[0]: n for n in nav + [menu_item]}
        tabs = [all_items[t] for t in tab_ids if t in all_items]
    unread = 0
    if user:
        from sqlalchemy import select, func
        unread = db.scalar(select(func.count(m.Notification.id)).where(
            m.Notification.user_id == user.id, m.Notification.read == False)) or 0  # noqa
    return templates.TemplateResponse(request, name, {
        "user": user, "ui_role": ui_role, "switch": switch, "admin_link": admin_link, "cosmet_new": cosmet_new, "app_offer": app_offer(request), "old_app": old_app(request), "map_key": sv.get_setting(db, "yandex_map_key"), "plan": plan, "is_premium": sv.has_premium(plan), "nav": nav, "tabs": tabs,
        "active": active, "flashes": flashes, "unread": unread, **ctx,
    })


def sign_in(request: Request, u: m.User) -> str:
    """Sessiyani ochadi va qayerga o'tishni qaytaradi (salon egasi bo'lib kelgan — ariza sahifasiga)."""
    want, after = request.session.get("want"), request.session.get("next", "")
    request.session.clear()
    request.session["uid"], request.session["v"] = u.id, u.session_ver
    if after and u.role != m.ADMIN:  # botdagi tugmadan kelgan: kirgach o'sha suhbat ochiladi
        return after
    return "/app/salon-ochish" if want == "salon" and u.role == m.CLIENT else ROLE_HOME[u.role]


def redirect(url: str):
    return RedirectResponse(url, status_code=303)


def answer(request: Request, url: str):
    """Chat formasi: live.js yuborsa JSON (sahifa almashmaydi), oddiy yuborilsa odatdagi yo'naltirish."""
    page = request.headers.get("x-live")
    if not page:
        return redirect(url)
    same = url.split("?")[0] == page
    return JSONResponse({"url": url, "same": same, "flash": request.session.pop("flash", []) if same else []})
