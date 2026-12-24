"""Biznes qoidalari: obuna, narx/chegirma, bo'sh vaqtlar, bonus, xabarnoma, to'lov (sinov rejimi)."""
import logging, os, random, re, secrets, string, threading, time as _clock, uuid
from datetime import datetime, date, time, timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import models as m, tg
from .config import settings

log = logging.getLogger("azima")

PLAN_PRICES = {"premium": 45000}
PLAN_DAYS = 150  # 3 oy to'lov + 2 oy bonus = 5 oy
SALON_PLANS = {"free": 0, "standard": 150000, "business": 300000}
SALON_PLAN_NAMES = {"free": "Bepul", "standard": "Standart", "business": "Biznes"}
FREE_PLAN_LIMIT = 20
BONUS_PCT = 5
REFERRAL_BONUS = 5000
REVIEW_BONUS = 500
SELLER_COMMISSION = 10
EXTRA_QUESTION_PRICE = 15000
CATEGORIES = [
    "Soch", "Manikyur", "Pedikyur", "Qosh",
    "Kiprik", "Makiyaj", "Permanent makiyaj", "Yuz parvarishi",
    "Depilatsiya", "Tana parvarishi va SPA", "Kelin xizmatlari",
    "Erkaklar uchun", "Bolalar uchun", "Pirsing va boshqalar",
]
PRODUCT_CATEGORIES = [
    "Yuz parvarishi", "Dekorativ kosmetika", "Parfyumeriya",
    "Soch parvarishi", "Tana parvarishi", "Qo'l va oyoq parvarishi",
    "Manikyur va pedikyur", "Erkaklar parvarishi", "Bolalar parvarishi",
    "Shaxsiy gigiyena", "Og'iz va tish parvarishi", "Depilyatsiya va epilyatsiya",
    "Kosmetika aksessuarlari", "Uy uchun aromatlar", "Sovg'a to'plamlari",
]


def product_categories(db, seller_id: int | None = None) -> list[str]:
    """Asosiy kategoriyalar + sotuvchilar qo'shganlari. Begonaning tasdiqlanmagan mahsuloti hisobga olinmaydi."""
    cond = m.Product.status == "active"
    if seller_id:
        cond = cond | (m.Product.seller_id == seller_id)
    out = list(PRODUCT_CATEGORIES)
    seen = {c.lower() for c in out}
    for c in sorted(x for x in db.scalars(select(m.Product.category).where(cond).distinct()) if x):
        if c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


SKIN_TYPES = ["Quruq", "Yog'li", "Aralash", "Sezgir", "Normal"]


def product_skin_types(db, seller_id: int) -> list[str]:
    """"Hammasi" + asosiy teri turlari + shu sotuvchi o'zi qo'shganlari."""
    out = ["Hammasi"] + SKIN_TYPES
    seen = {c.lower() for c in out}
    for row in db.scalars(select(m.Product.skin_types).where(m.Product.seller_id == seller_id).distinct()):
        for c in (row or "").split(","):
            c = c.strip()
            if c and c.lower() not in seen:
                seen.add(c.lower())
                out.append(c)
    return out
MAHALLALAR = ["Bo'ston", "Navro'z", "Markaz", "Guliston", "Yangiobod", "Mustaqillik"]
REGIONS = {
    "Surxondaryo viloyati": ["Denov", "Sariosiyo", "Sho'rchi", "Termiz", "Uzun"],
}
DISTRICT_REGION = {d: r for r, ds in REGIONS.items() for d in ds}
DEFAULT_DISTRICT = "Denov"
USERNAME_RE = re.compile(r"^[a-z0-9_.]{3,30}$")


def add_missing_columns(engine):
    """create_all mavjud jadvalga ustun qo'shmaydi — yangi ustunlarni shu yerda qo'shamiz."""
    from sqlalchemy import inspect, text
    have = {c["name"] for c in inspect(engine).get_columns("users")}
    new = {"region": "VARCHAR(60) DEFAULT ''", "district": "VARCHAR(60) DEFAULT ''",
           "username": "VARCHAR(40)", "password_hash": "VARCHAR(200) DEFAULT ''", "telegram_id": "BIGINT", "notify_tg": "BIGINT"}
    has_reminded = "reminded" in {c["name"] for c in inspect(engine).get_columns("bookings")}
    with engine.begin() as con:
        for name, ddl in new.items():
            if name not in have:
                con.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl}"))
        con.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"))
        con.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_telegram_id ON users (telegram_id)"))
        if not has_reminded:
            con.execute(text("ALTER TABLE bookings ADD COLUMN reminded BOOLEAN DEFAULT 0 NOT NULL"))


