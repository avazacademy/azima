import calendar
from datetime import datetime, date, timedelta
from fastapi import APIRouter, Request, Depends, Form, UploadFile, File
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv, payments as pay
from ..web import render, redirect, flash, require

router = APIRouter(prefix="/app")
C = require(m.CLIENT, m.SALON_OWNER, m.SELLER)  # salonchi/sotuvchi ham mijoz bo'limidan foydalanadi


def salon_rating(db, salon_id):
    r = db.execute(select(func.avg(m.Review.rating), func.count(m.Review.id))
                   .where(m.Review.salon_id == salon_id, m.Review.hidden == False)).one()  # noqa
    return (round(r[0], 1) if r[0] else 0), r[1]


def need_subscription(request, db, user):
    if not pay.card_methods():  # obunani sotib olishning iloji yo'q ekan, yozilishni to'xtatmaymiz (chegirmasiz)
        return None
    if not sv.user_plan(db, user):
        flash(request, "Bu amal uchun obuna kerak. Tarifni tanlang.", "err")
        return redirect("/app/obuna")
    return None


def salon_cards(db, salons):
    out = []
    for s in salons:
        rating, cnt = salon_rating(db, s.id)
        cats = sorted({sv_.category for sv_ in s.services if sv_.active})
        today_free = sum(1 for _, busy in sv.free_slots(db, sv.salon_master(db, s), date.today(), 60, 60) if not busy)
        out.append(dict(s=s, rating=rating, cnt=cnt, cats=cats, today_free=today_free))
    return out


def todays_promos(db):
    return db.scalars(select(m.Promotion).join(m.Salon).where(
        m.Promotion.active == True, m.Promotion.kind == "free_slot",  # noqa
        m.Promotion.day == date.today(), m.Salon.status == "active")).all()


def today_openings(db, cards, limit=3):
    today, out = date.today(), []
    for c in cards:
        for x in (s for s in c["s"].services if s.active):
            ms = sv.salon_master(db, c["s"])
            times = {sv.hm(tm): ms.id for tm, busy in sv.free_slots(db, ms, today, x.duration) if not busy}
            if times:
                out.append(dict(c, service=x, times=sorted(times.items())[:3]))
                break
        if len(out) == limit:
            break
    return out


