"""Biznes qoidalari: obuna, narx/chegirma, bo'sh vaqtlar, bonus, xabarnoma, to'lov (sinov rejimi)."""
import json, logging, os, random, re, secrets, string, threading, time as _clock, uuid
from datetime import datetime, date, time, timedelta
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session
from . import live, models as m, tg
from .config import settings

log = logging.getLogger("azima")

PLAN_PRICES = {"premium": 45000}
PLAN_DAYS = 150  # 3 oy to'lov + 2 oy bonus = 5 oy
BONUS_PCT = 5  # mahsulotlardan (Premium'da 7)
SERVICE_CASHBACK = 3  # har bir salon xizmatidan mijozga qaytadi, %
REFERRAL_BONUS = 5000
REVIEW_BONUS = 500
SELLER_COMMISSION = 10
SHOP_KINDS = ["Kosmetika", "Parfyumeriya", "Soch mahsulotlari", "Tirnoq va manikyur", "Go'zallik jihozlari",
              "Sovg'alar", "Boshqa"]
CHAT_PER_DAY = 5  # Premium mijoz kosmetologga kuniga nechta xabar yozadi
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


MAX_CATEGORIES = 60


def clean_category(name) -> str:
    """Ortiqcha bo'shliqsiz, tutuq belgisi bir xil: qidiruv va solishtirish adashmasin."""
    return " ".join(re.sub("[\u2018\u2019\u02bb\u02bc`]", "'", str(name or "")).split())[:40].strip()


SKIN_TYPES = ["Quruq", "Yog'li", "Aralash", "Sezgir", "Normal"]  # teri testi mahsulotni shu nomlar bilan topadi
ALL_SKIN = "Hammasi"
SHOP_LISTS = {"cat": ("category", PRODUCT_CATEGORIES), "skin": ("skin_types", [ALL_SKIN] + SKIN_TYPES)}  # Product ustuni, tayyor ro'yxat


def _values(kind: str, raw: str) -> list[str]:
    """Teri turi bir nechta bo'lishi mumkin: "Quruq, Sezgir"."""
    return [x for x in ((c.strip() for c in raw.split(",")) if kind == "skin" else [raw]) if x]


def _shop_products(db, seller_id: int, *where):
    return db.scalars(select(m.Product).where(m.Product.seller_id == seller_id, *where)).all()


def shop_list_used(db, seller_id: int, kind: str) -> dict[str, int]:
    """Har birida nechta mahsulot bor."""
    out = {}
    for p in _shop_products(db, seller_id, m.Product.status != "deleted"):
        for v in _values(kind, getattr(p, SHOP_LISTS[kind][0]) or ""):
            out[v] = out.get(v, 0) + 1
    return out


def shop_list(db, seller_id: int, kind: str) -> list[str]:
    """Sotuvchining ro'yxati (o'zgartirmagan bo'lsa tayyor ro'yxat) + mahsulotlarida ishlatilganlari."""
    C = m.ShopCategory
    base = db.scalars(select(C.name).where(C.seller_id == seller_id, C.kind == kind).order_by(C.id)).all() or SHOP_LISTS[kind][1]
    out = {}
    for c in [*base, *sorted(shop_list_used(db, seller_id, kind))]:
        out.setdefault(c.lower(), c)
    return list(out.values())


def product_categories(db, seller_id: int) -> list[str]:
    return shop_list(db, seller_id, "cat")


def save_shop_list(db, seller_id: int, kind: str, names: list[str]):
    db.execute(delete(m.ShopCategory).where(m.ShopCategory.seller_id == seller_id, m.ShopCategory.kind == kind))
    db.add_all(m.ShopCategory(seller_id=seller_id, kind=kind, name=n) for n in names)


def add_to_shop_list(db, seller_id: int, kind: str, name: str) -> str:
    """Mahsulot formasida yozilgan yangi nom; ro'yxatda bori bo'lsa o'shani qaytaradi."""
    mine = shop_list(db, seller_id, kind)
    same = next((c for c in mine if c.lower() == name.lower()), "")
    if not same and len(mine) < MAX_CATEGORIES:
        save_shop_list(db, seller_id, kind, mine + [name])
    return same or name


def move_products(db, seller_id: int, kind: str, old: str, new: str):
    attr = SHOP_LISTS[kind][0]
    for p in _shop_products(db, seller_id):
        vals = _values(kind, getattr(p, attr) or "")
        if old in vals:
            setattr(p, attr, ", ".join(dict.fromkeys(new if v == old else v for v in vals)))


MAHALLALAR = ["Bo'ston", "Navro'z", "Markaz", "Guliston", "Yangiobod", "Mustaqillik"]
REGIONS = {
    "Surxondaryo viloyati": ["Denov", "Sariosiyo", "Sho'rchi", "Termiz", "Uzun"],
}
DISTRICT_REGION = {d: r for r, ds in REGIONS.items() for d in ds}
DEFAULT_DISTRICT = "Denov"
USERNAME_RE = re.compile(r"^[a-z0-9_.]{3,30}$")