def hash_password(pw: str) -> str:
    import hashlib
    salt = os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"pbkdf2$200000${salt}${h}"


def verify_password(pw: str, stored: str) -> bool:
    import hashlib, hmac
    try:
        _, it, salt, h = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), int(it)).hex(), h)
WEEKDAYS = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]
MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
MONTHS_SHORT = ["Yan", "Fev", "Mar", "Apr", "May", "Iyn", "Iyl", "Avg", "Sen", "Okt", "Noy", "Dek"]


# ---------- formatlash ----------
def money(v):
    try:
        return f"{int(v):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def mln(v):
    v = int(v or 0)
    if v >= 1_000_000:
        s = f"{v / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return s + " mln"
    return money(v)


def dayname(d: date):
    return f"{d.day}-{MONTHS[d.month - 1]}"


def hm(t: time | None):
    return t.strftime("%H:%M") if t else ""


def parse_hm(s: str) -> time:
    h, mi = s.split(":")
    return time(int(h), int(mi))


def add_minutes(t: time, mins: int) -> time:
    dt = datetime.combine(date.today(), t) + timedelta(minutes=mins)
    return dt.time()


def duration_text(mins: int):
    h, mi = divmod(mins, 60)
    if h and mi:
        return f"{h} soat {mi} daq"
    return f"{h} soat" if h else f"{mi} daq"


def gen_code(n=6):
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=n))


# ---------- obuna ----------
def active_subscription(db: Session, user: m.User):
    return db.scalar(select(m.Subscription).where(
        m.Subscription.user_id == user.id, m.Subscription.expires_at > datetime.now()
    ).order_by(m.Subscription.expires_at.desc()))


def user_plan(db: Session, user: m.User) -> str:
    """'premium' / 'trial' / '' (obuna yo'q). Salonchi va sotuvchi ham mijoz bo'limidan foydalanadi."""
    if user.role not in (m.CLIENT, m.SALON_OWNER, m.SELLER):
        return ""
    s = active_subscription(db, user)
    return s.plan if s else ""


def has_premium(plan: str) -> bool:
    return plan in ("premium", "trial")


def extend_subscription(db: Session, user: m.User, plan: str, days: int, method="click"):
    s = active_subscription(db, user)
    now = datetime.now()
    if s and s.plan == plan:
        s.expires_at = max(s.expires_at, now) + timedelta(days=days)
    else:
        if s:
            s.expires_at = now
        s = m.Subscription(user_id=user.id, plan=plan, starts_at=now,
                           expires_at=now + timedelta(days=days), method=method)
        db.add(s)
    return s


# ---------- narx ----------
def member_pct(plan: str, salon: m.Salon, service: m.Service) -> int:
    base = min(salon.member_discount, service.member_discount)
    if has_premium(plan):
        return base
    return 0


def free_premium_used(db: Session, user: m.User) -> bool:
    start = date.today().replace(day=1)
    return bool(db.scalar(select(func.count(m.Booking.id)).where(
        m.Booking.client_id == user.id, m.Booking.is_free_premium == True,  # noqa: E712
        m.Booking.day >= start, m.Booking.status.notin_(["cancelled", "rejected"]))))


def promo_for(db: Session, salon_id: int, master_id: int, service_id: int, day: date, start: time):
    q = select(m.Promotion).where(m.Promotion.salon_id == salon_id, m.Promotion.active == True,  # noqa
                                  m.Promotion.kind == "free_slot", m.Promotion.day == day)
    for p in db.scalars(q):
        if p.master_id and p.master_id != master_id:
            continue
        if p.service_id and p.service_id != service_id:
            continue
        if p.start and p.end and not (p.start <= start < p.end):
            continue
        return p
    return None


