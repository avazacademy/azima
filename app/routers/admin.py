import re
from datetime import datetime, date, timedelta
from fastapi import APIRouter, Request, Depends, Form, UploadFile, File
from sqlalchemy import delete, select, func, or_, update
from sqlalchemy.orm import Session
from ..db import get_db
from .. import cardpay, models as m, services as sv, payments as pay, releases as rel, tg
from ..config import settings
from ..web import render, redirect, flash, require, current_user, answer, Forbidden
from .public import _username_problem

router = APIRouter(prefix="/admin")
A = require(m.ADMIN)
GOAL = 4000
PAGE = 25


def M(user=Depends(A)):
    """Faqat asosiy admin."""
    if user.role != m.ADMIN:
        raise Forbidden("/admin")
    return user


def paying_users(db):
    now = datetime.now()
    return db.scalars(select(m.Subscription).where(m.Subscription.expires_at > now)).all()


@router.get("")
def panel(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user or not sv.can_admin(user):
        return render(request, "admin/login.html", db, None, last=request.session.pop("admin_last", ""))
    subs = paying_users(db)
    latest = {}
    for s in subs:
        if s.user_id not in latest or s.expires_at > latest[s.user_id].expires_at:
            latest[s.user_id] = s
    paid = [s for s in latest.values() if s.plan in ("oddiy", "premium")]
    trial = [s for s in latest.values() if s.plan == "trial"]
    premium = [s for s in paid if s.plan == "premium"]
    mrr = sum(sv.PLAN_PRICES.get(s.plan, sv.PLAN_PRICES["premium"]) for s in paid)  # eski "oddiy" obunalar ham a'zo narxida
    salons = db.scalars(select(m.Salon).where(m.Salon.status == "active")).all()
    month_start = datetime.combine(date.today().replace(day=1), datetime.min.time())
    prev_start = (month_start - timedelta(days=1)).replace(day=1)
    this_m = db.scalar(select(func.coalesce(func.sum(m.Payment.amount), 0)).where(
        m.Payment.status == "paid", m.Payment.created_at >= month_start)) or 0
    prev_m = db.scalar(select(func.coalesce(func.sum(m.Payment.amount), 0)).where(
        m.Payment.status == "paid", m.Payment.created_at >= prev_start, m.Payment.created_at < month_start)) or 0
    week_ago = datetime.now() - timedelta(days=7)
    new_week = db.scalar(select(func.count(m.User.id)).where(m.User.role == m.CLIENT, m.User.created_at >= week_ago))
    expired_month = db.scalar(select(func.count(func.distinct(m.Subscription.user_id))).where(
        m.Subscription.expires_at < datetime.now(), m.Subscription.expires_at >= month_start,
        m.Subscription.plan != "trial", m.Subscription.auto_renew == False)) or 0  # noqa
    churn = round(expired_month * 100 / max(1, len(paid)), 1)
    todo = dict(
        salons=db.scalar(select(func.count(m.Salon.id)).where(m.Salon.status == "pending")),
        products=db.scalar(select(func.count(m.Product.id)).where(m.Product.status == "pending")),
        complaints=db.scalar(select(func.count(m.Complaint.id)).where(m.Complaint.status == "open")),
        failed=db.scalar(select(func.count(m.Payment.id)).where(m.Payment.status == "failed")),
        chats=db.scalar(select(func.count(func.distinct(m.ChatMessage.client_id))).where(
            m.ChatMessage.id.in_(select(func.max(m.ChatMessage.id)).group_by(m.ChatMessage.client_id)),
            m.ChatMessage.from_client == True)),  # noqa
    )
    today = date.today()
    shop_orders = db.scalars(select(m.Order).where(m.Order.created_at >= month_start, m.Order.status != "cancelled")).all()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    per_day = dict(db.execute(select(m.Booking.day, func.count(m.Booking.id)).where(
        m.Booking.day >= days[0], m.Booking.day <= today, m.Booking.status.notin_(["cancelled", "rejected"]))
        .group_by(m.Booking.day)).all())
    ov = dict(shops=db.scalar(select(func.count(m.Shop.id)).where(m.Shop.status == "active")) or 0,
              clients=db.scalar(select(func.count(m.User.id)).where(m.User.role == m.CLIENT)) or 0,
              today=per_day.get(today, 0), orders=len(shop_orders), order_sum=sum(map(sv.order_sales, shop_orders)),
              bars=[(d, per_day.get(d, 0)) for d in days], top=max([*per_day.values(), 1]),
              refunds=db.scalar(select(func.count(m.Order.id)).where(m.Order.refund == "due")) or 0,
              latest=db.scalars(select(m.Booking).order_by(m.Booking.id.desc()).limit(6)).all())
    return render(request, "admin/panel.html", db, user, "panel", ov=ov, paid=len(paid), trial=len(trial), goal=GOAL,
                  pct=min(100, round(len(paid) * 100 / GOAL)), mrr=mrr, premium_share=round(len(premium) * 100 / max(1, len(paid))),
                  premium=len(premium), salons=len(salons), churn=churn, todo=todo,
                  new_week=new_week, this_m=this_m, growth=round((this_m - prev_m) * 100 / prev_m) if prev_m else 0,
                  unread_msgs=db.scalar(select(func.count(m.AdminMessage.id)).where(
                      m.AdminMessage.from_user == True, m.AdminMessage.read == False)),  # noqa: E712
                  broadcasts=db.scalars(select(m.Broadcast).order_by(m.Broadcast.id.desc()).limit(3)).all())


@router.post("/kirish")
def admin_login(request: Request, username: str = Form(""), password: str = Form(""), db: Session = Depends(get_db)):
    ip, key = request.client.host if request.client else "", "admin:" + username.strip().lower()[:40]
    if sv.too_many_fails(ip, key):
        flash(request, sv.TOO_MANY, "err")
        return redirect("/admin")
    u = db.scalar(select(m.User).where(m.User.username == username.strip().lower(), m.User.is_blocked == False,  # noqa: E712
                                         or_(m.User.role == m.ADMIN, m.User.is_admin == True)))  # noqa: E712
    if not u or not sv.verify_password(password, u.password_hash or ""):
        sv.add_fail(ip, key)
        request.session["admin_last"] = username.strip()[:40]
        flash(request, "Login yoki parol noto'g'ri", "err")
        return redirect("/admin")
    sv.clear_fails(ip, key)
    request.session.clear()
    request.session["uid"], request.session["v"] = u.id, u.session_ver
    return redirect("/admin")


# ---------------- Salonlar ----------------
@router.get("/salonlar")
def salons(request: Request, tab: str = "all", q: str = "", db: Session = Depends(get_db), user=Depends(A)):
    groups = {"all": ["active", "pending", "blocked", "rejected"], "active": ["active"],
              "pending": ["pending"], "blocked": ["blocked", "rejected"]}
    tab = tab if tab in groups else "all"
    query = select(m.Salon).where(m.Salon.status.in_(groups[tab]))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.join(m.User, m.User.id == m.Salon.owner_id).where(or_(
            m.Salon.name.ilike(like), m.Salon.address.ilike(like), m.User.first_name.ilike(like), m.User.phone.ilike(like)))
    rows = db.scalars(query.order_by(m.Salon.id.desc())).all()
    counts = {k: db.scalar(select(func.count(m.Salon.id)).where(m.Salon.status.in_(v))) for k, v in groups.items()}
    info = {}
    for s in rows:
        r = db.scalar(select(func.avg(m.Review.rating)).where(m.Review.salon_id == s.id))
        photos = db.scalar(select(func.count(m.SalonPhoto.id)).where(m.SalonPhoto.salon_id == s.id))
        no_price = sum(1 for x in s.services if not x.price)
        info[s.id] = dict(rating=round(r, 1) if r else 0, photos=photos, owner=db.get(m.User, s.owner_id),
                          services=sum(not x.archived for x in s.services), no_price=no_price,
                          bookings=db.scalar(select(func.count(m.Booking.id)).where(m.Booking.salon_id == s.id)) or 0)
    if tab == "active":
        rows.sort(key=lambda s: -info[s.id]["rating"])
    return render(request, "admin/salons.html", db, user, "salonlar", rows=rows, tab=tab, counts=counts, info=info, q=q)


HOURS = ("open_weekday", "open_saturday", "open_sunday")


def _owner_for(db, f, taken) -> tuple:
    """Formadagi telefon bo'yicha egani topadi yoki yangi hisob ochadi: (user, xato matni)."""
    ph = sv.normalize_phone(f.get("owner_phone") or "")
    if len(ph) != 13:
        return None, "Egasining telefonini to'liq kiriting: +998 XX XXX XX XX"
    u = db.scalar(select(m.User).where(m.User.phone == ph))
    if u:
        if u.role not in (m.CLIENT, m.SALON_OWNER, m.SELLER) or u.is_blocked:
            return None, "Bu raqamdagi hisobni ega qilib bo'lmaydi"
        return (None, taken(u)) if taken(u) else (u, "")
    first, login, pw = (f.get("owner_name") or "").strip()[:60], (f.get("login") or "").strip().lower(), f.get("password") or ""
    if not first:
        return None, "Bu raqam ro'yxatda yo'q. Yangi egasi uchun ism, login va parol kiriting"
    problem = _username_problem(db, login) or ("Parol kamida 6 belgi bo'lsin" if len(pw) < 6 else "")
    if problem:
        return None, problem
    u = m.User(phone=ph, first_name=first, username=login, password_hash=sv.hash_password(pw), role=m.CLIENT,
               referral_code=sv.gen_code(6))
    db.add(u)
    db.flush()
    return u, ""


async def _fill_salon(db, s: m.Salon, f) -> str:
    name = (f.get("name") or "").strip()[:100]
    if not name:
        return "Salon nomini kiriting"
    for k in HOURS:
        v = (f.get(k) or "").strip().replace(" ", "")
        if sv.hours_problem(v):
            return "Ish vaqti 09:00-20:00 ko'rinishida bo'lsin (dam olish kuni — bo'sh)"
        setattr(s, k, v)
    s.name = name
    for k, n in (("address", 200), ("landmark", 200), ("phone", 30), ("instagram", 60), ("telegram", 80), ("about", 3000)):
        setattr(s, k, (f.get(k) or "").strip()[:n])
    for k in ("women_only", "parking", "home_service", "auto_confirm", "card_payment", "wifi", "kids_area"):
        setattr(s, k, bool(f.get(k)))
    sv.set_place(s, f)
    s.member_discount = sv.to_int(f.get("member_discount"), 0, 0, 50)
    owner = db.get(m.User, s.owner_id)
    if f.get("district") in sv.DISTRICT_REGION:  # mijozga salon egasining tumani bo'yicha ko'rinadi
        owner.district, owner.region = f.get("district"), sv.DISTRICT_REGION[f.get("district")]
        s.mahalla = owner.district
    for k in ("logo", "cover"):
        if getattr(f.get(k), "filename", ""):
            setattr(s, k, await sv.save_upload(f.get(k)) or getattr(s, k))
    for up in f.getlist("photos"):
        path = await sv.save_upload(up) if getattr(up, "filename", "") else ""
        if path:
            db.add(m.SalonPhoto(salon_id=s.id, path=path))
    return ""


def _districts():
    return list(sv.DISTRICT_REGION)


@router.get("/salonlar/yangi")
def salon_new(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    old = request.session.pop("salon_form", {})
    return render(request, "admin/salon_form.html", db, user, "salonlar", s=None, old=old, districts=_districts())


@router.post("/salonlar/yangi")
async def salon_create(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    f = await request.form()

    def taken(u):
        if sv.owner_salon(db, u.id):
            return "Bu odamning saloni allaqachon bor"
        return "Bu odam do'kon egasi. Salon uchun boshqa raqam kiriting" if u.role == m.SELLER else ""
    owner, problem = _owner_for(db, f, taken)
    if owner:
        s = sv.new_salon(db, owner, "active", name="-")
        problem = await _fill_salon(db, s, f)
    if problem:
        db.rollback()
        request.session["salon_form"] = {k: str(v)[:300] for k, v in f.items() if isinstance(v, str) and k != "password"}
        flash(request, problem, "err")
        return redirect("/admin/salonlar/yangi")
    owner.role = m.SALON_OWNER
    sv.notify(db, owner.id, f"«{s.name}» saloni tizimga qo'shildi. Mijozlar endi sizga onlayn yozila oladi.")
    db.commit()
    flash(request, "Salon qo'shildi. Endi xizmatlarini kiriting.", "ok")
    return redirect(f"/admin/salonlar/{s.id}#xizmatlar")


def _salon(db, sid) -> m.Salon | None:
    s = db.get(m.Salon, sid)
    return s if s and s.status != "deleted" else None


@router.get("/salonlar/{sid}")
def salon_edit(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    s = _salon(db, sid)
    if not s:
        return redirect("/admin/salonlar")
    groups = {}
    for x in sorted((x for x in s.services if not x.archived), key=lambda x: (x.category, x.id)):
        groups.setdefault(x.category, []).append(x)
    done = db.execute(select(func.count(m.Booking.id), func.coalesce(func.sum(m.Booking.final_price), 0)).where(
        m.Booking.salon_id == s.id, m.Booking.status == "done")).one()
    rating = db.scalar(select(func.avg(m.Review.rating)).where(m.Review.salon_id == s.id))
    return render(request, "admin/salon_form.html", db, user, "salonlar", s=s, old={}, groups=groups, districts=_districts(),
                  owner=db.get(m.User, s.owner_id), categories=sv.CATEGORIES,
                  photos=db.scalars(select(m.SalonPhoto).where(m.SalonPhoto.salon_id == s.id)).all(),
                  stats=dict(n=done[0], sum=done[1], rating=round(rating, 1) if rating else "—"))


@router.post("/salonlar/{sid}/tahrir")
async def salon_save(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    s = _salon(db, sid)
    if not s:
        return redirect("/admin/salonlar")
    problem = await _fill_salon(db, s, await request.form())
    if problem:
        db.rollback()
    else:
        db.commit()
    flash(request, problem or "Salon ma'lumotlari saqlandi", "err" if problem else "ok")
    return redirect(f"/admin/salonlar/{sid}")


@router.post("/salonlar/{sid}/ochirish")
def salon_delete(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    s = _salon(db, sid)
    if s:
        name = s.name
        sv.delete_salon(db, s)
        flash(request, f"«{name}» o'chirildi", "ok")
    return redirect("/admin/salonlar")


@router.post("/salonlar/{sid}/rasm/{pid}/ochir")
def salon_photo_delete(sid: int, pid: int, db: Session = Depends(get_db), user=Depends(A)):
    p = db.get(m.SalonPhoto, pid)
    if p and p.salon_id == sid:
        db.delete(p)
        db.commit()
    return redirect(f"/admin/salonlar/{sid}#rasmlar")


@router.post("/salonlar/{sid}/xizmat")
@router.post("/salonlar/{sid}/xizmat/{xid}")
async def salon_service(sid: int, request: Request, xid: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    s, f = _salon(db, sid), await request.form()
    x = db.get(m.Service, xid) if xid else m.Service(salon_id=sid, master_ids="", active=True)
    if not s or not x or x.salon_id != sid or x.archived:
        return redirect(f"/admin/salonlar/{sid}")
    problem = sv.fill_service(x, f)
    if problem:
        db.rollback()
    else:
        if xid:
            x.active = bool(f.get("active"))
        if getattr(f.get("photo"), "filename", ""):
            x.photo = await sv.save_upload(f.get("photo")) or x.photo
        db.add(x)
        db.commit()
    flash(request, problem or ("Xizmat yangilandi" if xid else "Xizmat qo'shildi"), "err" if problem else "ok")
    return redirect(f"/admin/salonlar/{sid}#xizmatlar")


@router.post("/salonlar/{sid}/xizmat/{xid}/ochir")
def salon_service_delete(sid: int, xid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    x = db.get(m.Service, xid)
    if x and x.salon_id == sid:
        sv.delete_service(db, x)
        flash(request, "Xizmat o'chirildi", "ok")
    return redirect(f"/admin/salonlar/{sid}#xizmatlar")


# ---------------- Do'konlar ----------------
@router.get("/dokonlar")
def shops(request: Request, tur: str = "", q: str = "", oy: str = "", db: Session = Depends(get_db), user=Depends(A)):
    query = select(m.Shop).join(m.User, m.User.id == m.Shop.owner_id)
    if tur:
        query = query.where(m.Shop.kind == tur)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(m.Shop.name.ilike(like), m.User.first_name.ilike(like), m.User.phone.ilike(like)))
    sv.charge_monthly(db)
    per, rows = sv.month_period(oy), []
    for sh in db.scalars(query.order_by(m.Shop.id.desc())):
        rows.append(dict(sh=sh, mo=sv.shop_report(db, sh, per["start"], per["end"]), terms=sv.shop_terms(sh), products=db.scalar(select(func.count(m.Product.id)).where(
            m.Product.seller_id == sh.owner_id, m.Product.status == "active")) or 0))
    sums = {k: sum(r["mo"][k] for r in rows) for k in ("n", "gross", "cash", "card", "n_cash", "n_card", "commission", "monthly", "platform")}
    sums["owe"] = sum(max(r["mo"]["balance"], 0) for r in rows)  # platforma do'konlarga beradi
    sums["debt"] = sum(max(-r["mo"]["balance"], 0) for r in rows)  # do'konlar platformaga to'laydi
    return render(request, "admin/shops.html", db, user, "dokonlar", rows=rows, per=per, sums=sums, tur=tur, q=q, kinds=sv.SHOP_KINDS,
                  total=db.scalar(select(func.count(m.Shop.id))) or 0)


@router.get("/dokonlar/yangi")
def shop_new(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    return render(request, "admin/shop_form.html", db, user, "dokonlar", sh=None, old=request.session.pop("shop_form", {}),
                  kinds=sv.SHOP_KINDS, commission=sv.SELLER_COMMISSION)


@router.post("/dokonlar/yangi")
async def shop_create(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    f = await request.form()

    def taken(u):
        if u.role == m.SELLER:
            return "Bu odamning do'koni allaqachon bor"
        return "Bu odam salon egasi. Do'kon uchun boshqa raqam kiriting" if u.role == m.SALON_OWNER else ""
    owner, problem = None, sv.terms_problem(f) if (f.get("name") or "").strip() else "Do'kon nomini kiriting"
    if not problem:
        owner, problem = _owner_for(db, f, taken)
    if problem:
        db.rollback()
        request.session["shop_form"] = {k: str(v)[:300] for k, v in f.items() if isinstance(v, str) and k != "password"}
        flash(request, problem, "err")
        return redirect("/admin/dokonlar/yangi")
    owner.role = m.SELLER
    sh = sv.ensure_shop(db, owner, f.get("name").strip()[:100])
    await sv.fill_shop(sh, f)
    sh.status, owner.shop_name = "active", sh.name
    sv.set_terms(db, sh, f)
    sv.notify(db, owner.id, f"«{sh.name}» do'koni ochildi. Shart: {sv.shop_terms(sh)}. Endi mahsulot qo'shishingiz mumkin.")
    db.commit()
    flash(request, "Do'kon qo'shildi. Endi mahsulotlarini kiriting.", "ok")
    return redirect(f"/admin/dokonlar/{sh.id}#mahsulotlar")


@router.get("/dokonlar/{hid}")
def shop_edit(hid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    sh = db.get(m.Shop, hid)
    if not sh:
        return redirect("/admin/dokonlar")
    sv.charge_monthly(db, sh)
    return render(request, "admin/shop_form.html", db, user, "dokonlar", sh=sh, old={}, kinds=sv.SHOP_KINDS,
                  commission=sh.commission, owner=sh.owner, mo=sv.shop_report(db, sh),
                  categories=sv.product_categories(db, sh.owner_id),
                  blocker=sv.shop_problem(db, sh),
                  products=db.scalars(select(m.Product).where(m.Product.seller_id == sh.owner_id, m.Product.status != "deleted")
                                      .order_by(m.Product.id.desc())).all())


@router.post("/dokonlar/{hid}/tahrir")
async def shop_save(hid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    sh, f = db.get(m.Shop, hid), await request.form()
    if not sh:
        return redirect("/admin/dokonlar")
    if not (f.get("cash_on") or f.get("card_on")):
        flash(request, "Kamida bitta to'lov usulini yoqing", "err")
        return redirect(f"/admin/dokonlar/{hid}")
    if sv.terms_problem(f):
        flash(request, sv.terms_problem(f), "err")
        return redirect(f"/admin/dokonlar/{hid}")
    before = sv.shop_terms(sh)
    await sv.fill_shop(sh, f)
    sv.set_terms(db, sh, f)
    if sv.shop_terms(sh) != before:
        sv.notify(db, sh.owner_id, f"Do'kon sharti o'zgardi: {sv.shop_terms(sh)}")
    sh.owner.shop_name = sh.name
    db.commit()
    flash(request, "Do'kon saqlandi", "ok")
    return redirect(f"/admin/dokonlar/{hid}")


@router.post("/dokonlar/{hid}/holat")
def shop_block(hid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    sh = db.get(m.Shop, hid)
    if sh:
        sv.charge_monthly(db, sh)
        sh.status = "blocked" if sh.status == "active" else "active"
        if sh.status == "active":
            if sh.monthly_next:  # yopiq turgan vaqti uchun oylik yozilmaydi
                sh.monthly_next = max(sh.monthly_next, date.today())
            sh.owner.role = m.SELLER if sh.owner.role == m.CLIENT else sh.owner.role
        db.commit()
        flash(request, "Do'kon " + ("ochildi" if sh.status == "active" else "yopildi: mahsulotlari mijozlarga ko'rinmaydi"), "ok")
    return redirect(f"/admin/dokonlar/{hid}")


@router.post("/dokonlar/{hid}/ochirish")
def shop_delete(hid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    sh = db.get(m.Shop, hid)
    if not sh:
        return redirect("/admin/dokonlar")
    sv.charge_monthly(db, sh)
    name, problem = sh.name, sv.shop_problem(db, sh)
    if problem:
        flash(request, problem, "err")
        return redirect(f"/admin/dokonlar/{hid}#ochirish")
    sv.delete_shop(db, sh)
    flash(request, f"«{name}» do'koni mahsulotlari va rasmlari bilan o'chirildi", "ok")
    return redirect("/admin/dokonlar")


@router.get("/dokonlar/{hid}/hisob")
def shop_account(hid: int, request: Request, oy: str = "", db: Session = Depends(get_db), user=Depends(A)):
    sh = db.get(m.Shop, hid)
    if not sh:
        return redirect("/admin/dokonlar")
    sv.charge_monthly(db, sh)
    per = sv.month_period(oy)
    return render(request, "admin/shop_account.html", db, user, "dokonlar", sh=sh, per=per, terms=sv.shop_terms(sh),
                  mo=sv.shop_report(db, sh, per["start"], per["end"]))


@router.post("/dokonlar/{hid}/hisob")
def shop_entry_add(hid: int, request: Request, kind: str = Form(""), amount: str = Form(""), method: str = Form(""),
                   note: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    sh, total = db.get(m.Shop, hid), sv.to_int(amount)
    if not sh:
        return redirect("/admin/dokonlar")
    back = f"/admin/dokonlar/{hid}/hisob"
    if kind not in ("payout", "income") or method not in ("naqd", "karta") or not 0 < total <= 1_000_000_000:
        flash(request, "Summa va to'lov turini to'g'ri kiriting", "err")
        return redirect(back)
    note = note.strip()[:200]
    if db.scalar(select(m.ShopEntry.id).where(  # tugma ikki marta bosilsa pul ikki marta yozilmasin
            m.ShopEntry.shop_id == hid, m.ShopEntry.kind == kind, m.ShopEntry.amount == total, m.ShopEntry.method == method,
            m.ShopEntry.note == note, m.ShopEntry.void == False, m.ShopEntry.created_at > datetime.now() - timedelta(seconds=15))):  # noqa: E712
        return redirect(back)
    db.add(m.ShopEntry(shop_id=hid, kind=kind, amount=total, method=method, note=note))
    sv.notify(db, sh.owner_id, f"Platforma sizga {sv.money(total)} so'm berdi" if kind == "payout"
              else f"{sv.money(total)} so'm to'lovingiz qabul qilindi")
    db.commit()
    flash(request, "Daftarga yozildi", "ok")
    return redirect(back)


@router.post("/dokonlar/{hid}/hisob/{eid}/bekor")
def shop_entry_void(hid: int, eid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    e = db.get(m.ShopEntry, eid)
    if e and e.shop_id == hid and not e.void and not e.payment_id:  # onlayn tushgan pul bekor qilinmaydi
        e.void = True
        sv.notify(db, db.get(m.Shop, hid).owner_id, f"Hisobdagi yozuv bekor qilindi: {sv.money(e.amount)} so'm")
        db.commit()
        flash(request, "Yozuv bekor qilindi, qoldiq qayta hisoblandi", "ok")
    return redirect(f"/admin/dokonlar/{hid}/hisob")


@router.post("/dokonlar/{hid}/mahsulot")
@router.post("/dokonlar/{hid}/mahsulot/{pid}")
async def shop_product(hid: int, request: Request, pid: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    sh, f = db.get(m.Shop, hid), await request.form()
    p = db.get(m.Product, pid) if pid else (m.Product(seller_id=sh.owner_id, status="active", skin_types="Hammasi") if sh else None)
    if not sh or not p or p.seller_id != sh.owner_id:
        return redirect("/admin/dokonlar")
    name, price = (f.get("name") or "").strip()[:150], sv.to_int(f.get("price"))
    if not name or price <= 0:
        db.rollback()
        flash(request, "Mahsulot nomi va narxini kiriting", "err")
        return redirect(f"/admin/dokonlar/{hid}#mahsulotlar")
    p.name, p.price, p.brand = name, price, (f.get("brand") or "").strip()[:60]
    cat, cats = sv.clean_category(f.get("category")), sv.product_categories(db, sh.owner_id)
    p.category = next((c for c in cats if c.lower() == cat.lower()), cat) or cats[0]
    p.member_price = sv.to_int(f.get("member_price"), price, 0, price) or price
    p.stock, p.description = sv.to_int(f.get("stock"), 0, 0, 100000), (f.get("description") or "").strip()[:3000]
    if pid and p.status in ("active", "hidden"):
        p.status = "active" if f.get("active") else "hidden"
    if getattr(f.get("image"), "filename", ""):
        path = await sv.save_upload(f.get("image"))
        if path:
            p.image = path
            for im in db.scalars(select(m.ProductImage).where(m.ProductImage.product_id == p.id)).all() if pid else []:
                db.delete(im)
    db.add(p)
    db.commit()
    flash(request, "Mahsulot yangilandi" if pid else "Mahsulot qo'shildi", "ok")
    return redirect(f"/admin/dokonlar/{hid}#mahsulotlar")


@router.post("/dokonlar/{hid}/mahsulot/{pid}/ochir")
def shop_product_delete(hid: int, pid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    sh, p = db.get(m.Shop, hid), db.get(m.Product, pid)
    if sh and p and p.seller_id == sh.owner_id:
        p.status = "deleted"  # eski buyurtmalar tarixi uchun yozuv qoladi
        db.commit()
        flash(request, "Mahsulot o'chirildi", "ok")
    return redirect(f"/admin/dokonlar/{hid}#mahsulotlar")


@router.post("/salonlar/{sid}/{action}")
def salon_action(sid: int, action: str, request: Request, note: str = Form(""), back: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    s = _salon(db, sid)
    if not s:
        return redirect("/admin/salonlar")
    if action == "tasdiq":
        s.status, s.reject_note = "active", ""
        sv.notify(db, s.owner_id, "Tabriklaymiz! Saloningiz tasdiqlandi va mijozlarga ko'rinmoqda.")
    elif action == "rad":
        s.status, s.reject_note = "rejected", note.strip()
        sv.notify(db, s.owner_id, f"Salon arizasi rad etildi: {note.strip() or 'hujjatlar yetarli emas'}")
    elif action == "izoh":
        s.reject_note = note.strip()
        sv.notify(db, s.owner_id, f"Admin izohi: {note.strip()}")
    elif action == "blok":
        s.status = "blocked" if s.status == "active" else "active"
    elif action == "top":
        s.top_until = None if (s.top_until and s.top_until > datetime.now()) else datetime.now() + timedelta(days=7)
    db.commit()
    flash(request, "Saqlandi", "ok")
    return redirect(f"/admin/salonlar/{s.id}" if back else "/admin/salonlar")


# ---------------- Foydalanuvchilar ----------------
@router.get("/foydalanuvchilar")
def users(request: Request, f: str = "", q: str = "", rol: str = "", sahifa: int = 1, db: Session = Depends(get_db), user=Depends(A)):
    now, U, q = datetime.now(), m.User, q.strip()[:60]
    base = U.role.not_in([m.MASTER, m.DELETED])
    live_subs = select(m.Subscription).where(m.Subscription.expires_at > now).order_by(m.Subscription.expires_at)
    subs = {s.user_id: s for s in db.scalars(live_subs).all()}  # eng uzog'i qoladi, sv.active_subscription kabi
    by_plan = lambda *plans: [i for i, s in subs.items() if s.plan in plans]  # noqa: E731
    roles = {"": ("Hammasi", base), m.CLIENT: ("Mijozlar", U.role == m.CLIENT), m.SALON_OWNER: ("Salonchilar", U.role == m.SALON_OWNER),
             m.SELLER: ("Sotuvchilar", U.role == m.SELLER), "kosmetolog": ("Kosmetologlar", U.is_cosmet == True),  # noqa: E712
             m.ADMIN: ("Adminlar", or_(U.role == m.ADMIN, U.is_admin == True))}  # noqa: E712
    filters = {"": ("Hammasi", base), "premium": ("Premium", U.id.in_(by_plan("premium", "oddiy"))),
               "sinov": ("Sinov davrida", U.id.in_(by_plan("trial"))),
               "obunasiz": ("Obunasiz", U.id.not_in(list(subs)) & (U.role != m.ADMIN)),
               "yangi": ("Shu haftada qo'shilgan", U.created_at >= now - timedelta(days=7)), "blok": ("Bloklangan", U.is_blocked == True)}  # noqa: E712
    rol, f = rol if rol in roles else "", f if f in filters else ""
    count = lambda *w: db.scalar(select(func.count(U.id)).where(base, *w)) or 0  # noqa: E731
    where = [base, roles[rol][1], filters[f][1]]
    if q:
        like, digits = f"%{q}%", "".join(ch for ch in q if ch.isdigit())
        conds = [(U.first_name + " " + U.last_name).ilike(like), U.username.ilike(like), U.mahalla.ilike(like),
                 U.district.ilike(like), U.shop_name.ilike(like)]
        if len(digits) >= 3:
            conds.append(U.phone.ilike(f"%{digits}%"))
        where.append(or_(*conds))
    found = count(*where)
    pages = max(1, -(-found // PAGE))
    sahifa = max(1, min(sahifa, pages))
    rows = db.scalars(select(U).where(*where).order_by(U.id.desc()).limit(PAGE).offset((sahifa - 1) * PAGE)).all()
    ids = [u.id for u in rows]
    per = lambda col, *w: dict(db.execute(select(col, func.count()).where(col.in_(ids), *w).group_by(col)).all())  # noqa: E731
    visits, invited = per(m.Booking.client_id), per(U.referred_by_id)
    failed = per(m.Payment.user_id, m.Payment.status == "failed", m.Payment.purpose == "subscription")
    salons = dict(db.execute(select(m.Salon.owner_id, m.Salon.name).where(m.Salon.owner_id.in_(ids), m.Salon.status != "deleted")).all())
    items = [dict(u=u, sub=subs.get(u.id), failed=failed.get(u.id, 0), visits=visits.get(u.id, 0), invited=invited.get(u.id, 0),
                  place=salons.get(u.id, "") if u.role == m.SALON_OWNER else u.shop_name if u.role == m.SELLER else "",
                  may=_may_edit(user, u)) for u in rows]
    return render(request, "admin/users.html", db, user, "foydalanuvchilar", items=items, f=f, q=q, rol=rol, now=now,
                  roles={k: (t, count(w)) for k, (t, w) in roles.items()}, filters={k: t for k, (t, _) in filters.items()},
                  kpi={k: count(filters[k][1]) for k in ("", "premium", "sinov", "yangi")}, found=found, sahifa=sahifa, pages=pages,
                  first=(sahifa - 1) * PAGE + 1)


def _may_edit(actor: m.User, u: m.User | None) -> bool:
    """Asosiy adminni hech kim (paroli serverdagi sozlamada), huquq berilgan adminni faqat asosiy admin o'zgartiradi."""
    return bool(u) and u.role not in (m.ADMIN, m.DELETED) and (not u.is_admin or actor.role == m.ADMIN)


@router.get("/foydalanuvchilar/{uid}")
def user_edit(uid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    salon, old = sv.owner_salon(db, uid), request.session.pop("user_form", {})
    place = ((f"/admin/salonlar/{salon.id}", f"Saloni: {salon.name}") if u.role == m.SALON_OWNER and salon
             else (f"/admin/dokonlar/{u.shop.id}", f"Do'koni: {u.shop.name}") if u.role == m.SELLER and u.shop else None)
    return render(request, "admin/user_form.html", db, user, "foydalanuvchilar", u=u, old=old if old.get("id") == uid else {},
                  districts=list(sv.DISTRICT_REGION), place=place, sub=sv.active_subscription(db, u),
                  salon=salon, blocker=sv.delete_problem(db, u) if user.role == m.ADMIN else "",
                  revoked=db.scalars(select(m.Subscription).where(m.Subscription.user_id == uid, m.Subscription.revoked_at.is_not(None))
                                     .order_by(m.Subscription.revoked_at.desc()).limit(5)).all())


@router.post("/foydalanuvchilar/{uid}/tahrir")
def user_save(uid: int, request: Request, first_name: str = Form(""), last_name: str = Form(""), phone: str = Form(""),
              birth_date: str = Form(""), district: str = Form(""), address: str = Form(""), username: str = Form(""),
              password: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    first_name, ph, login = first_name.strip()[:60], sv.normalize_phone(phone), username.strip().lstrip("@").lower()
    problem = ""
    if not first_name:
        problem = "Ismini kiriting"
    elif ph != u.phone and len(ph) != 13:
        problem = "Telefon raqamni to'liq kiriting: +998 XX XXX XX XX"
    elif db.scalar(select(m.User.id).where(m.User.phone == ph, m.User.id != uid)):
        problem = "Bu raqam boshqa foydalanuvchida bor"
    elif login and login != u.username:
        problem = _username_problem(db, login)
    if not problem and password and len(password) < 6:
        problem = "Parol kamida 6 belgidan iborat bo'lsin"
    if not problem and not login and (u.username or password):
        problem = "Loginni kiriting"
    if problem:
        request.session["user_form"] = dict(id=uid, first_name=first_name, last_name=last_name[:60], phone=phone[:30], birth_date=birth_date[:20],
                                            district=district[:60], address=address[:200], username=username[:40])
        flash(request, problem, "err")
        return redirect(f"/admin/foydalanuvchilar/{uid}")
    u.first_name, u.last_name, u.phone, u.username = first_name, last_name.strip()[:60], ph, login or None
    u.birth_date, u.address = birth_date.strip()[:20], address.strip()[:200]
    if district in sv.DISTRICT_REGION:
        u.district, u.region = district, sv.DISTRICT_REGION[district]
    if password:
        u.password_hash, u.session_ver = sv.hash_password(password), u.session_ver + 1
        sv.notify(db, uid, "Parolingiz admin tomonidan o'zgartirildi. Buni siz so'ramagan bo'lsangiz, adminga yozing.")
    db.commit()
    flash(request, "Saqlandi" + (". Yangi parol ishlaydi, eski kirishlar yopildi" if password else ""), "ok")
    return redirect(f"/admin/foydalanuvchilar/{uid}")


@router.post("/foydalanuvchilar/{uid}/premium-olish")
def user_premium_revoke(uid: int, request: Request, reason: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    u, reason = db.get(m.User, uid), " ".join(reason.split())
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    if len(reason) < 3:
        flash(request, "Sababini yozing", "err")
    elif sv.revoke_subscription(db, u, reason):
        db.commit()
        flash(request, f"{u.full_name}: obuna qaytarib olindi, sababi o'ziga yuborildi", "ok")
    else:
        flash(request, "Faol obunasi yo'q", "err")
    return redirect(f"/admin/foydalanuvchilar/{uid}#premium")


@router.post("/foydalanuvchilar/{uid}/admin")
def user_admin(uid: int, request: Request, berish: int = Form(0), db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if user.role != m.ADMIN:
        flash(request, "Adminlik huquqini faqat asosiy admin beradi yoki oladi", "err")
        return redirect("/admin/foydalanuvchilar")
    if not u or u.role == m.ADMIN:
        return redirect("/admin/foydalanuvchilar")
    if berish and u.is_blocked:
        flash(request, "Avval blokdan chiqaring", "err")
    elif u.is_admin != bool(berish):
        u.is_admin = bool(berish)
        sv.notify(db, uid, "Sizga adminlik huquqi berildi. Azima'ga kirib, «Admin panel» tugmasini bosing (telefonda tepadagi qalqon belgisi)." if berish
                  else "Adminlik huquqingiz olib qo'yildi.")
        db.commit()
        flash(request, f"{u.full_name}: adminlik huquqi " + ("berildi" if berish else "olib qo'yildi"), "ok")
    return redirect(f"/admin/foydalanuvchilar/{uid}")


@router.post("/foydalanuvchilar/{uid}/kosmetolog")
def grant_cosmet(uid: int, request: Request, berish: int = Form(0), db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    if berish and u.is_blocked:
        flash(request, "Avval blokdan chiqaring", "err")
    elif u.is_cosmet != bool(berish):
        u.is_cosmet = bool(berish)
        if not berish:  # suhbatlari adminga qaytadi
            db.execute(update(m.User).where(m.User.cosmet_id == uid).values(cosmet_id=None))
        sv.notify(db, uid, "Siz Azima kosmetologi bo'ldingiz. Admin ulagan mijozlar savoli «Mijoz savollari» bo'limida chiqadi." if berish
                  else "Kosmetologlik huquqingiz olib qo'yildi.")
        db.commit()
        flash(request, f"{u.full_name}: " + ("endi kosmetolog" if berish else "kosmetologlikdan olindi"), "ok")
    return redirect(f"/admin/foydalanuvchilar/{uid}")


@router.post("/foydalanuvchilar/{uid}/ochirish")
def user_delete(uid: int, request: Request, raqam: str = Form(""), db: Session = Depends(get_db), user=Depends(M)):
    """Butunlay o'chirish: qaytarib bo'lmaydi, shuning uchun telefonning oxirgi 4 raqami so'raladi."""
    u = db.get(m.User, uid)
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    problem = "Telefon raqamining oxirgi 4 raqami to'g'ri kelmadi" if raqam.strip() != u.phone[-4:] else sv.delete_problem(db, u)
    if problem:
        flash(request, problem, "err")
        return redirect(f"/admin/foydalanuvchilar/{uid}#ochirish")
    name = u.full_name
    sv.delete_user(db, u)
    flash(request, f"{name} bazadan butunlay o'chirildi", "ok")
    return redirect("/admin/foydalanuvchilar")


@router.post("/foydalanuvchilar/{uid}/{action}")
def user_action(uid: int, action: str, request: Request, days: int = Form(7), role: str = Form(""), name: str = Form(""),
                back: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if not _may_edit(user, u):
        return redirect("/admin/foydalanuvchilar")
    if action == "rol":
        if role not in (m.CLIENT, m.SALON_OWNER, m.SELLER):
            return redirect(f"/admin/foydalanuvchilar/{uid}")
        sv.set_user_role(db, u, role, name)
        flash(request, f"{u.full_name}: {m.ROLE_NAMES[u.role]} roli berildi", "ok")
        return redirect(f"/admin/foydalanuvchilar/{uid}")
    if action == "blok":
        u.is_blocked = not u.is_blocked
    elif action == "premium":
        sv.extend_subscription(db, u, "premium", max(1, min(days, 365)))
        sv.notify(db, u.id, f"Sizga {days} kun Premium sovg'a qilindi")
    db.commit()
    flash(request, "Saqlandi", "ok")
    return redirect(f"/admin/foydalanuvchilar/{uid}" if back else "/admin/foydalanuvchilar")


# ---------------- To'lovlar ----------------
@router.get("/tolovlar")
def payments(request: Request, holat: str = "", db: Session = Depends(get_db), user=Depends(A)):
    month_start = datetime.combine(date.today().replace(day=1), datetime.min.time())
    paid = db.scalars(select(m.Payment).where(m.Payment.status == "paid", m.Payment.created_at >= month_start)).all()
    src = {"Mijozlar obunasi": 0, "Do'kon komissiyasi": 0, "Do'konlar oylik to'lovi": 0, "Boshqa": 0}
    for p in paid:
        if p.purpose == "subscription":
            src["Mijozlar obunasi"] += p.amount
        elif p.purpose == "question":
            src["Boshqa"] += p.amount
    sv.charge_monthly(db)
    src["Do'kon komissiyasi"] = db.scalar(select(func.sum(m.Order.fee)).where(m.Order.status == "delivered", m.Order.done_at >= month_start)) or 0
    src["Do'konlar oylik to'lovi"] = db.scalar(select(func.sum(m.ShopEntry.amount)).where(
        m.ShopEntry.kind == "monthly", m.ShopEntry.void == False, m.ShopEntry.created_at >= month_start)) or 0  # noqa: E712
    total = sum(src.values())
    providers = {}
    for p in paid:
        providers[p.provider] = providers.get(p.provider, 0) + 1
    n = sum(providers.values()) or 1
    q = select(m.Payment).order_by(m.Payment.id.desc()).limit(40)
    if holat:
        q = select(m.Payment).where(m.Payment.status == holat).order_by(m.Payment.id.desc()).limit(40)
    rows = db.scalars(q).all()
    failed = db.scalar(select(func.count(m.Payment.id)).where(m.Payment.status == "failed"))
    return render(request, "admin/payments.html", db, user, "tolovlar", src=src, total=total,
                  providers={k: round(v * 100 / n) for k, v in providers.items()}, rows=rows, failed=failed,
                  refunds=db.scalars(select(m.Order).where(m.Order.refund == "due")).all(), ready=pay.configured(), off=pay.switched_off(),
                  holat=holat, month=sv.MONTHS[date.today().month - 1].capitalize())


@router.post("/tolovlar/usul")
def payment_switch(request: Request, usul: str = Form(""), yoq: int = Form(0), db: Session = Depends(get_db), user=Depends(A)):
    """Usulni mijozlardan vaqtincha yashiradi yoki qaytaradi. Boshlangan to'lovlar baribir qabul qilinadi."""
    if usul in ("click", "payme", "karta"):
        off = pay.switched_off() - {usul} if yoq else pay.switched_off() | {usul}
        sv.set_setting(db, "pay_off", ",".join(sorted(off)))
        db.commit()
        flash(request, pay.NAMES[usul] + (": yoqildi" if yoq else ": o'chirildi"), "ok")
    return redirect("/admin/tolovlar")


@router.post("/tolovlar/karta-tekshir")
def cardpay_check(request: Request, user=Depends(A)):
    problem = cardpay.check() if settings.CARDPAY_API_KEY else "CARDPAY_API_KEY kiritilmagan"
    flash(request, f"Card Pay: {problem}" if problem else "Card Pay ulangan, kalit to'g'ri", "err" if problem else "ok")
    return redirect("/admin/tolovlar")


@router.post("/tolovlar/qayta")
def retry_failed(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    if settings.PAYMENT_MODE != "test":  # pul yechilmasdan "to'langan" bo'lib qolmasin
        flash(request, "Qayta urinish faqat sinov rejimida ishlaydi", "err")
        return redirect("/admin/tolovlar")
    rows = db.scalars(select(m.Payment).where(m.Payment.status == "failed", m.Payment.provider != "karta")).all()
    ok = 0
    for p in rows:
        # Sinov rejimida: har ikkinchi urinish muvaffaqiyatli deb hisoblanadi
        if p.id % 2 == 0:
            pay.apply_paid(db, p)
            ok += 1
        else:
            sv.notify(db, p.user_id, "To'lov o'tmadi. Kartangizni tekshirib, qayta to'lang.")
    db.commit()
    flash(request, f"Qayta urinish: {ok} ta muvaffaqiyatli, {len(rows) - ok} ta xato", "info")
    return redirect("/admin/tolovlar")


@router.post("/tolovlar/qaytarildi/{oid}")
def refund_done(oid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    o = db.get(m.Order, oid)
    if o and o.refund == "due":
        o.refund = "done"
        sv.notify(db, o.client_id, f"Buyurtma #{o.id} uchun {sv.money(o.total)} so'm qaytarildi")
        db.commit()
        flash(request, "Qaytarilgan deb belgilandi", "ok")
    return redirect("/admin/tolovlar")


# ---------------- E'lon ----------------
@router.get("/elon")
def broadcasts(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    rows = db.scalars(select(m.Broadcast).order_by(m.Broadcast.id.desc()).limit(30)).all()
    seen = dict(db.execute(select(m.Notification.broadcast_id, func.count()).where(
        m.Notification.broadcast_id.in_([b.id for b in rows]), m.Notification.read == True).group_by(m.Notification.broadcast_id)).all())  # noqa: E712
    kinds = sv.audiences(db)
    old = request.session.pop("elon_form", {})
    return render(request, "admin/broadcast.html", db, user, "elon", rows=rows, seen=seen, old=old,
                  picked=db.scalars(select(m.User).where(m.User.id.in_(old.get("ids", [])))).all(),
                  kinds={k: (t, db.scalar(select(func.count(m.User.id)).where(w)) or 0) for k, (t, w) in kinds.items()})


@router.get("/elon/izla")
def broadcast_find(q: str = "", db: Session = Depends(get_db), user=Depends(A)):
    """Tanlanganlar uchun qidiruv."""
    q, U = q.strip()[:60], m.User
    if len(q) < 2:
        return []
    like, digits = f"%{q}%", "".join(c for c in q if c.isdigit())
    conds = [(U.first_name + " " + U.last_name).ilike(like), U.username.ilike(like), U.shop_name.ilike(like)]
    if len(digits) >= 3:
        conds.append(U.phone.ilike(f"%{digits}%"))
    rows = db.scalars(select(U).where(sv.audiences(db)["tanlangan"][1], or_(*conds)).order_by(U.first_name).limit(12)).all()
    return [{"id": u.id, "name": u.full_name, "info": sv.pretty_phone(u.phone)} for u in rows]


@router.post("/elon")
async def broadcast_send(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    f = await request.form()
    get = lambda k: str(f.get(k) or "").replace("\r", "").strip()
    ids = [int(i) for i in f.getlist("ids") if str(i).isdigit()][:500]
    b = m.Broadcast(title=" ".join(get("title").split())[:100], text=get("text")[:800], audience=get("kimga"))
    photo, problem = f.get("photo"), ""
    last = db.scalar(select(m.Broadcast).order_by(m.Broadcast.id.desc()))
    if not b.title or not b.text:
        problem = "Sarlavha va matnni yozing"
    elif b.audience not in sv.audiences(db):
        problem = "Kimga yuborishni tanlang"
    elif b.audience == "tanlangan" and not ids:
        problem = "Kamida bitta odamni tanlang"
    elif last and (last.title, last.text, last.audience) == (b.title, b.text, b.audience) and b.audience != "tanlangan" \
            and last.created_at > datetime.now() - timedelta(minutes=10):  # tugma ikki marta bosilsa
        problem = "Xuddi shu e'lon hozirgina yuborildi"
    elif getattr(photo, "filename", ""):
        b.image = await sv.save_upload(photo) if not photo.filename.lower().endswith((".pdf", ".gif")) else ""
        problem = "" if b.image else "Rasm saqlanmadi. JPG, PNG yoki WEBP rasm tanlang, 8 MB gacha"
    if not problem and not sv.send_broadcast(db, b, ids):
        sv.drop_uploads([b.image])
        problem = "Bu guruhda hozir hech kim yo'q"
    if problem:
        request.session["elon_form"] = dict(title=b.title, text=b.text, kimga=b.audience[:20], ids=ids[:50])
        flash(request, problem, "err")
        return redirect("/admin/elon")
    db.commit()
    flash(request, f"E'lon {b.recipients} kishiga yuborildi, {b.with_tg} tasiga Telegramda ham boradi", "ok")
    return redirect("/admin/elon")


@router.post("/elon/{bid}/ochir")
def broadcast_delete(bid: int, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    b = db.get(m.Broadcast, bid)
    if b:
        image = b.image
        db.execute(delete(m.Notification).where(m.Notification.broadcast_id == bid))
        db.delete(b)
        db.commit()
        sv.drop_uploads([image])
        flash(request, "E'lon saytdan o'chirildi. Telegramga ketganlari o'sha yerda qoladi.", "ok")
    return redirect("/admin/elon")


# ---------------- Sovg'a o'yini ----------------
@router.get("/sovga")
def giveaway(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    return render(request, "admin/giveaway.html", db, user, "sovga", games=sv.open_giveaways(db), members=len(sv.premium_clients(db)),
                  old=request.session.pop("game_form", {}), today=date.today(), now=datetime.now(),
                  past=db.scalars(select(m.Giveaway).where(m.Giveaway.status == "done").order_by(m.Giveaway.drawn_at.desc()).limit(30)).all())


@router.post("/sovga")
async def giveaway_new(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    f = await request.form()
    get = lambda k: str(f.get(k) or "").strip()
    prize, message = " ".join(get("prize").split())[:60], get("message").replace("\r", "")[:500]
    g = m.Giveaway(prize=prize, message=message, draw_on=sv.parse_day(get("draw_on")), draw_time=sv.hm(sv.parse_hm(get("draw_time"))),
                   places=sv.to_int(get("places"), 0, 0, 1000))
    problem = ""
    if not prize or not message:
        problem = "Sovg'a nomini va xabar matnini yozing"
    elif not g.places:
        problem = "Necha kishi yutishini yozing"
    elif not g.draw_on or g.draw_at <= datetime.now():
        problem = "O'yin vaqti hozirdan keyin bo'lsin"
    elif any((x.prize, x.draw_at) == (prize, g.draw_at) for x in sv.open_giveaways(db)):  # tugma ikki marta bosilsa
        problem = "Bu o'yin allaqachon e'lon qilingan"
    elif getattr(f.get("photo"), "filename", ""):
        g.photo = await sv.save_upload(f.get("photo")) if not f.get("photo").filename.lower().endswith((".pdf", ".gif")) else ""
        problem = "" if g.photo else "Rasm saqlanmadi. JPG, PNG yoki WEBP rasm tanlang, 8 MB gacha"
    if problem:
        request.session["game_form"] = dict(prize=prize, message=message, draw_on=get("draw_on")[:10], draw_time=get("draw_time")[:5], places=get("places")[:4])
        flash(request, problem, "err")
        return redirect("/admin/sovga")
    db.add(g)
    n = sv.announce_giveaway(db, g)
    db.commit()
    flash(request, f"O'yin e'lon qilindi, {n} mijozga xabar ketdi", "ok")
    return redirect("/admin/sovga")


@router.post("/sovga/{gid}/{action}")
def giveaway_action(gid: int, action: str, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    g = db.get(m.Giveaway, gid)
    if g and g.status == "open" and action == "golib":
        won = sv.draw_giveaway(db, g)
        flash(request, f"{len(won)} kishi yutdi, ularga xabar ketdi" if won else "Hozircha o'ynab bo'lmaydi", "ok" if won else "err")
    elif g and g.status == "open" and action == "bekor":
        g.status = "cancelled"
        db.commit()
        flash(request, "O'yin bekor qilindi", "info")
    return redirect("/admin/sovga")


@router.get("/shikoyatlar")
def complaints(request: Request, tab: str = "open", db: Session = Depends(get_db), user=Depends(A)):
    rows = db.scalars(select(m.Complaint).where(m.Complaint.status == tab).order_by(m.Complaint.id.desc())).all()
    counts = {k: db.scalar(select(func.count(m.Complaint.id)).where(m.Complaint.status == k)) for k in ("open", "progress", "closed")}
    return render(request, "admin/complaints.html", db, user, "shikoyatlar", rows=rows, tab=tab, counts=counts)


@router.post("/shikoyatlar/{cid}/{action}")
def complaint_action(cid: int, action: str, request: Request, text: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    c = db.get(m.Complaint, cid)
    if not c:
        return redirect("/admin/shikoyatlar")
    if action == "salonga":
        c.status = "progress"
        if c.salon:
            sv.notify(db, c.salon.owner_id, f"Admin: mijoz shikoyati bo'yicha izoh bering — {c.text[:120]}")
        c.resolution = "Salonga yozildi"
    elif action == "bonus":
        amount = c.booking.discount if c.booking and c.booking.discount else 10000
        sv.add_bonus(db, c.author, amount, "Shikoyat bo'yicha kompensatsiya")
        c.status, c.resolution = "closed", f"{sv.money(amount)} bonus qaytarildi"
        sv.notify(db, c.author_id, f"Shikoyatingiz ko'rib chiqildi: {sv.money(amount)} bonus qaytarildi")
    elif action == "yashir" and c.review:
        c.review.hidden = True
        c.status, c.resolution = "closed", "Sharh yashirildi"
    elif action in ("qoldir", "yop"):
        c.status, c.resolution = "closed", text.strip() or "Yopildi"
    db.commit()
    # 3 ta tasdiqlangan shikoyat — salon 7 kun "Top"dan chiqadi
    if c.salon_id and c.status == "closed" and action in ("bonus", "yashir"):
        n = db.scalar(select(func.count(m.Complaint.id)).where(m.Complaint.salon_id == c.salon_id,
                                                               m.Complaint.kind != "review", m.Complaint.status == "closed",
                                                               m.Complaint.resolution.like("%bonus%")))
        if n and n % 3 == 0 and c.salon:
            c.salon.top_until = None
            db.commit()
    flash(request, "Saqlandi", "ok")
    return redirect("/admin/shikoyatlar")


# ---------------- Mahsulotlar tekshiruvi ----------------
@router.get("/mahsulotlar")
def products(request: Request, tab: str = "pending", db: Session = Depends(get_db), user=Depends(A)):
    rows = db.scalars(select(m.Product).where(m.Product.status == tab).order_by(m.Product.id.desc())).all()
    counts = {k: db.scalar(select(func.count(m.Product.id)).where(m.Product.status == k)) for k in ("pending", "active", "rejected")}
    return render(request, "admin/products.html", db, user, "mahsulotlar", rows=rows, tab=tab, counts=counts)


@router.post("/mahsulotlar/{pid}/{action}")
def product_action(pid: int, action: str, request: Request, db: Session = Depends(get_db), user=Depends(A)):
    p = db.get(m.Product, pid)
    if p:
        p.status = {"tasdiq": "active", "rad": "rejected"}.get(action, p.status)
        sv.notify(db, p.seller_id, f"\"{p.name}\" " + ("tasdiqlandi va do'konda ko'rinmoqda" if p.status == "active" else "rad etildi"))
        db.commit()
    return redirect("/admin/mahsulotlar")


# ---------------- Yozishmalar: admin saytdan, foydalanuvchi botdan yozadi ----------------
@router.get("/yozishmalar")
def messages(request: Request, u: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    M = m.AdminMessage
    last_ids = select(func.max(M.id)).group_by(M.user_id)
    threads = db.scalars(select(M).where(M.id.in_(last_ids)).order_by(M.id.desc())).all()
    people = {t.user_id: db.get(m.User, t.user_id) for t in threads}
    new = db.scalars(select(m.User).where(m.User.role.not_in([m.ADMIN, m.MASTER, m.DELETED]), m.User.id.not_in(list(people)))
                     .order_by(m.User.id.desc()).limit(10)).all()
    cur = db.get(m.User, u) if u else None
    if cur and cur.role in (m.ADMIN, m.DELETED):
        cur = None
    msgs = []
    if cur:
        msgs = db.scalars(select(M).where(M.user_id == cur.id).order_by(M.id.desc()).limit(200)).all()[::-1]
        for x in msgs:
            if x.from_user:
                x.read = True
        db.commit()
    waiting = dict(db.execute(select(M.user_id, func.count(M.id)).where(M.from_user == True, M.read == False)  # noqa: E712
                              .group_by(M.user_id)).all())
    return render(request, "admin/messages.html", db, user, "yozishmalar", threads=threads, people=people, new=new,
                  cur=cur, msgs=msgs, waiting=waiting)


@router.post("/yozishmalar/{uid}")
def message_send(uid: int, request: Request, text: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    u, text = db.get(m.User, uid), text.strip()[:3500]
    if not u or u.role in (m.ADMIN, m.DELETED):
        return redirect("/admin/yozishmalar")
    if text:
        sv.admin_write(db, u, text)
        db.commit()
    return answer(request, f"/admin/yozishmalar?u={uid}")


@router.get("/telegram")
def link_telegram(user=Depends(A)):
    """Botni ochadi; Start bosilganda adminning chati ulanadi."""
    return redirect(f"https://t.me/{settings.TELEGRAM_BOT_NAME}?start={tg.admin_code(user.id)}")


@router.post("/telegram/uzish")
def unlink_telegram(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    user.notify_tg = None
    db.commit()
    flash(request, "Telegram uzildi", "ok")
    return redirect("/admin/yozishmalar")


# ---------------- Ilovalar: yangi versiyani faqat asosiy admin tarqatadi ----------------
@router.get("/ilovalar")
def app_releases(request: Request, db: Session = Depends(get_db), user=Depends(M)):
    rows = db.scalars(select(m.AppRelease).order_by(m.AppRelease.code.desc())).all()
    return render(request, "admin/apps.html", db, user, "ilovalar", now={k: rel.current(db, k) for k in rel.KINDS},
                  rows={k: [r for r in rows if r.kind == k] for k in rel.KINDS})


@router.post("/ilovalar/xarita")
def map_key_save(request: Request, key: str = Form(""), db: Session = Depends(get_db), user=Depends(M)):
    key = key.strip()
    if key and not re.fullmatch(r"[A-Za-z0-9-]{20,60}", key):
        flash(request, "Kalit bunday ko'rinishda bo'ladi: 1a2b3c4d-1234-…", "err")
    else:
        sv.set_setting(db, "yandex_map_key", key)
        db.commit()
        flash(request, "Xarita kaliti saqlandi. /xarita sahifasini ochib tekshiring" if key else "Xarita kaliti olib tashlandi", "ok")
    return redirect("/admin/ilovalar#xarita")


@router.post("/ilovalar/{kind}")
async def app_release_add(kind: str, request: Request, file: UploadFile = File(...), notes: str = Form(""),
                          db: Session = Depends(get_db), user=Depends(M)):
    if kind not in rel.KINDS:
        return redirect("/admin/ilovalar")
    data = await file.read(rel.MAX_SIZE + 1)
    try:
        if len(data) > rel.MAX_SIZE:
            raise rel.BadFile("Fayl juda katta (48 MB dan oshmasin)")
        row = rel.add(db, kind, data, notes)
        db.commit()
        flash(request, f"{row.version} versiyasi joylandi. O'rnatilgan ilovalar uni o'zi topadi", "ok")
    except rel.BadFile as e:
        flash(request, str(e), "err")
    return redirect("/admin/ilovalar")


@router.post("/ilovalar/{rid}/olish")
def app_release_remove(rid: int, request: Request, db: Session = Depends(get_db), user=Depends(M)):
    row = db.get(m.AppRelease, rid)
    if row:
        rel.remove(db, row)
        db.commit()
        flash(request, f"{row.version} versiyasi qaytarib olindi", "ok")
    return redirect("/admin/ilovalar")