def add_missing_columns(engine):
    """create_all mavjud jadvalga ustun qo'shmaydi — modelda bor, bazada yo'q ustunlarni shu yerda qo'shamiz."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as con:
        for table in m.Base.metadata.sorted_tables:
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"
                val = col.default.arg if col.default is not None and col.default.is_scalar else None
                if val is not None:
                    lit = ("'" + val.replace("'", "''") + "'") if isinstance(val, str) else str(val).upper() \
                        if engine.dialect.name != "sqlite" else str(int(val) if isinstance(val, bool) else val)
                    ddl += f" DEFAULT {lit}" + ("" if col.nullable else " NOT NULL")
                con.execute(text(ddl))
        if "winner_id" in {c["name"] for c in insp.get_columns("giveaways")}:  # eski, bitta g'olibli o'yinlar
            con.execute(text("INSERT INTO giveaway_winners (giveaway_id, user_id) SELECT id, winner_id FROM giveaways g WHERE winner_id IS NOT NULL "
                             "AND NOT EXISTS (SELECT 1 FROM giveaway_winners w WHERE w.giveaway_id = g.id)"))
        con.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"))
        con.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_telegram_id ON users (telegram_id)"))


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
    """"10:30" -> time. Noto'g'ri matn — 00:00 (ish vaqtiga tushmaydi, tekshiruvdan o'tmaydi)."""
    try:
        h, mi = s.split(":")[:2]
        return time(int(h), int(mi))
    except ValueError:
        return time(0, 0)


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


def sees_salon_phone(db: Session, user: m.User, salon: m.Salon) -> bool:
    """Salon raqami faqat Premium olganlarga (sinov davri kirmaydi) va salon egasining o'ziga."""
    return salon.owner_id == user.id or user_plan(db, user) == "premium"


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


def revoke_subscription(db: Session, user: m.User, reason: str) -> bool:
    """Admin obunani muddatidan oldin to'xtatadi; sababi yozib qo'yiladi va foydalanuvchiga boradi."""
    now, name = datetime.now(), ""
    for s in db.scalars(select(m.Subscription).where(m.Subscription.user_id == user.id, m.Subscription.expires_at > now)
                        .order_by(m.Subscription.expires_at)).all():
        name = "Bepul sinov muddatingiz" if s.plan == "trial" else "Premium obunangiz"
        s.revoked_days = (s.expires_at - now).days + 1
        s.expires_at = s.revoked_at = now
        s.revoke_reason, s.auto_renew = reason[:200], False
    if name:
        notify(db, user.id, f"{name} admin tomonidan to'xtatildi. Sababi: {reason[:200]}")
    return bool(name)


# ---------- narx ----------
def member_pct(plan: str, salon: m.Salon, service: m.Service) -> int:
    base = min(salon.member_discount, service.member_discount)
    if has_premium(plan):
        return base
    return 0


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
    # aksiya narxi faqat Premium olganlarga (sinov davri kirmaydi)
    promo = promo_for(db, salon.id, master_id, service.id, day, start) if plan == "premium" else None
    if promo and promo.pct > pct:
        pct = promo.pct
    discount = round(service.price * pct / 100 / 1000) * 1000
    after = service.price - discount
    bonus = min(user.bonus, 5000, after) if use_bonus else 0
    return dict(price=service.price, pct=pct, discount=discount, bonus=bonus, final=after - bonus,
                promo=promo, plan=plan)


# ---------- bo'sh vaqtlar ----------
# Salonchi — bitta odam: u o'zi usta. Ichkarida har salonda bitta "Master" yozuvi (salonchining
# ish profili) bor; ish vaqti salon profilidagi soatlardan olinadi, bandlik butun salon bo'yicha.
_HOURS_RE = re.compile(r"(\d{1,2})[:.](\d{2})\s*[-–—]\s*(\d{1,2})[:.](\d{2})")


def salon_hours(salon: m.Salon, d: date):
    """Shu kuni salon ish soati (start, end) yoki None — dam olish kuni."""
    if d.isoformat() in days_off(salon):
        return None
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


def parse_day(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw or "")
    except ValueError:
        return None


def to_int(raw, default: int = 0, lo: int = 0, hi: int = 1_000_000_000) -> int:
    """Formadagi son: "120 000" ham bo'ladi; xato bo'lsa — default."""
    try:
        return max(lo, min(hi, int("".join(str(raw).split()))))
    except (TypeError, ValueError):
        return default


# ---------- xarita ----------
NO_PLACE = (38.2667, 67.8981)  # Salon.lat/lng ning boshlang'ich qiymati: joy hali belgilanmagan


def place_of(x) -> list[float] | None:
    """[uzunlik, kenglik] yoki belgilanmagan bo'lsa None. x — salon, do'kon yoki qaytarilgan forma (dict)."""
    lat, lng = (x.get("lat"), x.get("lng")) if isinstance(x, dict) else (getattr(x, "lat", None), getattr(x, "lng", None))
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if (lat, lng) == NO_PLACE or not (36 < lat < 46 and 55 < lng < 74):  # O'zbekiston va atrofi
        return None
    return [lng, lat]


def set_place(x, f):
    """Formadagi belgini saqlaydi; forma xaritasiz bo'lsa tegmaydi, belgi olib tashlangan bo'lsa tozalaydi."""
    if "lat" not in f or "lng" not in f:
        return
    at = place_of({"lat": f.get("lat"), "lng": f.get("lng")})
    x.lng, x.lat = at or ((NO_PLACE[1], NO_PLACE[0]) if isinstance(x, m.Salon) else (None, None))


def map_places(db: Session) -> list[dict]:
    """Xaritadagi hamma narsa: faol va joyi belgilangan salonlar, do'konlar. Telefon raqami berilmaydi."""
    out = []
    for kind, model, url in (("salon", m.Salon, "/app/salon/{}"), ("shop", m.Shop, "/app/dokon?d={}")):
        for x in db.scalars(select(model).where(model.status == "active").order_by(model.name)):
            if at := place_of(x):
                out.append({"id": f"{kind}-{x.id}", "kind": kind, "name": x.name, "address": x.address, "at": at, "url": url.format(x.id)})
    return out


# ---------- salon, xizmat va do'kon ----------
def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(m.Setting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value):
    row = db.get(m.Setting, key)
    if row:
        row.value = str(value)
    else:
        db.add(m.Setting(key=key, value=str(value)))


def owner_salon(db: Session, user_id: int) -> m.Salon | None:
    return db.scalar(select(m.Salon).where(m.Salon.owner_id == user_id, m.Salon.status != "deleted").order_by(m.Salon.id))


def new_salon(db: Session, u: m.User, status: str, **kw) -> m.Salon:
    """Salon + egasining ish profili."""
    s = m.Salon(owner_id=u.id, status=status, phone=pretty_phone(u.phone), mahalla=u.district or DEFAULT_DISTRICT, **kw)
    db.add(s)
    db.flush()
    db.add(m.Master(salon_id=s.id, name=u.full_name, phone=u.phone))
    return s


def ensure_free_salons(db: Session):
    """Salonlar uchun hammasi bepul: eski "to'lov kutilmoqda" holatidagilar ochiladi."""
    for s in db.scalars(select(m.Salon).where(m.Salon.status == "unpaid")).all():
        s.status = "active"
    db.commit()


def days_off(s: m.Salon) -> set[str]:
    return set(filter(None, (s.days_off or "").split(",")))


def hours_problem(v: str) -> bool:
    """Ish vaqti maydoni noto'g'rimi (bo'sh — dam olish kuni, bu to'g'ri)."""
    mt = _HOURS_RE.fullmatch(v)
    if not v:
        return False
    if not mt:
        return True
    a, b, c, e = map(int, mt.groups())
    return not (a < 24 and c <= 24 and b < 60 and e < 60 and (a, b) < (c, e))


def delete_salon(db: Session, s: m.Salon, commit: bool = True):
    """Tarixi yo'q salon butunlay o'chadi; yozilishlari bor salon yashiriladi (mijozlar tarixi saqlanadi)."""
    from sqlalchemy import delete
    owner = db.get(m.User, s.owner_id)
    used = db.scalar(select(m.Booking.id).where(m.Booking.salon_id == s.id).limit(1)) \
        or db.scalar(select(m.Order.id).where(m.Order.pickup_salon_id == s.id).limit(1)) \
        or db.scalar(select(m.Complaint.id).where(m.Complaint.salon_id == s.id).limit(1))
    if used:
        for b in db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.day >= date.today(),
                                                    m.Booking.status.in_(["pending", "confirmed"]))).all():
            if move_booking(db, b, ("pending", "confirmed"), "cancelled") and b.client:
                if b.bonus_used:
                    add_bonus(db, b.client, b.bonus_used, "Bekor qilingan yozilish uchun qaytarildi")
                notify(db, b.client_id, f"{s.name} yopildi, {dayname(b.day)} {hm(b.start)} dagi yozilishingiz bekor qilindi")
        s.status = "deleted"
    else:
        ids = select(m.Master.id).where(m.Master.salon_id == s.id)
        db.execute(delete(m.MasterWork).where(m.MasterWork.master_id.in_(ids)).execution_options(synchronize_session=False))
        for model in (m.Promotion, m.SalonPhoto, m.Service, m.Master):
            db.execute(delete(model).where(model.salon_id == s.id).execution_options(synchronize_session=False))
        db.flush()
        db.execute(delete(m.Salon).where(m.Salon.id == s.id).execution_options(synchronize_session=False))
    if owner and owner.role == m.SALON_OWNER:
        owner.role = m.CLIENT
    if commit:
        db.commit()