def price_quote(db: Session, user: m.User, service: m.Service, master_id: int, day: date, start: time,
                use_bonus: bool):
    plan = user_plan(db, user)
    salon = service.salon
    pct = member_pct(plan, salon, service)
    promo = promo_for(db, salon.id, master_id, service.id, day, start)
    if promo and promo.pct > pct:
        pct = promo.pct
    free = service.free_for_premium and has_premium(plan) and not free_premium_used(db, user)
    discount = service.price if free else round(service.price * pct / 100 / 1000) * 1000
    after = service.price - discount
    bonus = min(user.bonus, 5000, after) if use_bonus and not free else 0
    return dict(price=service.price, pct=pct, discount=discount, bonus=bonus, final=after - bonus,
                free=free, promo=promo, plan=plan)


# ---------- bo'sh vaqtlar ----------
# Salonchi — bitta odam: u o'zi usta. Ichkarida har salonda bitta "Master" yozuvi (salonchining
# ish profili) bor; ish vaqti salon profilidagi soatlardan olinadi, bandlik butun salon bo'yicha.
_HOURS_RE = re.compile(r"(\d{1,2})[:.](\d{2})\s*[-–—]\s*(\d{1,2})[:.](\d{2})")


def salon_hours(salon: m.Salon, d: date):
    """Shu kuni salon ish soati (start, end) yoki None — dam olish kuni."""
    wd = d.weekday()
    v = salon.open_sunday if wd == 6 else salon.open_saturday if wd == 5 else salon.open_weekday
    mt = _HOURS_RE.search(v or "")
    if not mt:
        return None
    a, b, c, e = (int(x) for x in mt.groups())
    if not (0 <= a < 24 and 0 <= c <= 24 and b < 60 and e < 60):
        return None
    start, end = time(a, b), (time(23, 59) if c == 24 else time(c, e))
    return (start, end) if start < end else None


def salon_master(db: Session, salon: m.Salon) -> m.Master:
    """Salonchining yagona ish profili (yo'q bo'lsa yaratiladi)."""
    ms = sorted(salon.masters, key=lambda x: x.id)
    if ms:
        return ms[0]
    owner = db.get(m.User, salon.owner_id)
    mm = m.Master(salon_id=salon.id, name=owner.full_name if owner else salon.name, phone=owner.phone if owner else "")
    db.add(mm)
    db.commit()
    db.refresh(salon)
    return mm


def single_master_migrate(db: Session):
    """Har salonda faqat bitta ish profili qoldiradi; qolganlarining yozuvlari unga o'tkaziladi."""
    from sqlalchemy import update
    changed = False
    for s in db.scalars(select(m.Salon)).all():
        owner = db.get(m.User, s.owner_id)
        ms = sorted(s.masters, key=lambda x: x.id)
        if not ms:
            keep = m.Master(salon_id=s.id, name=owner.full_name if owner else s.name, phone=owner.phone if owner else "")
            db.add(keep)
            db.flush()
            changed = True
        else:
            keep = ms[0]
            others = [x.id for x in ms[1:]]
            if others:
                for model in (m.Booking, m.Review, m.Promotion, m.MasterWork):
                    db.execute(update(model).where(model.master_id.in_(others)).values(master_id=keep.id))
                for x in ms[1:]:
                    db.delete(x)
                changed = True
        if owner and (keep.name != owner.full_name or keep.phone != owner.phone):
            keep.name, keep.phone = owner.full_name, owner.phone
            changed = True
        for x in s.services:
            if x.master_ids:
                x.master_ids = ""
                changed = True
    if changed:
        db.commit()


def master_works_on(master: m.Master, d: date) -> bool:
    return (not master.on_vacation) and salon_hours(master.salon, d) is not None


def free_slots(db: Session, master: m.Master, d: date, duration: int, step=30):
    """Salonchining shu kundagi barcha vaqtlari: [(time, band_mi)]."""
    if not master_works_on(master, d):
        return []
    start, end = salon_hours(master.salon, d)
    busy = [(b.start, b.end) for b in db.scalars(select(m.Booking).where(
        m.Booking.salon_id == master.salon_id, m.Booking.day == d,
        m.Booking.status.in_(["pending", "confirmed", "arrived", "done"])))]
    now = datetime.now()
    out, t = [], start
    while add_minutes(t, duration) <= end and t < end:
        t_end = add_minutes(t, duration)
        clash = any(not (t_end <= bs or t >= be) for bs, be in busy)
        past = datetime.combine(d, t) <= now
        out.append((t, clash or past))
        t = add_minutes(t, step)
        if t <= start:  # yarim tundan o'tib ketsa
            break
    return out