# ---------------- Asosiy ----------------
@router.get("")
def home(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    plan = sv.user_plan(db, user)
    month_start = date.today().replace(day=1)
    saved = db.scalar(select(func.coalesce(func.sum(m.Booking.discount), 0)).where(
        m.Booking.client_id == user.id, m.Booking.day >= month_start,
        m.Booking.status.in_(["confirmed", "arrived", "done", "pending"]))) or 0
    saved += db.scalar(select(func.coalesce(func.sum(m.Order.member_saving), 0)).where(
        m.Order.client_id == user.id, m.Order.created_at >= datetime.combine(month_start, datetime.min.time()),
        m.Order.status != "cancelled")) or 0
    nxt = db.scalar(select(m.Booking).where(
        m.Booking.client_id == user.id, m.Booking.day >= date.today(),
        m.Booking.status.in_(["pending", "confirmed"])).order_by(m.Booking.day, m.Booking.start))
    salons = db.scalars(select(m.Salon).where(m.Salon.status == "active")).all()
    cards = sorted(salon_cards(db, salons), key=lambda c: (-(c["s"].top_until is not None and c["s"].top_until > datetime.now()), -c["rating"]))
    promos = {}
    for p in todays_promos(db) if plan == "premium" else []:  # aksiyalar faqat Premium'ga ko'rinadi
        promos[p.salon_id] = max(p.pct, promos.get(p.salon_id, 0))
    return render(request, "client/home.html", db, user, "bosh", saved=saved, nxt=nxt, cards=cards[:3],
                  openings=today_openings(db, cards), promos=promos, ads=sv.premium_ads(db, user), today=date.today().isoformat(),
                  favorites=request.session.get("saved", []))


# ---------------- Salonlar ----------------
@router.get("/salonlar")
def salons(request: Request, q: str = "", cat: str = "", f: str = "", sort: str = "reyting",
           db: Session = Depends(get_db), user=Depends(C)):
    query = select(m.Salon).where(m.Salon.status == "active")
    if q:
        like = f"%{q}%"
        query = query.where(or_(m.Salon.name.ilike(like), m.Salon.id.in_(
            select(m.Service.salon_id).where(m.Service.name.ilike(like)))))
    if cat:
        query = query.where(m.Salon.id.in_(select(m.Service.salon_id).where(m.Service.category == cat,
                                                                              m.Service.active == True)))  # noqa
    # Tuman tanlanmaydi: mijozning profilidagi tuman bo'yicha (salon tumani — egasining tumani)
    district = user.district or sv.DEFAULT_DISTRICT
    query = query.join(m.User, m.User.id == m.Salon.owner_id).where(
        func.coalesce(func.nullif(m.User.district, ""), sv.DEFAULT_DISTRICT) == district)
    cards = salon_cards(db, db.scalars(query).all())
    favorites = request.session.get("saved", [])
    if f == "saqlangan":
        cards = [c for c in cards if c["s"].id in favorites]
    elif f == "bugun":
        cards = [c for c in cards if c["today_free"] > 0]
    elif f == "chegirma":
        cards = [c for c in cards if c["s"].member_discount > 0]
    elif f == "reyting":
        cards = [c for c in cards if c["rating"] >= 4.5]
    cards.sort(key=lambda c: (-c["rating"]) if sort == "reyting" else c["s"].name)
    return render(request, "client/salons.html", db, user, "salonlar", cards=cards, q=q, cat=cat, f=f,
                  categories=sv.CATEGORIES, total=len(cards), sort=sort, district=district,
                  favorites=favorites)


@router.get("/salon/{sid}")
def salon_page(sid: int, request: Request, tab: str = "xizmatlar", db: Session = Depends(get_db), user=Depends(C)):
    s = db.get(m.Salon, sid)
    if not s or s.status != "active":
        flash(request, "Salon topilmadi", "err")
        return redirect("/app/salonlar")
    plan = sv.user_plan(db, user)
    groups = {}
    for x in s.services:
        if x.active:
            pct = sv.member_pct(plan, s, x)
            free = x.free_for_premium and sv.has_premium(plan)
            groups.setdefault(x.category, []).append(dict(x=x, pct=pct, member=x.price - round(x.price * pct / 100 / 1000) * 1000, free=free))
    rating, cnt = salon_rating(db, sid)
    reviews = db.scalars(select(m.Review).where(m.Review.salon_id == sid, m.Review.hidden == False)  # noqa
                         .order_by(m.Review.id.desc()).limit(20)).all()
    photos = db.scalars(select(m.SalonPhoto).where(m.SalonPhoto.salon_id == sid)).all()
    works = db.scalars(select(m.MasterWork).join(m.Master).where(m.Master.salon_id == sid)).all()
    saved_ids = request.session.get("saved", [])
    return render(request, "client/salon.html", db, user, "salonlar", s=s, groups=groups, rating=rating, cnt=cnt,
                  reviews=reviews, tab=tab, photos=photos, works=works, saved=sid in saved_ids,
                  phone=s.phone if sv.sees_salon_phone(db, user, s) else "")


@router.post("/salon/{sid}/saqlash")
def toggle_save(sid: int, request: Request, back: str = Form(""), user=Depends(C)):
    saved = request.session.get("saved", [])
    if sid in saved:
        saved.remove(sid)
        flash(request, "Saqlanganlardan olib tashlandi", "info")
    else:
        saved.append(sid)
        flash(request, "Salon saqlandi", "ok")
    request.session["saved"] = saved
    if back.startswith("/app/salonlar"):
        return redirect(back)
    return redirect("/app" if back == "home" else f"/app/salon/{sid}")


# ---------------- Yozilish ----------------
@router.get("/yozilish/{service_id}")
def booking_page(service_id: int, request: Request, master: int = 0, d: str = "", t: str = "",
                 bonus: int = 1, db: Session = Depends(get_db), user=Depends(C)):
    x = db.get(m.Service, service_id)
    if not x or not x.active or x.salon.status != "active":
        return redirect("/app/salonlar")
    ms = sv.salon_master(db, x.salon)  # salonchi — bitta odam
    days = [date.today() + timedelta(days=i) for i in range(14)]
    day = sv.parse_day(d)
    if not day:  # bo'sh vaqti bor birinchi kunni avtomatik tanlash
        day = next((dd for dd in days if any(not busy for _, busy in sv.free_slots(db, ms, dd, x.duration))), days[0])
    slot_list = [(sv.hm(tm), None if busy else ms.id) for tm, busy in sv.free_slots(db, ms, day, x.duration)]
    sel_master = ms if t and any(k == t and v for k, v in slot_list) else None
    quote = sv.price_quote(db, user, x, ms.id, day, sv.parse_hm(t), bool(bonus)) if sel_master else None
    return render(request, "client/booking.html", db, user, "salonlar", x=x, days=days, day=day,
                  slots=slot_list, t=t, sel_master=sel_master, quote=quote, bonus=bonus)


@router.post("/yozilish/{service_id}")
def booking_create(service_id: int, request: Request, d: str = Form(...),
                   t: str = Form(...), bonus: int = Form(0), note: str = Form(""),
                   db: Session = Depends(get_db), user=Depends(C)):
    r = need_subscription(request, db, user)
    if r:
        return r
    x = db.get(m.Service, service_id)
    if not x or not x.active or x.salon.status != "active":
        return redirect("/app/salonlar")
    ms = sv.salon_master(db, x.salon)
    day = sv.parse_day(d)
    if not day or not date.today() <= day <= date.today() + timedelta(days=60):
        return redirect(f"/app/yozilish/{service_id}")
    ok = any(sv.hm(tm) == t and not busy for tm, busy in sv.free_slots(db, ms, day, x.duration))
    if not ok:
        flash(request, "Bu vaqt band bo'lib qoldi, boshqasini tanlang", "err")
        return redirect(f"/app/yozilish/{service_id}?d={d}")
    start = sv.parse_hm(t)
    salon = x.salon
    qt = sv.price_quote(db, user, x, ms.id, day, start, bool(bonus))
    b = m.Booking(client_id=user.id, salon_id=salon.id, master_id=ms.id, service_id=x.id, day=day, start=start,
                  end=sv.add_minutes(start, x.duration), price=qt["price"], discount=qt["discount"],
                  bonus_used=qt["bonus"], final_price=qt["final"], is_free_premium=qt["free"], note=note.strip(),
                  promo_id=qt["promo"].id if qt["promo"] else None,
                  status="confirmed" if salon.auto_confirm else "pending")
    with sv.booking_lock:
        taken = sv.is_busy(db, salon.id, day, start, b.end)
        if not taken:
            db.add(b)
            if qt["bonus"]:
                sv.add_bonus(db, user, -qt["bonus"], f"{x.name} uchun ishlatildi")
            db.flush()
            sv.notify(db, salon.owner_id, f"Yangi yozilish: {user.full_name}, {x.name}, {sv.dayname(day)} {t}")
            if ms.user_id:
                sv.notify(db, ms.user_id, f"Sizga yozilish: {user.full_name}, {sv.dayname(day)} {t}")
            db.commit()
    if taken:
        flash(request, "Bu vaqt band bo'lib qoldi, boshqasini tanlang", "err")
        return redirect(f"/app/yozilish/{service_id}?d={d}")
    return redirect(f"/app/tasdiq/{b.id}")


@router.get("/tasdiq/{bid}")
def booking_done(bid: int, request: Request, db: Session = Depends(get_db), user=Depends(C)):
    b = db.get(m.Booking, bid)
    if not b or b.client_id != user.id:
        return redirect("/app/yozilishlarim")
    pct = sv.SERVICE_CASHBACK
    return render(request, "client/booking_done.html", db, user, "yozilish", b=b,
                  future_bonus=round(b.final_price * pct / 100))


@router.get("/yozilishlarim")
def my_bookings(request: Request, tab: str = "kelgusi", oy: str = "", db: Session = Depends(get_db), user=Depends(C)):
    base = select(m.Booking).where(m.Booking.client_id == user.id)
    if tab == "otgan":
        rows = db.scalars(base.where(m.Booking.status.in_(["done", "no_show", "arrived"]))
                          .order_by(m.Booking.day.desc()).limit(30)).all()
    elif tab == "bekor":
        rows = db.scalars(base.where(m.Booking.status.in_(["cancelled", "rejected"])).order_by(m.Booking.day.desc()).limit(30)).all()
    else:
        rows = db.scalars(base.where(m.Booking.status.in_(["pending", "confirmed"])).order_by(m.Booking.day, m.Booking.start)).all()
    upcoming = db.scalar(select(func.count(m.Booking.id)).where(
        m.Booking.client_id == user.id, m.Booking.status.in_(["pending", "confirmed"])))
    recent = db.scalars(base.where(m.Booking.status == "done").order_by(m.Booking.day.desc()).limit(3)).all() if tab == "kelgusi" else []
    reviewed = set(db.scalars(select(m.Review.booking_id).where(m.Review.client_id == user.id)).all())
    orders = db.scalars(select(m.Order).where(m.Order.client_id == user.id).order_by(m.Order.id.desc()).limit(10)).all()
    coming = db.scalars(base.where(m.Booking.status.in_(["pending", "confirmed"]), m.Booking.day >= date.today())
                        .order_by(m.Booking.day, m.Booking.start)).all()
    try:
        month = date.fromisoformat(oy + "-01")
    except ValueError:
        month = (coming[0].day if coming else date.today()).replace(day=1)
    weeks = calendar.Calendar().monthdatescalendar(month.year, month.month)
    prev_month = (month - timedelta(days=1)).strftime("%Y-%m")
    next_month = (month + timedelta(days=32)).strftime("%Y-%m")
    return render(request, "client/my_bookings.html", db, user, "yozilish", rows=rows, tab=tab, upcoming=upcoming,
                  recent=recent, reviewed=reviewed, today=date.today(), orders=orders, coming=coming,
                  month=month, weeks=weeks, prev_month=prev_month, next_month=next_month,
                  marked={b.day for b in coming})


@router.post("/yozilish/{bid}/bekor")
def booking_cancel(bid: int, request: Request, db: Session = Depends(get_db), user=Depends(C)):
    b = db.get(m.Booking, bid)
    if b and b.client_id == user.id and sv.move_booking(db, b, ("pending", "confirmed"), "cancelled"):
        start = datetime.combine(b.day, b.start)
        if b.bonus_used:
            sv.add_bonus(db, user, b.bonus_used, "Bekor qilingan yozilish uchun qaytarildi")
        sv.notify(db, b.salon.owner_id, f"Yozilish bekor qilindi: {user.full_name}, {sv.dayname(b.day)} {sv.hm(b.start)}")
        late = start - datetime.now() < timedelta(hours=3)
        db.commit()
        flash(request, "Yozilish bekor qilindi" + (" (3 soatdan kam qolgan edi)" if late else ""), "info")
    return redirect("/app/yozilishlarim")


@router.post("/yozilish/{bid}/sharh")
def booking_review(bid: int, request: Request, rating: int = Form(...), text: str = Form(""),
                   db: Session = Depends(get_db), user=Depends(C)):
    b = db.get(m.Booking, bid)
    if not b or b.client_id != user.id or b.status != "done":
        return redirect("/app/yozilishlarim")
    if db.scalar(select(m.Review).where(m.Review.booking_id == bid)):
        flash(request, "Siz allaqachon sharh qoldirgansiz", "info")
        return redirect("/app/yozilishlarim")
    rating = max(1, min(5, rating))
    db.add(m.Review(booking_id=bid, client_id=user.id, salon_id=b.salon_id, master_id=b.master_id,
                    rating=rating, text=text.strip()[:1000]))
    sv.add_bonus(db, user, sv.REVIEW_BONUS, "Sharh uchun")
    sv.notify(db, b.salon.owner_id, f"Yangi sharh: {rating}★ — {user.full_name}")
    db.commit()
    flash(request, "Rahmat! +500 bonus qo'shildi", "ok")
    return redirect("/app/yozilishlarim?tab=otgan")


@router.post("/yozilish/{bid}/shikoyat")
def booking_complaint(bid: int, request: Request, text: str = Form(...), kind: str = Form("discount"),
                      db: Session = Depends(get_db), user=Depends(C)):
    b = db.get(m.Booking, bid)
    if b and b.client_id == user.id:
        db.add(m.Complaint(kind=kind, author_id=user.id, salon_id=b.salon_id, booking_id=b.id, text=text.strip()))
        db.commit()
        flash(request, "Shikoyatingiz adminga yuborildi", "ok")
    return redirect("/app/yozilishlarim?tab=otgan")


# ---------------- Do'kon ----------------
def cart_get(request):
    return {int(k): v for k, v in request.session.get("cart", {}).items()}


def cart_set(request, cart):
    request.session["cart"] = {str(k): v for k, v in cart.items() if v > 0}


@router.get("/dokon")
def shop(request: Request, cat: str = "", q: str = "", tur: str = "", d: int = 0, db: Session = Depends(get_db),
         user=Depends(C)):
    query = sv.shop_products()
    stores = db.scalars(select(m.Shop).where(m.Shop.status == "active").order_by(m.Shop.name)).all()
    store = next((x for x in stores if x.id == d), None)
    if store:
        query = query.where(m.Shop.id == store.id)
    elif tur:
        query = query.where(m.Shop.kind == tur)
    if cat:
        query = query.where(m.Product.category == cat)
    if q:
        query = query.where(or_(m.Product.name.ilike(f"%{q}%"), m.Product.brand.ilike(f"%{q}%"),
                                m.Product.category.ilike(f"%{q}%"), m.Shop.name.ilike(f"%{q}%")))
    products = db.scalars(query.order_by(m.Product.id.desc())).all()
    return render(request, "client/shop.html", db, user, "dokon", products=products, cat=cat, q=q,
                  stores=[x for x in stores if not tur or x.kind == tur], store=store, tur=tur,
                  kinds=[k for k in sv.SHOP_KINDS if any(x.kind == k for x in stores)],
                  categories=sorted({c for c in db.scalars(sv.shop_products().with_only_columns(m.Product.category).distinct())
                                     if c}), favorites=request.session.get("fav_products", []))


@router.post("/mahsulot/{pid}/saqlash")
def toggle_product(pid: int, request: Request, back: str = Form(""), user=Depends(C)):
    saved = request.session.get("fav_products", [])
    saved.remove(pid) if pid in saved else saved.append(pid)
    request.session["fav_products"] = saved
    return redirect(back if back.startswith("/app/dokon") else "/app/dokon")


@router.get("/mahsulot/{pid}")
def product_page(pid: int, request: Request, db: Session = Depends(get_db), user=Depends(C)):
    p = db.get(m.Product, pid)
    if not sv.product_visible(p):
        return redirect("/app/dokon")
    plan = sv.user_plan(db, user)
    match = None
    if user.skin_type and user.skin_type != "Bilmayman":
        match = 92 if (user.skin_type in p.skin_types or p.skin_types == "Hammasi") else 40
    pct = 7 if sv.has_premium(plan) else sv.BONUS_PCT
    from sqlalchemy import select as sel
    imgs = db.scalars(sel(m.ProductImage).where(m.ProductImage.product_id == pid).order_by(m.ProductImage.position)).all()
    gallery = [i.path for i in imgs] if imgs else ([p.image] if p.image else [])
    saved = request.session.get("fav_products", [])
    return render(request, "client/product.html", db, user, "dokon", p=p, match=match,
                  bonus=round(p.member_price * pct / 100), member=bool(plan),
                  gallery=gallery, is_saved=p.id in saved)


@router.post("/savat/qosh/{pid}")
def cart_add(pid: int, request: Request, qty: int = Form(1), user=Depends(C)):
    cart = cart_get(request)
    cart[pid] = cart.get(pid, 0) + max(1, min(qty, 20))
    cart_set(request, cart)
    flash(request, "Savatga qo'shildi", "ok")
    return redirect("/app/savat")


@router.post("/savat/ozgartir/{pid}")
def cart_change(pid: int, request: Request, qty: int = Form(...), user=Depends(C)):
    cart = cart_get(request)
    cart[pid] = max(0, min(qty, 20))
    cart_set(request, cart)
    return redirect("/app/savat")


def cart_lines(db, request, user):
    plan = sv.user_plan(db, user)
    lines = []
    for pid, qty in cart_get(request).items():
        p = db.get(m.Product, pid)
        if sv.product_visible(p):
            unit = p.member_price if plan else p.price
            lines.append(dict(p=p, qty=qty, unit=unit, total=unit * qty, full=p.price * qty))
    return lines, plan


def cart_methods(lines) -> list[str]:
    """Savatdagi barcha do'konlar qabul qiladigan to'lov usullari."""
    shops = {l_["p"].seller_id: l_["p"].seller.shop for l_ in lines}.values()
    out = pay.card_methods() if all(x.card_on for x in shops) else []
    return out + (["naqd"] if all(x.cash_on for x in shops) else [])


@router.get("/savat")
def cart(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    lines, plan = cart_lines(db, request, user)
    full = sum(l_["full"] for l_ in lines)
    sub = sum(l_["total"] for l_ in lines)
    use_bonus = request.query_params.get("bonus", "1") == "1"
    bonus = min(user.bonus, sub) if use_bonus else 0
    delivery_free = sv.has_premium(plan)
    delivery = request.query_params.get("yetkazish", "home")
    fee = 0 if (delivery_free or delivery == "pickup" or not lines) else 10000
    salons = db.scalars(select(m.Salon).where(m.Salon.status == "active")).all()
    return render(request, "client/cart.html", db, user, "dokon", lines=lines, full=full, sub=sub, bonus=bonus,
                  use_bonus=use_bonus, fee=fee, total=sub - bonus + fee, delivery=delivery,
                  delivery_free=delivery_free, salons=salons, methods=cart_methods(lines))


@router.post("/savat/buyurtma")
def checkout(request: Request, delivery: str = Form("home"), address: str = Form(""), salon_id: int = Form(0),
             method: str = Form("click"), use_bonus: int = Form(0), db: Session = Depends(get_db), user=Depends(C)):
    r = need_subscription(request, db, user)
    if r:
        return r
    pay.expire_orders(db)
    lines, plan = cart_lines(db, request, user)
    if not lines:
        return redirect("/app/dokon")
    if method not in cart_methods(lines):
        flash(request, "To'lov usulini tanlang", "err")
        return redirect("/app/savat")
    for l_ in lines:
        if l_["p"].stock < l_["qty"]:
            flash(request, f"{l_['p'].name}: omborda faqat {l_['p'].stock} dona bor", "err")
            return redirect("/app/savat")
    if delivery == "home" and not address.strip():
        flash(request, "Yetkazish manzilini kiriting", "err")
        return redirect("/app/savat")
    by_seller = {}
    for l_ in lines:
        by_seller.setdefault(l_["p"].seller_id, []).append(l_)
    bonus_left = user.bonus if use_bonus else 0
    created = []
    for seller_id, ls in by_seller.items():
        sub = sum(x["total"] for x in ls)
        full = sum(x["full"] for x in ls)
        bonus = min(bonus_left, sub)
        bonus_left -= bonus
        fee = 0 if (sv.has_premium(plan) or delivery == "pickup") else 10000
        o = m.Order(client_id=user.id, seller_id=seller_id, delivery=delivery, address=address.strip(),
                    pickup_salon_id=salon_id or None, method=method, subtotal=full, member_saving=full - sub,
                    bonus_used=bonus, delivery_fee=fee, total=sub - bonus + fee, paid=False)
        db.add(o)
        db.flush()
        for x in ls:
            db.add(m.OrderItem(order_id=o.id, product_id=x["p"].id, qty=x["qty"], price=x["unit"]))
            x["p"].stock -= x["qty"]
        if bonus:
            sv.add_bonus(db, user, -bonus, f"Buyurtma #{o.id} uchun ishlatildi")
        created.append(o)
    db.commit()
    request.session["cart"] = {}
    if method == "naqd":
        for o in created:
            sv.notify(db, o.seller_id, f"Yangi buyurtma #{o.id} (naqd)")
        db.commit()
        flash(request, "Buyurtma qabul qilindi. To'lov yetkazilganda naqd.", "ok")
        return redirect("/app/yozilishlarim#buyurtmalar")
    total = sum(o.total for o in created)
    # Bir necha sotuvchi bo'lsa ham to'lov bitta: buyurtmalar faqat shu to'lov o'tgach "to'langan" bo'ladi
    p = pay.create_payment(db, user, "order", total, ("Buyurtma " + ", ".join(f"#{o.id}" for o in created))[:200], method,
                           ref_id=created[0].id, meta="orders=" + ",".join(str(o.id) for o in created))
    request.session["pay_back"] = "/app/yozilishlarim#buyurtmalar"
    if total <= 0:  # hammasi bonus bilan yopildi
        pay.apply_paid(db, p)
        flash(request, "Buyurtma bonus hisobidan to'landi", "ok")
        return redirect("/app/yozilishlarim#buyurtmalar")
    request.session["pay_next"] = "/app/yozilishlarim#buyurtmalar"
    return redirect(pay.checkout_url(p))


@router.post("/buyurtma/{oid}/tolash")
def order_pay_again(oid: int, request: Request, db: Session = Depends(get_db), user=Depends(C)):
    """To'lov sahifasidan chiqib ketgan mijoz buyurtmasini qayta to'laydi."""
    pay.expire_orders(db)
    rows = db.scalars(select(m.Payment).where(m.Payment.user_id == user.id, m.Payment.purpose == "order",
                                              m.Payment.status != "paid").order_by(m.Payment.id.desc())).all()
    p = next((x for x in rows if any(o.id == oid for o in pay.payment_orders(db, x)) and pay.payable(db, x)), None)
    if not p or p.provider not in pay.card_methods():
        flash(request, "Bu buyurtmani to'lab bo'lmaydi", "err")
        return redirect("/app/yozilishlarim#buyurtmalar")
    request.session["pay_back"] = request.session["pay_next"] = "/app/yozilishlarim#buyurtmalar"
    return redirect(pay.checkout_url(p))


# ---------------- Teri testi ----------------
QUESTIONS = [
    ("Yuzingizni yuvganingizdan 2 soat o'tgach teringiz qanday bo'ladi?",
     [("Tortilib qoladi", "Quruqlik, ba'zan qipiqlanadi", "Quruq"), ("Peshona va burun yaltiraydi", "Yonoqlar esa normal", "Aralash"),
      ("Hamma joyi yaltiraydi", "Yog'li, teshikchalar katta", "Yog'li"), ("Qizarib, qichishadi", "Sezgir teri", "Sezgir")]),
    ("Kun oxirida yuzingiz qanday ko'rinadi?",
     [("Xira va quruq", "", "Quruq"), ("Faqat T-zona yaltiraydi", "", "Aralash"), ("Butunlay yaltiraydi", "", "Yog'li"), ("Qizil dog'lar chiqadi", "", "Sezgir")]),
    ("Teshikchalaringiz (poralar) qanday?",
     [("Deyarli ko'rinmaydi", "", "Quruq"), ("Burun atrofida ko'rinadi", "", "Aralash"), ("Hamma joyda katta", "", "Yog'li"), ("O'rtacha, lekin teri ta'sirchan", "", "Sezgir")]),
    ("Toshmalar qanchalik tez-tez chiqadi?",
     [("Juda kam", "", "Quruq"), ("Ba'zan, T-zonada", "", "Aralash"), ("Tez-tez", "", "Yog'li"), ("Yangi kremdan keyin", "", "Sezgir")]),
    ("Yangi krem surtganingizda nima bo'ladi?",
     [("Tez shimiladi, yana kerak bo'ladi", "", "Quruq"), ("Ba'zi joylarda yog'li", "", "Aralash"), ("Yog'li qatlam qoladi", "", "Yog'li"), ("Achishadi yoki qizaradi", "", "Sezgir")]),
    ("Quyoshda teringiz qanday bo'ladi?",
     [("Qipiqlanadi", "", "Quruq"), ("Oddiy", "", "Aralash"), ("Ko'proq yaltiraydi", "", "Yog'li"), ("Tez kuyadi, qizaradi", "", "Sezgir")]),
]


@router.get("/teri-test")
def skin_test(request: Request, s: int = 0, db: Session = Depends(get_db), user=Depends(C)):
    answers = request.session.get("skin_answers", [])
    if s == 0 and request.query_params.get("s") is None:
        answers = []
        request.session["skin_answers"] = []
    if s >= len(QUESTIONS):
        return redirect("/app/teri-test/natija")
    return render(request, "client/skin_test.html", db, user, "", step=s, total=len(QUESTIONS),
                  question=QUESTIONS[s], answers=answers)


@router.post("/teri-test")
def skin_test_answer(request: Request, s: int = Form(...), a: int = Form(...), user=Depends(C)):
    answers = request.session.get("skin_answers", [])[:s]
    answers.append(a)
    request.session["skin_answers"] = answers
    return redirect(f"/app/teri-test?s={s + 1}" if s + 1 < len(QUESTIONS) else "/app/teri-test/natija")


@router.get("/teri-test/natija")
def skin_result(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    answers = request.session.get("skin_answers", [])
    if len(answers) < len(QUESTIONS):
        return redirect("/app/teri-test")
    votes = {}
    for qi, ai in enumerate(answers):
        t = QUESTIONS[qi][1][ai][2]
        votes[t] = votes.get(t, 0) + 1
    result = max(votes, key=votes.get)
    user.skin_type = result
    db.commit()
    products = db.scalars(sv.shop_products().where(or_(
        m.Product.skin_types.ilike(f"%{result}%"), m.Product.skin_types == "Hammasi"))).all()[:4]
    return render(request, "client/skin_result.html", db, user, "", result=result, products=products)


# ---------------- Kosmetolog ----------------
def free_questions_left(db, user, plan):
    if not sv.has_premium(plan):
        return 0
    start = datetime.combine(date.today().replace(day=1), datetime.min.time())
    used = db.scalar(select(func.count(m.ChatMessage.id)).where(
        m.ChatMessage.client_id == user.id, m.ChatMessage.from_client == True,  # noqa
        m.ChatMessage.paid_extra == False, m.ChatMessage.created_at >= start)) or 0  # noqa
    return max(0, 1 - used)


@router.get("/kosmetolog")
def cosmetologist(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    plan = sv.user_plan(db, user)
    msgs = db.scalars(select(m.ChatMessage).where(m.ChatMessage.client_id == user.id).order_by(m.ChatMessage.id)).all()
    return render(request, "client/chat.html", db, user, "kosmetolog", msgs=msgs, sub=sv.active_subscription(db, user),
                  left=free_questions_left(db, user, plan), premium=sv.has_premium(plan),
                  extra_price=sv.EXTRA_QUESTION_PRICE)


@router.post("/kosmetolog")
async def cosmetologist_send(request: Request, text: str = Form(""), image: UploadFile | None = File(None),
                             db: Session = Depends(get_db), user=Depends(C)):
    plan = sv.user_plan(db, user)
    if not sv.has_premium(plan):
        flash(request, "Kosmetolog maslahati Premium tarifda mavjud", "err")
        return redirect("/app/obuna")
    path = await sv.save_upload(image) if image else ""
    if not text.strip() and not path:
        return redirect("/app/kosmetolog")
    left = free_questions_left(db, user, plan)
    last = db.scalar(select(m.ChatMessage).where(m.ChatMessage.client_id == user.id).order_by(m.ChatMessage.id.desc()))
    # bitta savol ichidagi qo'shimcha xabarlar (javob kelmaguncha) hisoblanmaydi
    continuing = last is not None and last.from_client and (datetime.now() - last.created_at) < timedelta(hours=1)
    paid_extra = False
    if left <= 0 and not continuing:
        if not pay.card_methods():
            flash(request, "Bu oy bepul savol tugagan. Keyingi oy yana so'rashingiz mumkin.", "info")
            return redirect("/app/kosmetolog")
        p = pay.create_payment(db, user, "question", sv.EXTRA_QUESTION_PRICE, "Kosmetologga qo'shimcha savol", pay.card_methods()[0],
                                 meta=text.strip()[:290])
        request.session["pay_back"] = "/app/kosmetolog"
        request.session["pay_next"] = "/app/kosmetolog"
        flash(request, "Bu oy bepul savol tugagan. Qo'shimcha savol — 15 000 so'm", "info")
        return redirect(pay.checkout_url(p))
    if continuing:
        paid_extra = last.paid_extra or (left <= 0)
    db.add(m.ChatMessage(client_id=user.id, from_client=True, text=text.strip(), image=path, paid_extra=paid_extra))
    db.commit()
    return redirect("/app/kosmetolog")


# ---------------- To'y paketi ----------------
WEDDING_CATS = ["Kelin xizmatlari", "Soch", "Makiyaj", "Manikyur", "Qosh", "Kiprik",
                "Kelin bezash", "Qosh-kiprik"]  # oxirgi ikkitasi — eski nomlar
WEDDING_TIMES = ["07:00", "08:00", "09:00", "10:00", "11:00", "13:00"]  # kelinga salon ochilishidan oldin ham mumkin


@router.get("/toy")
def wedding(request: Request, salon: int = 0, tur: str = "kelin", db: Session = Depends(get_db), user=Depends(C)):
    salons = db.scalars(select(m.Salon).where(m.Salon.status == "active", m.Salon.id.in_(
        select(m.Service.salon_id).where(m.Service.category.in_(WEDDING_CATS), m.Service.active == True)))).all()  # noqa: E712
    s = next((x for x in salons if x.id == salon), salons[0] if salons else None)
    services = [x for x in (s.services if s else []) if x.active and x.category in WEDDING_CATS]
    plan = sv.user_plan(db, user)
    return render(request, "client/wedding.html", db, user, "toy", salons=salons, s=s, services=services, tur=tur,
                  premium=sv.has_premium(plan), pct=(sv.member_pct(plan, s, services[0]) if s and services else 0),
                  pcts={x.id: sv.member_pct(plan, s, x) for x in services}, times=WEDDING_TIMES,
                  min_day=(date.today() + timedelta(days=1)).isoformat())


@router.post("/toy")
async def wedding_book(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    r = need_subscription(request, db, user)
    if r:
        return r
    form = await request.form()
    s = db.get(m.Salon, sv.to_int(form.get("salon_id")))
    if not s or s.status != "active":
        return redirect("/app/toy")
    ids = [sv.to_int(i) for i in form.getlist("services")]
    group = sv.to_int(form.get("group"), 1, 1, 15)
    try:
        day = date.fromisoformat(form.get("day"))
    except (TypeError, ValueError):
        flash(request, "To'y sanasini tanlang", "err")
        return redirect(f"/app/toy?salon={s.id}")
    if not ids or day <= date.today():
        flash(request, "Kamida bitta xizmat va kelajakdagi sanani tanlang", "err")
        return redirect(f"/app/toy?salon={s.id}")
    plan = sv.user_plan(db, user)
    hm = form.get("time") or "08:00"
    if hm not in WEDDING_TIMES:
        flash(request, "Boshlanish vaqtini ro'yxatdan tanlang", "err")
        return redirect(f"/app/toy?salon={s.id}")
    t = first = sv.parse_hm(hm)
    total_price, total_disc, created = 0, 0, []
    for sid in ids:
        x = db.get(m.Service, sid)
        if not x or x.salon_id != s.id or not x.active:
            continue
        ms = sv.salon_master(db, s)
        pct = sv.member_pct(plan, s, x)
        if group >= 4:
            pct += 10
        price = x.price * group
        disc = round(price * pct / 100 / 1000) * 1000
        b = m.Booking(client_id=user.id, salon_id=s.id, master_id=ms.id, service_id=x.id, day=day, start=t,
                      end=sv.add_minutes(t, x.duration), price=price, discount=disc, final_price=price - disc,
                      kind="wedding", group_size=group, note=f"To'y paketi · {form.get('tur', 'kelin')}", status="pending")
        created.append(b)
        total_price += price
        total_disc += disc
        t = sv.add_minutes(t, x.duration)
    if not created:
        return redirect("/app/toy")
    deposit = round((total_price - total_disc) * 0.2)
    created[0].deposit = deposit if pay.card_methods() else 0
    with sv.booking_lock:
        taken = t <= first or sv.is_busy(db, s.id, day, first, t)  # t — oxirgi xizmat tugashi
        if not taken:
            db.add_all(created)
            db.flush()
            sv.notify(db, s.owner_id, f"To'y paketi band qilindi: {user.full_name}, {sv.dayname(day)}, {group} kishi")
            db.commit()
    if taken:
        flash(request, "Bu vaqtda salon band. Boshqa kun yoki vaqtni tanlang", "err")
        return redirect(f"/app/toy?salon={s.id}")
    if not pay.card_methods():
        return redirect(f"/app/tasdiq/{created[0].id}")
    p = pay.create_payment(db, user, "deposit", deposit, f"To'y paketi oldindan to'lov · {s.name}", pay.card_methods()[0],
                           ref_id=created[0].id)
    request.session["pay_back"] = "/app/toy"
    request.session["pay_next"] = f"/app/tasdiq/{created[0].id}"
    return redirect(pay.checkout_url(p))


# ---------------- Obuna ----------------
@router.get("/obuna")
def subscription(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    sub = sv.active_subscription(db, user)
    days_left = (sub.expires_at - datetime.now()).days + 1 if sub else 0
    last = None if sub else db.scalar(select(m.Subscription).where(m.Subscription.user_id == user.id)
                                      .order_by(m.Subscription.expires_at.desc(), m.Subscription.id.desc()))
    return render(request, "client/subscription.html", db, user, "obuna", sub=sub, days_left=days_left,
                  revoked=last if last and last.revoked_at else None)


@router.post("/obuna")
def subscription_pay(request: Request, method: str = Form("click"), db: Session = Depends(get_db), user=Depends(C)):
    if method not in pay.card_methods():
        flash(request, pay.NO_CARD, "err")
        return redirect("/app/obuna")
    amount = sv.PLAN_PRICES["premium"]
    days = sv.PLAN_DAYS
    p = pay.create_payment(db, user, "subscription", amount, f"Azima obuna · {days} kun", method,
                           meta=f"plan=premium;days={days}")
    request.session["pay_back"] = "/app/obuna"
    request.session["pay_next"] = "/app"
    return redirect(pay.checkout_url(p))


@router.post("/obuna/sorov")
def subscription_ask(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    """Karta to'lovi ulanmagan paytda: mijoz so'raydi, admin bog'lanib Premium'ni o'zi yoqadi."""
    key = f"premium_ask:{user.id}"
    if sv.user_plan(db, user) != "premium" and sv.get_setting(db, key) != date.today().isoformat():
        sv.set_setting(db, key, date.today().isoformat())
        sv.notify_admins(db, f"Premium so'rayapti: {user.full_name}\nTelefon: {sv.pretty_phone(user.phone)}", user)
        db.commit()
    flash(request, "So'rovingiz adminga yetdi. Tez orada siz bilan bog'lanamiz.", "ok")
    return redirect("/app/obuna")


@router.post("/obuna/avto")
def subscription_auto(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    sub = sv.active_subscription(db, user)
    if sub:
        sub.auto_renew = not sub.auto_renew
        db.commit()
        flash(request, "Avtomatik yangilash " + ("yoqildi" if sub.auto_renew else "o'chirildi"), "info")
    return redirect("/app/obuna")


# ---------------- Bonus ----------------
@router.get("/bonus")
def bonus(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    txs = db.scalars(select(m.BonusTx).where(m.BonusTx.user_id == user.id).order_by(m.BonusTx.id.desc()).limit(30)).all()
    earned = db.scalar(select(func.coalesce(func.sum(m.BonusTx.amount), 0)).where(
        m.BonusTx.user_id == user.id, m.BonusTx.amount > 0)) or 0
    (lvl_from, lvl, lvl_pct), nxt = sv.bonus_level(earned)
    invited = db.scalars(select(m.User).where(m.User.referred_by_id == user.id)).all()
    paying = sum(1 for u in invited if sv.user_plan(db, u) in ("oddiy", "premium"))
    month_start = date.today().replace(day=1)
    month_count = db.scalar(select(func.count(m.Booking.id)).where(
        m.Booking.client_id == user.id, m.Booking.day >= month_start,
        m.Booking.status.in_(["confirmed", "done", "arrived", "pending"]))) or 0
    progress = 100 if not nxt else int((earned - lvl_from) * 100 / max(1, nxt[0] - lvl_from))
    return render(request, "client/bonus.html", db, user, "bonus", txs=txs, lvl=lvl, nxt=nxt, earned=earned,
                  progress=progress, invited=len(invited), paying=paying, month_count=month_count)


# ---------------- Profil ----------------
@router.get("/profil")
def profile(request: Request, edit: int = 0, db: Session = Depends(get_db), user=Depends(C)):
    sub = sv.active_subscription(db, user)
    visits = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.client_id == user.id,
                                                              m.Booking.status.in_(["done", "confirmed", "pending", "arrived"])))
    saved = (db.scalar(select(func.coalesce(func.sum(m.Booking.discount), 0)).where(
        m.Booking.client_id == user.id, m.Booking.status.notin_(["cancelled", "rejected"]))) or 0) + \
        (db.scalar(select(func.coalesce(func.sum(m.Order.member_saving), 0)).where(
            m.Order.client_id == user.id, m.Order.status != "cancelled")) or 0)
    saved_salons = [db.get(m.Salon, i) for i in request.session.get("saved", [])]
    return render(request, "client/profile.html", db, user, "profil", sub=sub, visits=visits, saved=saved,
                  edit=edit, district=user.district or sv.DEFAULT_DISTRICT,
                  district_items=[(d, d, "map") for d in sv.DISTRICT_REGION], saved_salons=[s for s in saved_salons if s])


@router.post("/profil")
def profile_save(request: Request, first_name: str = Form(...), last_name: str = Form(""), district: str = Form(""),
                 address: str = Form(""), birth_date: str = Form(""), db: Session = Depends(get_db), user=Depends(C)):
    user.first_name, user.last_name = first_name.strip(), last_name.strip()
    user.address, user.birth_date = address.strip(), birth_date
    if district in sv.DISTRICT_REGION:
        user.district, user.region = district, sv.DISTRICT_REGION[district]
    db.commit()
    flash(request, "Ma'lumotlar saqlandi", "ok")
    return redirect("/app/profil")


# ---------------- Salon ochish (bepul ariza) ----------------
@router.get("/salon-ochish")
def salon_apply(request: Request, db: Session = Depends(get_db), user=Depends(C)):
    if user.role == m.SALON_OWNER:
        return redirect("/salon")
    return render(request, "client/salon_apply.html", db, user, "profil", districts=list(sv.DISTRICT_REGION),
                  district=user.district or sv.DEFAULT_DISTRICT)


@router.post("/salon-ochish")
def salon_apply_send(request: Request, name: str = Form(""), district: str = Form(""), address: str = Form(""),
                     db: Session = Depends(get_db), user=Depends(C)):
    if user.role == m.SALON_OWNER:
        return redirect("/salon")
    name, address = " ".join(name.split())[:100], address.strip()[:200]
    problem = ""
    if user.role == m.SELLER:
        problem = "Siz do'kon egasisiz. Salon uchun boshqa raqamdan ro'yxatdan o'ting"
    elif sv.owner_salon(db, user.id):  # admin rolni olib qo'ygan
        problem = "Saloningiz bloklangan. Admin bilan bog'laning"
    elif not name or not address or district not in sv.DISTRICT_REGION:
        problem = "Salon nomi, tuman va manzilni to'ldiring"
    if problem:
        flash(request, problem, "err")
        return redirect("/app/salon-ochish")
    user.district, user.region = district, sv.DISTRICT_REGION[district]
    sv.new_salon(db, user, "pending", name=name, address=address)
    user.role = m.SALON_OWNER
    sv.notify_admins(db, f"Yangi salon arizasi: «{name}», {district}\n{user.full_name}, {sv.pretty_phone(user.phone)}", user)
    db.commit()
    flash(request, "Ariza yuborildi. Endi xizmat va narxlaringizni kiriting.", "ok")
    return redirect("/salon")


@router.post("/profil/sozlama")
def profile_setting(request: Request, key: str = Form(...), db: Session = Depends(get_db), user=Depends(C)):
    if key in ("notify_reminders", "notify_promos", "hide_photo"):
        setattr(user, key, not getattr(user, key))
        db.commit()
    return redirect("/app/profil")