def fill_service(x: m.Service, f) -> str:
    """Formadan xizmat maydonlarini to'ldiradi. Xato bo'lsa matnini qaytaradi."""
    name, cat, price = (f.get("name") or "").strip()[:120], (f.get("category") or "").strip(), to_int(f.get("price"))
    if not name or price <= 0:
        return "Xizmat nomi va narxini kiriting"
    if cat not in CATEGORIES and cat != x.category:
        return "Kategoriyani tanlang"
    x.name, x.category, x.price = name, cat, price
    x.duration = to_int(f.get("duration"), 60, 5, 600)
    x.member_discount = to_int(f.get("discount"), 0, 0, 50)
    return ""


def delete_service(db: Session, x: m.Service):
    used = db.scalar(select(m.Booking.id).where(m.Booking.service_id == x.id).limit(1)) \
        or db.scalar(select(m.Promotion.id).where(m.Promotion.service_id == x.id).limit(1))
    if used:
        x.active, x.archived = False, True
    else:
        db.delete(x)
    db.commit()


def ensure_shop(db: Session, u: m.User, name: str = "", kind: str = "") -> m.Shop:
    shop = db.scalar(select(m.Shop).where(m.Shop.owner_id == u.id))
    if not shop:
        shop = m.Shop(owner_id=u.id, name=name or u.shop_name or f"{u.first_name} do'koni", kind=kind or SHOP_KINDS[0],
                      phone=pretty_phone(u.phone), commission=SELLER_COMMISSION, cash_on=True, card_on=True, status="active")
        db.add(shop)
    elif name:
        shop.name = name
    u.shop_name = shop.name
    db.flush()
    return shop


async def fill_shop(shop: m.Shop, f):
    shop.name = (f.get("name") or "").strip()[:100] or shop.name
    if f.get("kind") in SHOP_KINDS:
        shop.kind = f.get("kind")
    shop.phone, shop.address = (f.get("phone") or "").strip()[:30], (f.get("address") or "").strip()[:200]
    shop.about = (f.get("about") or "").strip()[:2000]
    set_place(shop, f)
    shop.cash_on, shop.card_on = bool(f.get("cash_on")), bool(f.get("card_on"))
    shop.logo = (await save_upload(f.get("logo")) if getattr(f.get("logo"), "filename", "") else "") or shop.logo


def ensure_shops(db: Session):
    """Eski sotuvchilarga do'kon yozuvi."""
    for u in db.scalars(select(m.User).where(m.User.role == m.SELLER, m.User.id.not_in(select(m.Shop.owner_id)))).all():
        ensure_shop(db, u)
    db.commit()


def shop_products():
    """Mijozga ko'rinadigan mahsulotlar: tasdiqlangan va do'koni faol."""
    return select(m.Product).join(m.Shop, m.Shop.owner_id == m.Product.seller_id).where(
        m.Product.status == "active", m.Shop.status == "active")


def product_visible(p: m.Product | None) -> bool:
    return bool(p and p.status == "active" and p.seller.shop and p.seller.shop.status == "active")


def move_order(db: Session, o: m.Order, allowed: tuple, new: str) -> bool:
    from sqlalchemy import update
    done = db.execute(update(m.Order).where(m.Order.id == o.id, m.Order.status.in_(allowed))
                      .values(status=new).execution_options(synchronize_session=False)).rowcount == 1
    db.refresh(o)
    return done


def cancel_order(db: Session, o: m.Order, allowed: tuple) -> bool:
    if not move_order(db, o, allowed, "cancelled"):
        return False
    for it in o.items:
        it.product.stock += it.qty
    if o.bonus_used:
        add_bonus(db, o.client, o.bonus_used, f"Buyurtma #{o.id} bekor qilindi")
    return True


def notify_order(db: Session, o: m.Order):
    """Sotuvchiga yangi buyurtma. Mijozning raqami va manzili xabarda emas, sahifada: buyurtma yopilsa xabarda qolib ketmasin."""
    items = "\n".join(f"• {it.product.name} × {it.qty}" for it in o.items)
    how = "naqd" if o.method == "naqd" else "kartadan to'langan"
    notify(db, o.seller_id, f"🛍 Yangi buyurtma #{o.id}\n{items}\nJami: {money(o.total)} so'm, {how}\n"
                            f"Mijozga qo'ng'iroq qilib, buyurtmani tasdiqlang.", _chat_button("/sotuvchi", "Buyurtmani ochish"))


def order_sales(o: m.Order) -> int:
    """Do'kon savdosi: yetkazib berish haqisiz, bonus bilan yopilgan qismi ham sotuvga kiradi."""
    return o.total - o.delivery_fee + o.bonus_used


def close_order(o: m.Order):
    """Yetkazilganda komissiya qotadi: keyin shart o'zgarsa ham eski savdo hisobi o'zgarmaydi."""
    shop = o.seller.shop
    pct = shop.commission if shop and shop.billing != "monthly" else 0
    o.fee, o.done_at = round(order_sales(o) * pct / 100), datetime.now()


def fill_old_fees(db: Session):
    """Komissiya qotirilmagan eski yetkazilgan buyurtmalar."""
    for o in db.scalars(select(m.Order).where(m.Order.status == "delivered", m.Order.fee.is_(None))).all():
        pct = o.seller.shop.commission if o.seller.shop else SELLER_COMMISSION
        o.fee, o.done_at = round(order_sales(o) * pct / 100), o.done_at or o.created_at
    db.commit()


def shop_terms(shop: m.Shop) -> str:
    return f"Oyiga {money(shop.monthly_fee)} so'm" if shop.billing == "monthly" else f"Savdodan {shop.commission}% komissiya"


def terms_problem(f) -> str:
    if f.get("billing") == "monthly" and to_int(f.get("monthly_fee")) <= 0:
        return "Oylik to'lov summasini kiriting"
    return ""


def set_terms(db: Session, shop: m.Shop, f):
    """Komissiya yoki oylik. Oylikka o'tganda birinchi to'lov shu kuni yoziladi, to'langan oy ikkinchi marta yozilmaydi."""
    shop.commission = to_int(f.get("commission"), shop.commission, 0, 50)
    shop.monthly_fee = to_int(f.get("monthly_fee"), shop.monthly_fee, 0, 1_000_000_000)
    if f.get("billing") in ("commission", "monthly"):
        if f.get("billing") == "monthly" and shop.billing != "monthly":
            shop.monthly_next = max(shop.monthly_next or date.today(), date.today())
        shop.billing = f.get("billing")
    db.flush()
    charge_monthly(db, shop)