booking_lock = threading.Lock()  # tekshirish va saqlash orasida boshqa yozuv kirib qolmasin (bitta worker)


def is_busy(db: Session, salon_id: int, d: date, start: time, end: time) -> bool:
    """Shu oraliqda salonda boshqa faol yozuv bormi."""
    return db.scalar(select(m.Booking.id).where(
        m.Booking.salon_id == salon_id, m.Booking.day == d, m.Booking.start < end, m.Booking.end > start,
        m.Booking.status.in_(["pending", "confirmed", "arrived", "done"])).limit(1)) is not None


def move_booking(db: Session, b: m.Booking, allowed: tuple, new: str) -> bool:
    """Holatni faqat ruxsat etilgan holatdan o'zgartiradi. Takroriy so'rovda False — bonus ikki marta yozilmaydi."""
    from sqlalchemy import update
    done = db.execute(update(m.Booking).where(m.Booking.id == b.id, m.Booking.status.in_(allowed))
                      .values(status=new).execution_options(synchronize_session=False)).rowcount == 1
    db.refresh(b)
    return done


# ---------- bonus ----------
def add_bonus(db: Session, user: m.User, amount: int, reason: str):
    if not amount:
        return
    user.bonus = max(0, user.bonus + amount)
    db.add(m.BonusTx(user_id=user.id, amount=amount, reason=reason))


def bonus_level(total_earned: int):
    levels = [(0, "Kumush", 5), (20000, "Oltin", 7), (60000, "Platina", 10)]
    cur = levels[0]
    nxt = None
    for i, lv in enumerate(levels):
        if total_earned >= lv[0]:
            cur = lv
            nxt = levels[i + 1] if i + 1 < len(levels) else None
    return cur, nxt


# ---------- xabarnomalar ----------
def notify(db: Session, user_id: int | None, text: str, button: tuple | None = None):
    """Ichki xabar + foydalanuvchi Telegramini ulagan bo'lsa, bot orqali ham."""
    if not user_id:
        return
    db.add(m.Notification(user_id=user_id, text=text[:300]))
    log.info("[XABAR -> %s]", user_id)  # matnda shaxsiy yozishma bo'lishi mumkin
    u = db.get(m.User, user_id)
    chat = u and (u.telegram_id or u.notify_tg)
    if chat and not u.is_blocked:
        tg.queue_message(db, chat, text, button)


def notify_admins(db: Session, text: str, about: m.User):
    """Adminlarga xabar; tugma shu foydalanuvchi bilan yozishmani ochadi."""
    button = ("Unga yozish", f"{settings.PUBLIC_URL.rstrip('/')}/admin/yozishmalar?u={about.id}")
    for aid in db.scalars(select(m.User.id).where(m.User.role == m.ADMIN)).all():
        notify(db, aid, text, button)


def notify_new_user(db: Session, u: m.User):
    notify_admins(db, f"Yangi foydalanuvchi: {u.full_name}\nTelefon: {pretty_phone(u.phone)}\n"
                      f"Tuman: {u.district or '—'}\nTelegram: {'ulangan' if u.telegram_id else 'ulanmagan'}", u)


def admin_write(db: Session, u: m.User, text: str):
    """Admin xabari: saytdagi Xabarlarga va (ulangan bo'lsa) botga."""
    msg = m.AdminMessage(user_id=u.id, text=text, tg_status="wait" if u.telegram_id else "")
    db.add(msg)
    db.add(m.Notification(user_id=u.id, text=f"Admin: {text}"[:300]))
    db.flush()
    if u.telegram_id:
        tg.queue_message(db, u.telegram_id, f"💬 Azima admini:\n\n{text}\n\nJavobingizni shu yerga yozing.", msg_id=msg.id)
    return msg


def create_client(db: Session, u: m.User, ref: str = ""):
    """Yangi mijoz: sinov obunasi va taklif kodi bonusi."""
    db.add(u)
    db.flush()
    extend_subscription(db, u, "trial", settings.TRIAL_DAYS)
    inviter = db.scalar(select(m.User).where(m.User.referral_code == ref)) if ref else None
    if inviter and inviter.id != u.id:
        u.referred_by_id = inviter.id
        add_bonus(db, u, REFERRAL_BONUS, f"Taklif kodi · {inviter.first_name}")
        add_bonus(db, inviter, REFERRAL_BONUS, f"Dugona taklifi · {u.first_name}")
        extend_subscription(db, inviter, "premium", 7)
        notify(db, inviter.id, f"{u.first_name} sizning kodingiz bilan qo'shildi: +5 000 bonus")


# ---------- urinishlar cheklovi ----------
FAIL_WINDOW = 15 * 60
FAIL_LIMIT, FAIL_LIMIT_IP = 5, 50  # bitta mobil IP ortida ko'p mijoz bo'lishi mumkin
TOO_MANY = "Juda ko'p noto'g'ri urinish. 15 daqiqadan keyin qayta urinib ko'ring."
_fails: dict = {}
_fails_lock = threading.Lock()


def _recent(key, now):
    rows = [t for t in _fails.get(key, []) if now - t < FAIL_WINDOW]
    if rows:
        _fails[key] = rows
    else:
        _fails.pop(key, None)
    return rows


def too_many_fails(ip: str, login: str) -> bool:
    now = _clock.monotonic()
    with _fails_lock:
        return len(_recent((ip, login), now)) >= FAIL_LIMIT or len(_recent((ip, None), now)) >= FAIL_LIMIT_IP


def add_fail(ip: str, login: str):
    now = _clock.monotonic()
    with _fails_lock:
        if len(_fails) > 10000:  # xotira cheksiz o'smasin
            for k in list(_fails):
                _recent(k, now)
        for key in ((ip, login), (ip, None)):
            _fails.setdefault(key, []).append(now)


def clear_fails(ip: str, login: str):
    with _fails_lock:
        _fails.pop((ip, login), None)


# ---------- SMS (sinov rejimi) ----------
def send_sms_code(db: Session, phone: str) -> str:
    code = settings.TEST_SMS_CODE if settings.SMS_MODE == "test" else f"{secrets.randbelow(10000):04d}"
    db.add(m.SmsCode(phone=phone, code=code))
    db.commit()
    if settings.SMS_MODE == "test":
        log.warning("[SMS SINOV] %s raqamiga kod: %s", phone, code)
    else:
        _send_sms(phone, f"Azima tasdiqlash kodi: {code}")
    return code


def _send_sms(phone: str, text: str):
    import httpx
    digits = "".join(ch for ch in phone if ch.isdigit())
    try:
        resp = httpx.post(
            "https://smsplatform.uz/api/v1/messages/user/send/",
            json={"phone": digits, "text": text},
            headers={"Authorization": f"Token {settings.SMS_TOKEN}"},
            timeout=10,
        )
        if resp.status_code == 200:
            log.info("[SMS] %s ga yuborildi", phone)
        else:
            log.error("[SMS] Xatolik %s: %s", resp.status_code, resp.text[:200])
    except Exception as e:
        log.error("[SMS] Yuborib bo'lmadi: %s", e)


def check_sms_code(db: Session, phone: str, code: str) -> bool:
    row = db.scalar(select(m.SmsCode).where(m.SmsCode.phone == phone, m.SmsCode.used == False)  # noqa
                    .order_by(m.SmsCode.id.desc()))
    if not row or row.code != code.strip():
        return False
    if datetime.now() - row.created_at > timedelta(minutes=10):
        return False
    row.used = True
    db.commit()
    return True


def normalize_phone(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 9:
        digits = "998" + digits
    return "+" + digits if digits else ""


def pretty_phone(p: str) -> str:
    d = "".join(ch for ch in p if ch.isdigit())
    if len(d) == 12:
        return f"+{d[:3]} {d[3:5]} {d[5:8]} {d[8:10]} {d[10:]}"
    return p


# ---------- fayllar ----------
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "uploads")
ALLOWED = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf"}