def next_month(d: date) -> date:
    """Keyingi oyning shu kuni; 29-31-sanalar uchun undan keyingi oyning 1-kuni."""
    y, mon = d.year + d.month // 12, d.month % 12 + 1
    return date(y, mon, d.day) if d.day <= 28 else date(y + mon // 12, mon % 12 + 1, 1)


def charge_monthly(db: Session, shop: m.Shop | None = None, today: date | None = None) -> int:
    """Muddati kelgan oylik to'lovlarni daftarga yozadi. Yopilgan do'konga yozilmaydi."""
    from sqlalchemy import update
    today, n = today or date.today(), 0
    q = select(m.Shop).where(m.Shop.billing == "monthly", m.Shop.status == "active", m.Shop.monthly_fee > 0,
                             m.Shop.monthly_next <= today)
    for sh in db.scalars(q.where(m.Shop.id == shop.id) if shop else q).all():
        while sh.monthly_next <= today:
            start, end = sh.monthly_next, next_month(sh.monthly_next)
            # sana bazada shartli suriladi: bir oy ikki marta yozilmaydi
            mine = db.execute(update(m.Shop).where(m.Shop.id == sh.id, m.Shop.monthly_next == start).values(monthly_next=end)
                              .execution_options(synchronize_session=False)).rowcount == 1
            db.refresh(sh, ["monthly_next"])
            if not mine:
                break
            period = f"{start:%d.%m.%Y} – {end - timedelta(days=1):%d.%m.%Y}"
            db.add(m.ShopEntry(shop_id=sh.id, kind="monthly", amount=sh.monthly_fee, note=period,
                               created_at=datetime.combine(start, time.min)))
            notify(db, sh.owner_id, f"Oylik to'lov yozildi: {money(sh.monthly_fee)} so'm ({period})")
            n += 1
    db.commit()
    return n


def shop_money(orders) -> dict:
    """Yetkazilgan buyurtmalar: qancha savdo, qanchasi karta, qanchasi naqd, komissiya."""
    card, cash = [o for o in orders if o.method != "naqd"], [o for o in orders if o.method == "naqd"]
    return dict(n=len(orders), gross=sum(map(order_sales, orders)), card=sum(o.total for o in card), cash=sum(o.total for o in cash),
                n_card=len(card), n_cash=len(cash), commission=sum(o.fee or 0 for o in orders),
                bonus=sum(o.bonus_used for o in orders), delivery=sum(o.delivery_fee for o in orders))


def shop_balance(db: Session, shop: m.Shop) -> int:
    """Barcha vaqt uchun qoldiq. Musbat: platforma do'konga beradi, manfiy: do'kon platformaga to'laydi.
    Karta puli platformada, naqd pul do'konda turadi; bonus bilan yopilgan qismini platforma qoplaydi."""
    from sqlalchemy import case
    sold = db.scalar(select(func.sum(case((m.Order.method != "naqd", m.Order.total), else_=0) + m.Order.bonus_used
                                     - func.coalesce(m.Order.fee, 0)))
                     .where(m.Order.seller_id == shop.owner_id, m.Order.status == "delivered")) or 0
    moved = db.scalar(select(func.sum(case((m.ShopEntry.kind == "income", m.ShopEntry.amount), else_=-m.ShopEntry.amount)))
                      .where(m.ShopEntry.shop_id == shop.id, m.ShopEntry.void == False)) or 0  # noqa: E712
    return sold + moved


def shop_report(db: Session, shop: m.Shop, start: datetime | None = None, end: datetime | None = None) -> dict:
    """Tanlangan davr savdosi va daftari; qoldiq har doim barcha vaqt uchun."""
    oq = select(m.Order).where(m.Order.seller_id == shop.owner_id, m.Order.status == "delivered")
    eq = select(m.ShopEntry).where(m.ShopEntry.shop_id == shop.id)
    if start:
        oq = oq.where(m.Order.done_at >= start, m.Order.done_at < end)
        eq = eq.where(m.ShopEntry.created_at >= start, m.ShopEntry.created_at < end)
    orders = db.scalars(oq.order_by(m.Order.done_at.desc(), m.Order.id.desc())).all()
    entries = db.scalars(eq.order_by(m.ShopEntry.created_at.desc(), m.ShopEntry.id.desc())).all()
    total = lambda kind: sum(e.amount for e in entries if e.kind == kind and not e.void)
    mo = shop_money(orders)
    mo.update(orders=orders, entries=entries, monthly=total("monthly"), payout=total("payout"), income=total("income"),
              balance=shop_balance(db, shop))
    mo["platform"] = mo["commission"] + mo["monthly"]
    return mo


def month_period(key: str) -> dict:
    """?oy=2026-12 yoki ?oy=hammasi. Noto'g'ri qiymat: shu oy."""
    if key == "hammasi":
        return dict(key=key, label="Barcha vaqt", start=None, end=None, prev=None, next=None)
    now = date.today().replace(day=1)
    try:
        cur = datetime.strptime(key, "%Y-%m").date()
        cur = cur if date(2000, 1, 1) <= cur <= now else now
    except ValueError:
        cur = now
    after = next_month(cur)
    return dict(key=f"{cur:%Y-%m}", label=f"{MONTHS[cur.month - 1].capitalize()} {cur.year}",
                start=datetime.combine(cur, time.min), end=datetime.combine(after, time.min),
                prev=f"{cur - timedelta(days=1):%Y-%m}", next=f"{after:%Y-%m}" if after <= now else None)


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
def notify(db: Session, user_id: int | None, text: str, button: tuple | None = None, image: str = ""):
    """Ichki xabar + foydalanuvchi Telegramini ulagan bo'lsa, bot orqali ham."""
    if not user_id:
        return
    db.add(m.Notification(user_id=user_id, text=text[:1000], image=image))
    live.poke(db, user_id)
    log.info("[XABAR -> %s]", user_id)  # matnda shaxsiy yozishma bo'lishi mumkin
    u = db.get(m.User, user_id)
    chat = u and (u.telegram_id or u.notify_tg)
    if chat and not u.is_blocked:
        tg.queue_message(db, chat, text, button, photo=image)


def can_admin(u: m.User) -> bool:
    """Asosiy admin yoki undan huquq olgan foydalanuvchi."""
    return u.role == m.ADMIN or u.is_admin


def admin_ids(db: Session) -> list[int]:
    return db.scalars(select(m.User.id).where(or_(m.User.role == m.ADMIN, m.User.is_admin == True),  # noqa: E712
                                              m.User.is_blocked == False)).all()  # noqa: E712


def audiences(db: Session) -> dict:
    """E'lon kimlarga: kalit -> (nomi, sharti). Bloklangan va texnik hisoblar hech qachon kirmaydi."""
    U, now = m.User, datetime.now()
    live_subs = select(m.Subscription.user_id).where(m.Subscription.starts_at <= now, m.Subscription.expires_at > now)
    paid = live_subs.where(m.Subscription.plan != "trial")
    base = U.role.in_([m.CLIENT, m.SALON_OWNER, m.SELLER]) & (U.is_blocked == False)  # noqa: E712
    return {"hamma": ("Hammaga", base), "mijoz": ("Mijozlarga", base & (U.role == m.CLIENT)),
            "premium": ("Premium a'zolarga", base & U.id.in_(paid)), "obunasiz": ("Premiumi yo'q mijozlarga", base & (U.role == m.CLIENT) & U.id.not_in(paid)),
            "salon": ("Salon egalariga", base & (U.role == m.SALON_OWNER)), "dokon": ("Do'kon egalariga", base & (U.role == m.SELLER)),
            "tanlangan": ("Tanlanganlarga", base)}


def send_broadcast(db: Session, b: m.Broadcast, ids: list[int]) -> int:
    where = audiences(db)[b.audience][1]
    if b.audience == "tanlangan":
        where &= m.User.id.in_(ids)
    people = db.scalars(select(m.User).where(where)).all()
    if not people:
        return 0
    b.recipients, b.with_tg = len(people), sum(1 for u in people if u.telegram_id or u.notify_tg)
    db.add(b)
    db.flush()
    for u in people:
        db.add(m.Notification(user_id=u.id, title=b.title, text=b.text, image=b.image, broadcast_id=b.id))
        live.poke(db, u.id)
        if u.telegram_id or u.notify_tg:
            tg.queue_message(db, u.telegram_id or u.notify_tg, f"📢 {b.title}\n\n{b.text}", photo=b.image)
    return b.recipients


def notify_admins(db: Session, text: str, about: m.User):
    """Adminlarga xabar; tugma shu foydalanuvchi bilan yozishmani ochadi."""
    button = ("Unga yozish", f"{settings.PUBLIC_URL.rstrip('/')}/admin/yozishmalar?u={about.id}")
    for aid in admin_ids(db):
        if aid != about.id:
            notify(db, aid, text, button)


def notify_new_user(db: Session, u: m.User):
    notify_admins(db, f"Yangi foydalanuvchi: {u.full_name}\nTelefon: {pretty_phone(u.phone)}\n"
                      f"Tuman: {u.district or '—'}\nTelegram: {'ulangan' if u.telegram_id else 'ulanmagan'}", u)


def admin_write(db: Session, u: m.User, text: str):
    """Admin xabari: saytdagi Xabarlarga va (ulangan bo'lsa) botga."""
    msg = m.AdminMessage(user_id=u.id, text=text, tg_status="wait" if u.telegram_id else "")
    db.add(msg)
    db.add(m.Notification(user_id=u.id, text=f"Admin: {text}"[:300]))
    live.poke(db, u.id, *admin_ids(db))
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


# ---------- Premium imtiyozlari: aksiyalar va sovg'a o'yini ----------
MAX_PROMO_PCT = 80


def premium_clients(db: Session) -> list[m.User]:
    """Pulli Premium'i faol mijozlar (sinov davri kirmaydi)."""
    now = datetime.now()
    return db.scalars(select(m.User).where(
        m.User.role == m.CLIENT, m.User.is_blocked == False, m.User.id.in_(  # noqa: E712
            select(m.Subscription.user_id).where(m.Subscription.plan == "premium", m.Subscription.starts_at <= now,
                                                 m.Subscription.expires_at > now)))).all()


def promo_audience(db: Session) -> list[m.User]:
    """Aksiya xabarini oladiganlar: faqat Premium a'zolar."""
    return [u for u in premium_clients(db) if u.notify_promos]


def announce_promo(db: Session, p: m.Promotion) -> int:
    people = promo_audience(db)
    when = f", {dayname(p.day)} {hm(p.start)}–{hm(p.end)}" if p.start else ""
    for u in people:
        notify(db, u.id, f"👑 Faqat Premium a'zolarga: {p.salon.name}, {p.title}{when}")
    return len(people)


GIFT_IMG = "/static/img/premium/sovga.jpg"  # o'yinga rasm qo'yilmagan bo'lsa


def masked_phone(p: str) -> str:
    """+998901234567 -> +998 90 *** ** 67. Boshqalarga raqam to'liq ko'rinmaydi."""
    return f"{p[:4]} {p[4:6]} *** ** {p[-2:]}" if len(p) == 13 else "***"


def open_giveaways(db: Session) -> list[m.Giveaway]:
    return db.scalars(select(m.Giveaway).where(m.Giveaway.status == "open")
                      .order_by(m.Giveaway.draw_on, m.Giveaway.draw_time, m.Giveaway.id)).all()


def announce_giveaway(db: Session, g: m.Giveaway) -> int:
    """Yangi o'yin haqida hamma mijozga xabar (qatnashadiganlar faqat Premium a'zolar)."""
    people = db.scalars(select(m.User).where(m.User.role == m.CLIENT, m.User.is_blocked == False)).all()  # noqa: E712
    text = (f"🎁 {g.prize}\n{g.message}\n\nO'yin: {dayname(g.draw_on)}, soat {g.draw_time}. {g.places} kishi yutadi. "
            "Faqat Premium a'zolar qatnashadi.")
    for u in people:
        notify(db, u.id, text, image=g.photo or GIFT_IMG)
    return len(people)


def draw_giveaway(db: Session, g: m.Giveaway) -> list[m.User]:
    """G'oliblar Premium a'zolar orasidan tasodifiy; bir o'yinda bir marta aniqlanadi."""
    from sqlalchemy import update
    people = premium_clients(db)
    if not people or g.draw_at > datetime.now():
        return []
    won = secrets.SystemRandom().sample(people, min(g.places, len(people)))
    if db.execute(update(m.Giveaway).where(m.Giveaway.id == g.id, m.Giveaway.status == "open").values(
            status="done", entrants=len(people), drawn_at=datetime.now())
            .execution_options(synchronize_session=False)).rowcount != 1:
        return []
    ids = {u.id for u in won}
    db.add_all(m.GiveawayWinner(giveaway_id=g.id, user_id=i) for i in ids)
    names = ", ".join(f"{u.first_name} ({masked_phone(u.phone)})" for u in won[:10]) + (f" va yana {len(won) - 10} kishi" if len(won) > 10 else "")
    for u in people:
        notify(db, u.id, f"🎉 Tabriklaymiz! Siz «{g.prize}» yutdingiz. Admin siz bilan bog'lanadi." if u.id in ids
               else f"«{g.prize}» o'yini yakunlandi. Yutganlar: {names}. Keyingi o'yinda ham qatnashasiz!", image=g.photo or GIFT_IMG)
    head = f"«{g.prize}» o'yini o'ynaldi, {len(people)} kishi qatnashdi. Yutganlar:\n"
    _tell_admins(db, head + "\n".join(f"{u.full_name}, {masked_phone(u.phone)}" for u in won),
                 head + "\n".join(f"{u.full_name}, {pretty_phone(u.phone)}" for u in won))
    db.commit()
    db.refresh(g)
    return won


def _tell_admins(db: Session, text: str, main: str = ""):
    """main: faqat asosiy adminga boradigan to'liq matn (raqamlar bilan)."""
    button = ("O'yinlarni ochish", f"{settings.PUBLIC_URL.rstrip('/')}/admin/sovga")
    for aid in admin_ids(db):
        notify(db, aid, main if main and db.get(m.User, aid).role == m.ADMIN else text, button)


def run_giveaways(db: Session) -> int:
    """Vaqti kelgan o'yinlarni o'ynaydi (tg.py har 2 daqiqada chaqiradi). Qatnashchi yo'q bo'lsa adminga bir marta aytadi."""
    n = 0
    for g in open_giveaways(db):
        if g.warned or g.draw_at > datetime.now():
            continue
        if draw_giveaway(db, g):
            n += 1
        elif g.status == "open":
            g.warned = True
            _tell_admins(db, f"«{g.prize}» o'yini o'ynalmadi: Premium a'zo yo'q. A'zo bo'lgach o'zingiz o'ynating yoki bekor qiling.")
            db.commit()
    return n


def premium_ads(db: Session, user: m.User) -> dict | None:
    """Bosh sahifadagi slayder. Premium a'zoga faqat e'lon qilingan o'yinlar ko'rinadi."""
    games = [g for g in open_giveaways(db) if g.draw_on >= date.today()]
    member = user_plan(db, user) == "premium"
    if member and (not games or user.role != m.CLIENT):
        return None
    last = db.scalar(select(m.Giveaway).where(m.Giveaway.status == "done").order_by(m.Giveaway.drawn_at.desc()))
    names = [u.first_name for u in last.winners] if last else []
    return dict(games=games, member=member, cashback=SERVICE_CASHBACK, today=date.today(),
                winners=", ".join(names[:3]) + (f" va yana {len(names) - 3} kishi" if len(names) > 3 else ""))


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


# ---------- kosmetolog chati ----------
def cosmetologists(db: Session) -> list[m.User]:
    return db.scalars(select(m.User).where(m.User.is_cosmet == True, m.User.is_blocked == False)  # noqa: E712
                      .order_by(m.User.first_name)).all()


def cosmetologist_of(db: Session, client: m.User) -> m.User | None:
    c = db.get(m.User, client.cosmet_id) if client.cosmet_id else None
    return c if c and c.is_cosmet and not c.is_blocked else None


def chat_left(db: Session, user: m.User, plan: str) -> int:
    """Bugun yana nechta xabar yozish mumkin; har kuni yarim tunda yangilanadi."""
    if not has_premium(plan):
        return 0
    used = db.scalar(select(func.count(m.ChatMessage.id)).where(
        m.ChatMessage.client_id == user.id, m.ChatMessage.from_client == True, m.ChatMessage.paid_extra == False,  # noqa: E712
        m.ChatMessage.created_at >= datetime.combine(date.today(), time.min))) or 0
    return max(0, CHAT_PER_DAY - used)


def chat_authors(db: Session, msgs) -> dict[int, str]:
    ids = {x.author_id for x in msgs if x.author_id}
    return {u.id: "Azima admini" if u.role == m.ADMIN else u.full_name
            for u in db.scalars(select(m.User).where(m.User.id.in_(ids)))} if ids else {}


def waiting_questions(db: Session, cosmet_id: int) -> int:
    """Kosmetologga ulangan, oxirgi xabari javobsiz qolgan mijozlar soni."""
    last = select(func.max(m.ChatMessage.id)).group_by(m.ChatMessage.client_id)
    return db.scalar(select(func.count(m.ChatMessage.id)).join(m.User, m.User.id == m.ChatMessage.client_id).where(
        m.User.cosmet_id == cosmet_id, m.ChatMessage.id.in_(last), m.ChatMessage.from_client == True)) or 0  # noqa: E712


def _chat_button(path: str, text: str = "Suhbatni ochish") -> dict:
    """Sahifa Telegram ichida ochiladi, hisobga o'zi kiradi."""
    return {"inline_keyboard": [[{"text": text, "web_app": {"url": settings.PUBLIC_URL.rstrip("/") + path}}]]}


def _poke_chat(db: Session, client: m.User):
    live.poke(db, client.id, client.cosmet_id, *admin_ids(db))


def client_question(db: Session, client: m.User, text: str, image: str = ""):
    """Savol ulangan kosmetologga, u bo'lmasa hamma adminga xabar qilinadi."""
    db.add(m.ChatMessage(client_id=client.id, from_client=True, text=text, image=image))
    _poke_chat(db, client)
    note = f"{client.full_name} kosmetologga yozdi:\n{text[:700] or '[rasm]'}"
    cosmet = cosmetologist_of(db, client)
    if cosmet:
        return notify(db, cosmet.id, note, _chat_button(f"/kosmetolog?c={client.id}"))
    for aid in admin_ids(db):
        if aid != client.id:
            notify(db, aid, note, ("Suhbatni ochish", f"{settings.PUBLIC_URL.rstrip('/')}/admin/kosmetolog?c={client.id}"))


def chat_reply(db: Session, client: m.User, author: m.User, text: str, product_id: int = 0):
    text, product = text.strip()[:3500], db.get(m.Product, product_id) if product_id else None
    if not text and not product:
        return
    db.add(m.ChatMessage(client_id=client.id, from_client=False, text=text, product_id=product and product.id, author_id=author.id))
    _poke_chat(db, client)
    notify(db, client.id, f"Kosmetolog savolingizga javob berdi:\n{text[:700] or product.name}", _chat_button("/app/kosmetolog"))


def assign_cosmetologist(db: Session, client: m.User, cosmet: m.User | None):
    _poke_chat(db, client)  # avvalgi kosmetolog ro'yxatidan ham shu zahoti chiqadi
    client.cosmet_id = cosmet.id if cosmet else None
    if cosmet:
        last = db.scalar(select(m.ChatMessage).where(m.ChatMessage.client_id == client.id, m.ChatMessage.from_client == True)  # noqa: E712
                         .order_by(m.ChatMessage.id.desc()))
        notify(db, cosmet.id, f"Sizga mijoz ulandi: {client.full_name}\n{(last and last.text or '')[:700]}".strip(),
               _chat_button(f"/kosmetolog?c={client.id}"))


# ---------- raqamni tasdiqlash: Telegram bot (kodsiz), SMS yoki sinov kodi ----------
CODE_MINUTES = 10
SIGNUP_MINUTES = 30
PHONE_TAKEN = "Bu raqamda hisob mavjud. Login va parolingiz bilan kiring."


def code_channel() -> str:
    """'sms' — token bilan live; 'telegram' — bot ulangan; 'test' — kod ekranda ko'rinadi (faqat botsiz kompyuterda)."""
    if settings.SMS_MODE == "live" and (settings.SMS_TOKEN or not settings.TELEGRAM_BOT_TOKEN):
        return "sms"
    return "telegram" if settings.TELEGRAM_BOT_TOKEN else "test"


def _last_code(db: Session, phone: str) -> m.SmsCode | None:
    return db.scalar(select(m.SmsCode).where(m.SmsCode.phone == phone, m.SmsCode.used == False)  # noqa: E712
                     .order_by(m.SmsCode.id.desc()))


def send_sms_code(db: Session, phone: str) -> str:
    channel = code_channel()
    code = settings.TEST_SMS_CODE if channel == "test" else f"{secrets.randbelow(10000):04d}"
    db.add(m.SmsCode(phone=phone, code=code))
    db.commit()
    if channel == "sms":
        _send_sms(phone, f"Azima tasdiqlash kodi: {code}")
    elif channel == "test":
        log.warning("[SMS SINOV] %s raqamiga kod: %s", phone, code)
    return code


def phone_taken(db: Session, phone: str) -> bool:
    return db.scalar(select(m.User.id).where(m.User.phone == phone)) is not None


def open_account(db: Session, reg: dict, tg_id: int | None = None) -> m.User:
    """Ro'yxat formasidan mijoz hisobini ochadi. Raqam tasdiqlangan, raqam va login bo'sh bo'lishi kerak."""
    u = m.User(phone=reg["phone"], role=m.CLIENT, first_name=reg["first_name"], last_name=reg.get("last_name", ""),
               birth_date=reg.get("birth_date", ""), region=reg.get("region", ""), district=reg.get("district", ""),
               username=reg["username"], password_hash=reg["password_hash"], referral_code=gen_code(6))
    create_client(db, u, reg.get("referral", ""))
    if tg_id and not db.scalar(select(m.User.id).where(m.User.telegram_id == tg_id)):
        u.telegram_id = tg_id  # yozilish va eslatmalar ham shu botga keladi
    notify_new_user(db, u)
    return u


def _signup_limit() -> datetime:
    return datetime.now() - timedelta(minutes=SIGNUP_MINUTES)


def find_signup(db: Session, token: str) -> m.Signup | None:
    if not token:
        return None
    return db.scalar(select(m.Signup).where(m.Signup.token == token, m.Signup.created_at > _signup_limit()))


def start_signup(db: Session, reg: dict) -> str:
    """Botda tasdiqlash uchun kutish yozuvi. Eskirganlari (ichida parol xeshi bor) o'chiriladi."""
    db.execute(delete(m.Signup).where(m.Signup.created_at <= _signup_limit()))
    token = secrets.token_urlsafe(18)
    db.add(m.Signup(token=token, phone=reg["phone"], data=json.dumps(reg)))
    db.commit()
    return token


def drop_signup(db: Session, token: str):
    """Forma qayta to'ldirilsa, eski havola bilan eski ma'lumotdagi hisob ochilmasin."""
    if token:
        db.execute(delete(m.Signup).where(m.Signup.token == token, m.Signup.user_id.is_(None)))
        db.commit()


def open_signup_link(db: Session, token: str, tg_id: int) -> m.Signup | None:
    row = find_signup(db, token)
    if not row or row.user_id:
        return None
    db.execute(update(m.Signup).where(m.Signup.tg_id == tg_id, m.Signup.id != row.id).values(tg_id=None))
    row.tg_id = tg_id
    return row


def confirm_signup(db: Session, phone: str, tg_id: int) -> tuple[bool, str]:
    """Botda o'z raqamini ulashgan odam: raqam saytdagiga teng bo'lsa hisob ochiladi. (tugadimi, javob)."""
    if phone_taken(db, phone):
        return True, PHONE_TAKEN
    row = db.scalar(select(m.Signup).where(m.Signup.tg_id == tg_id, m.Signup.user_id.is_(None),
                                           m.Signup.created_at > _signup_limit()).order_by(m.Signup.id.desc()))
    if not row:
        return True, "Avval saytda ro'yxatdan o'tish formasini to'ldiring, keyin u yerdagi «Telegram orqali tasdiqlash» tugmasini bosing."
    if row.phone != phone:
        return False, (f"Raqam mos kelmadi. Saytda {pretty_phone(row.phone)} yozilgan, Telegramingiz raqami esa {pretty_phone(phone)}. "
                       "Saytda «Orqaga» qaytib raqamni to'g'rilang yoki shu raqamdagi Telegramdan tasdiqlang.")
    reg = json.loads(row.data)
    if db.scalar(select(m.User.id).where(m.User.username == reg["username"])):
        return True, "Tanlagan loginingiz band bo'lib qoldi. Saytga qaytib boshqa login tanlang."
    row.user_id, row.data = open_account(db, reg, tg_id).id, ""
    return True, f"✅ Raqam tasdiqlandi, hisobingiz ochildi!\n\nLogin: {reg['username']}\n\nSaytga qayting, u yerda hisobingizga o'zi kiradi."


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
    row = _last_code(db, phone)
    if not row or row.code != code.strip():
        return False
    if datetime.now() - row.created_at > timedelta(minutes=CODE_MINUTES):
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


def drop_uploads(paths):
    """Yuklangan fayllarni diskdan o'chiradi; tizimning o'z rasmlariga tegmaydi."""
    for p in {p for p in paths if p and p.startswith("/static/uploads/")}:
        try:
            os.remove(os.path.join(UPLOAD_DIR, os.path.basename(p)))
        except OSError:
            pass


# ---------- foydalanuvchini butunlay o'chirish ----------
OPEN_ORDER = ("new", "accepted", "shipping")


def delete_problem(db: Session, u: m.User) -> str:
    """Pul yoki yo'ldagi buyurtma bo'lsa o'chirib bo'lmaydi: kimdir pulsiz yoki mahsulotsiz qolmasin."""
    if db.scalar(select(m.Order.id).where(m.Order.client_id == u.id, m.Order.refund == "due").limit(1)):
        return "Karta puli qaytarilmagan buyurtma bor. Avval To'lovlar bo'limida uni yoping."
    if db.scalar(select(m.Order.id).where(m.Order.client_id == u.id, m.Order.status.in_(OPEN_ORDER),
                                          or_(m.Order.paid == True, m.Order.status == "shipping")).limit(1)):  # noqa: E712
        return "To'langan yoki yo'ldagi buyurtmasi bor. Avval u yetkazilsin yoki bekor qilinsin."
    return shop_problem(db, u.shop) if u.shop else ""


def shop_problem(db: Session, shop: m.Shop) -> str:
    mine = m.Order.seller_id == shop.owner_id
    if db.scalar(select(m.Order.id).where(mine, m.Order.refund == "due").limit(1)):
        return "Karta puli qaytarilmagan buyurtma bor. Avval To'lovlar bo'limida uni yoping."
    if db.scalar(select(m.Order.id).where(mine, m.Order.status.in_(OPEN_ORDER)).limit(1)):
        return "Do'konida yopilmagan buyurtma bor. Avval ular yetkazilsin yoki bekor qilinsin."
    left = shop_balance(db, shop)
    if left:
        return f"Do'kon bilan hisob yopilmagan ({money(abs(left))} so'm). Avval do'kon sahifasida hisob-kitobni yoping."
    return ""


def _nobody(db: Session) -> m.User:
    x = db.scalar(select(m.User).where(m.User.role == m.DELETED))
    if not x:
        x = m.User(phone="-", role=m.DELETED, first_name="O'chirilgan", last_name="foydalanuvchi", shop_name="Yopilgan do'kon",
                   is_blocked=True)
        db.add(x)
        db.flush()
    return x


def _drop_shop(db: Session, uid: int, nobody: int) -> list[str]:
    """Do'kon, mahsulotlari va rasmlari. Sotilgan mahsulotning faqat nomi qoladi: u mijozlarning buyurtmasida yozilgan.
    Diskdan o'chiriladigan fayllarni qaytaradi, ularni commit'dan keyin o'chirish kerak."""
    def run(stmt):
        db.flush()
        db.execute(stmt.execution_options(synchronize_session=False))

    P, mine = m.Product, select(m.Product.id).where(m.Product.seller_id == uid)
    files = [x for row in db.execute(select(P.image, P.certificate).where(P.seller_id == uid)).all() for x in row]
    files += db.scalars(select(m.ProductImage.path).where(m.ProductImage.product_id.in_(mine))).all()
    run(update(m.ChatMessage).where(m.ChatMessage.product_id.in_(mine)).values(product_id=None))
    run(delete(m.ProductImage).where(m.ProductImage.product_id.in_(mine)))
    run(delete(P).where(P.seller_id == uid, P.id.not_in(select(m.OrderItem.product_id))))
    run(update(P).where(P.seller_id == uid).values(seller_id=nobody, status="hidden", image="", certificate="", description=""))
    run(update(m.Order).where(m.Order.seller_id == uid).values(seller_id=nobody))
    run(delete(m.ShopCategory).where(m.ShopCategory.seller_id == uid))
    shop = db.scalar(select(m.Shop).where(m.Shop.owner_id == uid))
    if shop:
        files.append(shop.logo)
        # platforma daromadi hisobida qoladi; 0 — id qayta berilsa, yangi do'kon daftariga tushib qolmasin
        run(update(m.ShopEntry).where(m.ShopEntry.shop_id == shop.id).values(shop_id=0, note=""))
        run(delete(m.Payment).where(m.Payment.user_id == uid, m.Payment.purpose == "shop_fee", m.Payment.status.in_(["pending", "failed"]),
                                    m.Payment.id.not_in(select(m.PaymentTx.payment_id))))
        run(delete(m.Shop).where(m.Shop.id == shop.id))
    return files


def delete_shop(db: Session, shop: m.Shop):
    """Do'konni butunlay o'chiradi, egasining hisobi mijoz bo'lib qoladi. Oldin shop_problem tekshiriladi."""
    u, name = db.get(m.User, shop.owner_id), shop.name
    files = _drop_shop(db, u.id, _nobody(db).id)
    u.shop_name = ""
    if u.role == m.SELLER:
        u.role = m.CLIENT
    notify(db, u.id, f"«{name}» do'koni o'chirildi. Hisobingiz mijoz sifatida ishlayveradi.")
    db.commit()
    db.expunge_all()
    drop_uploads(files)


def delete_user(db: Session, u: m.User):
    """Foydalanuvchi va uning barcha ma'lumotini bazadan o'chiradi. Boshqalarning hisobiga kiradigan yozuvlar
    (yakunlangan buyurtma, to'langan to'lov, salondagi yozilish) ism va raqamsiz qoladi. Oldin delete_problem tekshiriladi."""
    uid, phone, files, today = u.id, u.phone, [], date.today()
    nobody = _nobody(db).id

    def run(stmt):
        db.flush()
        return db.execute(stmt.execution_options(synchronize_session=False))

    def wipe(model, *where):
        run(delete(model).where(*where))

    # mijoz sifatida
    for b in db.scalars(select(m.Booking).where(m.Booking.client_id == uid, m.Booking.day >= today,
                                                m.Booking.status.in_(["pending", "confirmed"]))).all():
        if move_booking(db, b, ("pending", "confirmed"), "cancelled") and b.salon.owner_id != uid:
            notify(db, b.salon.owner_id, f"{dayname(b.day)} {hm(b.start)} dagi yozilish bekor bo'ldi: mijoz hisobi o'chirildi")
    for o in db.scalars(select(m.Order).where(m.Order.client_id == uid, m.Order.status.in_(("new", "accepted")))).all():
        if cancel_order(db, o, ("new", "accepted")):
            notify(db, o.seller_id, f"Buyurtma #{o.id} bekor bo'ldi: mijoz hisobi o'chirildi")
    wipe(m.Complaint, m.Complaint.author_id == uid)
    run(update(m.Complaint).where(m.Complaint.review_id.in_(select(m.Review.id).where(m.Review.client_id == uid))).values(review_id=None))
    wipe(m.Review, m.Review.client_id == uid)
    run(update(m.Booking).where(m.Booking.client_id == uid).values(client_id=None, client_name="O'chirilgan mijoz", client_phone="", note=""))
    run(update(m.Order).where(m.Order.client_id == uid).values(client_id=nobody, address=""))
    files += db.scalars(select(m.ChatMessage.image).where(m.ChatMessage.client_id == uid)).all()
    wipe(m.ChatMessage, m.ChatMessage.client_id == uid)
    run(update(m.ChatMessage).where(m.ChatMessage.author_id == uid).values(author_id=None))
    run(update(m.Master).where(m.Master.user_id == uid).values(user_id=None))

    # saloni
    for s in db.scalars(select(m.Salon).where(m.Salon.owner_id == uid)).all():
        sid, crew = s.id, select(m.Master.id).where(m.Master.salon_id == s.id)
        files += [s.logo, s.cover]
        for col, cond in ((m.SalonPhoto.path, m.SalonPhoto.salon_id == sid), (m.Master.photo, m.Master.salon_id == sid),
                          (m.Service.photo, m.Service.salon_id == sid), (m.MasterWork.path, m.MasterWork.master_id.in_(crew))):
            files += db.scalars(select(col).where(cond)).all()
        delete_salon(db, s, commit=False)
        # yozilishlari borligi uchun qolgan bo'lsa: egasiz, aloqa va rasmlarsiz
        wipe(m.SalonPhoto, m.SalonPhoto.salon_id == sid)
        wipe(m.MasterWork, m.MasterWork.master_id.in_(crew))
        run(update(m.Master).where(m.Master.salon_id == sid).values(name="Usta", phone="", photo=""))
        run(update(m.Service).where(m.Service.salon_id == sid).values(photo=""))
        run(update(m.Salon).where(m.Salon.id == sid).values(owner_id=nobody, phone="", instagram="", telegram="", about="", logo="", cover=""))

    files += _drop_shop(db, uid, nobody)

    # pul: tugagan yoki tizimga borgan to'lov qoladi, qolgani o'chadi
    kept = or_(m.Payment.status.in_(["paid", "processing", "refunded"]), m.Payment.id.in_(select(m.PaymentTx.payment_id)))
    run(update(m.Payment).where(m.Payment.user_id == uid, kept).values(user_id=nobody))
    wipe(m.Payment, m.Payment.user_id == uid)

    # hisobning o'zi
    for model in (m.Subscription, m.BonusTx, m.Notification, m.AdminMessage, m.GiveawayWinner):
        wipe(model, model.user_id == uid)
    wipe(m.Signup, or_(m.Signup.user_id == uid, m.Signup.phone == phone))
    wipe(m.SmsCode, m.SmsCode.phone == phone)
    wipe(m.Setting, m.Setting.key == f"premium_ask:{uid}")
    run(update(m.User).where(m.User.referred_by_id == uid).values(referred_by_id=None))
    run(update(m.User).where(m.User.cosmet_id == uid).values(cosmet_id=None))
    wipe(m.User, m.User.id == uid)
    db.commit()
    db.expunge_all()
    drop_uploads(files)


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
    salon = owner_salon(db, u.id)
    if role == m.SALON_OWNER:
        if salon:
            salon.status = "active"
            if name:
                salon.name = name
        else:
            salon = new_salon(db, u, "active", name=name or f"{u.first_name} saloni", address="")
        if not db.scalar(select(m.Master.id).where(m.Master.salon_id == salon.id)):
            db.add(m.Master(salon_id=salon.id, name=u.full_name, phone=u.phone))
        text = f"Sizga Salonchi roli berildi: «{salon.name}». Kirib, salon profilini to'ldiring."
    elif role == m.SELLER:
        ensure_shop(db, u, name).status = "active"
        text = f"Sizga Sotuvchi roli berildi: «{u.shop_name}». Endi mahsulot qo'shishingiz mumkin."
    else:
        role = m.CLIENT
        text = "Hisobingiz oddiy foydalanuvchi (mijoz) holatiga qaytarildi."
    if u.role == m.SALON_OWNER and role != m.SALON_OWNER and salon:
        salon.status = "blocked"
    if u.role == m.SELLER and role != m.SELLER:
        for p in db.scalars(select(m.Product).where(m.Product.seller_id == u.id, m.Product.status == "active")):
            p.status = "hidden"
        if u.shop:
            u.shop.status = "blocked"
    u.role = role
    notify(db, u.id, text)
    db.commit()
    return text