async def save_upload(file) -> str:
    """Yuklangan faylni saqlaydi va /static/uploads/... yo'lini qaytaradi."""
    if not file or not getattr(file, "filename", ""):
        return ""
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED:
        return ""
    data = await file.read()
    if not data or len(data) > 8 * 1024 * 1024:
        return ""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = uuid.uuid4().hex + ext
    with open(os.path.join(UPLOAD_DIR, name), "wb") as f:
        f.write(data)
    return "/static/uploads/" + name


# ---------- admin va rollar ----------
def ensure_admin(db: Session):
    """Admin login va paroli .env (ADMIN_USERNAME / ADMIN_PASSWORD) bilan bir xil bo'lib turadi."""
    un = settings.ADMIN_USERNAME.strip().lower()
    admin = db.scalar(select(m.User).where(m.User.role == m.ADMIN).order_by(m.User.id))
    if not admin:
        admin = m.User(phone="+998900000000", role=m.ADMIN, first_name="Admin", referral_code=gen_code(6))
        db.add(admin)
        db.flush()
    other = db.scalar(select(m.User).where(m.User.username == un, m.User.id != admin.id))
    if other:
        other.username = None
        db.flush()
    admin.username = un
    if not verify_password(settings.ADMIN_PASSWORD, admin.password_hash or ""):
        admin.password_hash = hash_password(settings.ADMIN_PASSWORD)
    if not settings.ADMIN_PASSWORD_SET:
        log.warning("Vaqtinchalik admin paroli (%s): %s — doimiysini .env da ADMIN_PASSWORD ga yozing", un, settings.ADMIN_PASSWORD)
    db.commit()


DEMO_LOGINS = {"client": "mijoz", "salon": "salonchi", "seller": "dokonchi"}
DEMO_PASSWORD = "demo1234"


def ensure_demo_logins(db: Session):
    """Demo hisoblarning login va parolini o'rnatadi (SMS test rejimi)."""
    for role, uname in DEMO_LOGINS.items():
        u = db.scalar(select(m.User).where(m.User.role == role).order_by(m.User.id))
        if not u:
            continue
        if u.username != uname:
            other = db.scalar(select(m.User).where(m.User.username == uname, m.User.id != u.id))
            if other:
                other.username = None
                db.flush()
            u.username = uname
        if not verify_password(DEMO_PASSWORD, u.password_hash or ""):
            u.password_hash = hash_password(DEMO_PASSWORD)
    db.commit()


def set_user_role(db: Session, u: m.User, role: str, name: str = "") -> str:
    """Admin foydalanuvchiga rol beradi. Salonchi va sotuvchi mijoz bo'limidan ham foydalanaveradi."""
    name = " ".join(name.split())[:80]
    salon = db.scalar(select(m.Salon).where(m.Salon.owner_id == u.id).order_by(m.Salon.id))
    if role == m.SALON_OWNER:
        if salon:
            salon.status = "active"
            if name:
                salon.name = name
        else:
            salon = m.Salon(owner_id=u.id, name=name or f"{u.first_name} saloni", address="", mahalla=u.district or "",
                            phone=pretty_phone(u.phone), status="active", plan="business",
                            plan_paid_until=datetime.now() + timedelta(days=60))
            db.add(salon)
            db.flush()
        if not db.scalar(select(m.Master.id).where(m.Master.salon_id == salon.id)):
            db.add(m.Master(salon_id=salon.id, name=u.full_name, phone=u.phone))
        text = f"Sizga Salonchi roli berildi: «{salon.name}». Kirib, salon profilini to'ldiring."
    elif role == m.SELLER:
        u.shop_name = name or u.shop_name or f"{u.first_name} do'koni"
        text = f"Sizga Sotuvchi roli berildi: «{u.shop_name}». Endi mahsulot qo'shishingiz mumkin."
    else:
        role = m.CLIENT
        text = "Hisobingiz oddiy foydalanuvchi (mijoz) holatiga qaytarildi."
    if u.role == m.SALON_OWNER and role != m.SALON_OWNER and salon:
        salon.status = "blocked"
    if u.role == m.SELLER and role != m.SELLER:
        for p in db.scalars(select(m.Product).where(m.Product.seller_id == u.id, m.Product.status == "active")):
            p.status = "hidden"
    u.role = role
    notify(db, u.id, text)
    db.commit()
    return text
