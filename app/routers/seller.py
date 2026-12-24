from datetime import date, datetime, timedelta
from fastapi import APIRouter, Request, Depends, Form, UploadFile
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv, payments as pay
from ..web import render, redirect, flash, require

router = APIRouter(prefix="/sotuvchi")
S = require(m.SELLER)

TABS = {"yangi": ["new"], "yolda": ["accepted", "shipping"], "yetkazildi": ["delivered"], "bekor": ["cancelled"]}


def new_orders(db: Session, user) -> int:
    return db.scalar(select(func.count(m.Order.id)).where(m.Order.seller_id == user.id, m.Order.status == "new")) or 0


sales = sv.order_sales


def growth(now: int, before: int):
    return round((now - before) * 100 / before) if before else None


@router.get("")
def orders(request: Request, tab: str = "yangi", q: str = "", db: Session = Depends(get_db), user=Depends(S)):
    pay.expire_orders(db)
    tab = tab if tab in TABS else "yangi"
    every = db.scalars(select(m.Order).where(m.Order.seller_id == user.id).order_by(m.Order.id.desc())).all()
    counts = {k: sum(o.status in v for o in every) for k, v in TABS.items()}
    rows = [o for o in every if o.status in TABS[tab]]
    needle = q.strip().lower().lstrip("#")
    if needle:
        rows = [o for o in rows if needle in " ".join(
            [str(o.id), o.client.full_name, o.client.phone] + [it.product.name for it in o.items]).lower()]
    month = date.today().replace(day=1)
    prev = (month - timedelta(days=1)).replace(day=1)
    live = [o for o in every if o.status != "cancelled"]
    done = [o for o in every if o.status == "delivered"]
    in_month = lambda xs, start: [o for o in xs if (o.created_at.year, o.created_at.month) == (start.year, start.month)]
    stats = {
        "new_g": growth(len(in_month(live, month)), len(in_month(live, prev))),
        "done_g": growth(len(in_month(done, month)), len(in_month(done, prev))),
        "sum_g": growth(sum(map(sales, in_month(done, month))), sum(map(sales, in_month(done, prev)))),
        "total": sum(map(sales, done)),
        "today": sum(sales(o) for o in live if o.created_at.date() == date.today() and (o.paid or o.method == "naqd")),
    }
    low = db.scalars(select(m.Product).where(m.Product.seller_id == user.id, m.Product.status == "active",
                                             m.Product.stock <= 3)).all()
    return render(request, "seller/orders.html", db, user, "buyurtmalar", rows=rows, tab=tab, q=q, counts=counts,
                  stats=stats, low=low, today=date.today(), new_count=counts["yangi"])


@router.post("/buyurtma/{oid}/{action}")
def order_action(oid: int, action: str, request: Request, db: Session = Depends(get_db), user=Depends(S)):
    o = db.get(m.Order, oid)
    if not o or o.seller_id != user.id:
        return redirect("/sotuvchi")
    nxt = {"qabul": ("new", "accepted", "Buyurtmangiz qabul qilindi"), "yolga": ("accepted", "shipping", "Buyurtmangiz yo'lda"),
           "yetkazildi": ("shipping", "delivered", "Buyurtmangiz yetkazildi"), "bekor": (None, "cancelled", "Buyurtmangiz bekor qilindi")}
    if action not in nxt:
        return redirect("/sotuvchi")
    need, new, text = nxt[action]
    if action == "qabul" and o.method != "naqd" and not o.paid:
        flash(request, "Karta to'lovi hali tushmagan. To'lov kelgach qabul qilasiz.", "err")
        return redirect("/sotuvchi")
    moved = sv.cancel_order(db, o, ("new", "accepted", "shipping")) if new == "cancelled" else sv.move_order(db, o, (need,), new)
    if not moved:
        db.rollback()
        return redirect("/sotuvchi")
    if new == "cancelled" and o.paid and o.method != "naqd" and o.total > 0:
        o.refund = "due"
        sv.notify_admins(db, f"Buyurtma #{o.id} bekor bo'ldi: mijozga {sv.money(o.total)} so'm qaytarish kerak", o.client)
    if new == "delivered":
        o.paid = True
        sv.close_order(o)
        plan = sv.user_plan(db, o.client)
        pct = 7 if sv.has_premium(plan) else sv.BONUS_PCT
        sv.add_bonus(db, o.client, round((o.total - o.delivery_fee) * pct / 100), f"Buyurtma #{o.id}")
    sv.notify(db, o.client_id, f"{text} (#{o.id})")
    db.commit()
    return redirect("/sotuvchi?tab=" + {"accepted": "yolda", "shipping": "yolda", "delivered": "yetkazildi",
                                         "cancelled": "bekor"}.get(new, "yangi"))


@router.get("/mahsulotlar")
def products(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    rows = db.scalars(select(m.Product).where(m.Product.seller_id == user.id, m.Product.status != "deleted")
                      .order_by(m.Product.id.desc())).all()
    return render(request, "seller/products.html", db, user, "mahsulotlar", rows=rows, categories=sv.product_categories(db, user.id),
                  skin_types=sv.product_skin_types(db, user.id), new_count=new_orders(db, user))


@router.post("/mahsulotlar")
async def product_add(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    f = await request.form()

    def num(k):
        try:
            return int(str(f.get(k, "0")).replace(" ", ""))
        except ValueError:
            return 0
    price, mprice = num("price"), num("member_price") or num("price")
    if not f.get("name") or price <= 0:
        flash(request, "Nomi va narxini kiriting", "err")
        return redirect("/sotuvchi/mahsulotlar")
    category = (f.get("category") or "").strip()
    if category == "__new":
        category = " ".join((f.get("new_category") or "").split())[:40]
        if not category:
            flash(request, "Yangi kategoriya nomini kiriting", "err")
            return redirect("/sotuvchi/mahsulotlar")
        category = next((c for c in sv.product_categories(db, user.id) if c.lower() == category.lower()), category)
    skin = (f.get("skin") or "").strip()
    if skin == "__new":
        skin = " ".join((f.get("new_skin") or "").replace(",", " ").split())[:40]
        if not skin:
            flash(request, "Yangi teri turi nomini kiriting", "err")
            return redirect("/sotuvchi/mahsulotlar")
        skin = next((c for c in sv.product_skin_types(db, user.id) if c.lower() == skin.lower()), skin)
    cert = await sv.save_upload(f.get("certificate")) if getattr(f.get("certificate"), "filename", "") else ""
    if not cert:
        flash(request, "Asl mahsulot sertifikati majburiy", "err")
        return redirect("/sotuvchi/mahsulotlar")
    files = f.getlist("images")
    saved = []
    for fi in files:
        if getattr(fi, "filename", ""):
            path = await sv.save_upload(fi)
            if path:
                saved.append(path)
    main_img = saved[0] if saved else ""
    p = m.Product(seller_id=user.id, name=f.get("name").strip(), brand=(f.get("brand") or "").strip(),
                  category=category or sv.PRODUCT_CATEGORIES[0], price=price, member_price=min(mprice, price), stock=num("stock"),
                  skin_types=skin or "Hammasi", description=(f.get("description") or "").strip(),
                  usage=(f.get("usage") or "").strip(), expiry=(f.get("expiry") or "").strip(),
                  image=main_img, certificate=cert, status="pending")
    db.add(p)
    db.flush()
    for i, path in enumerate(saved):
        db.add(m.ProductImage(product_id=p.id, path=path, position=i))
    db.commit()
    flash(request, "Mahsulot admin tekshiruviga yuborildi", "ok")
    return redirect("/sotuvchi/mahsulotlar")


@router.post("/mahsulotlar/{pid}")
def product_update(pid: int, request: Request, stock: int = Form(...), price: int = Form(...), member_price: int = Form(...),
                   db: Session = Depends(get_db), user=Depends(S)):
    p = db.get(m.Product, pid)
    if p and p.seller_id == user.id and p.status != "deleted":
        p.stock, p.price, p.member_price = max(0, stock), max(1, price), max(1, min(member_price, price))
        db.commit()
        flash(request, "Yangilandi", "ok")
    return redirect("/sotuvchi/mahsulotlar")


@router.post("/mahsulotlar/{pid}/ochir")
def product_delete(pid: int, request: Request, db: Session = Depends(get_db), user=Depends(S)):
    p = db.get(m.Product, pid)
    if p and p.seller_id == user.id:
        p.status = "deleted"  # eski buyurtmalar tarixi uchun yozuv qoladi
        db.commit()
        flash(request, "Mahsulot o'chirildi", "ok")
    return redirect("/sotuvchi/mahsulotlar")


@router.post("/mahsulotlar/{pid}/yashir")
def product_hide(pid: int, db: Session = Depends(get_db), user=Depends(S)):
    p = db.get(m.Product, pid)
    if p and p.seller_id == user.id and p.status in ("active", "hidden"):
        p.status = "hidden" if p.status == "active" else "active"
        db.commit()
    return redirect("/sotuvchi/mahsulotlar")


@router.get("/mijozlar")
def customers(request: Request, q: str = "", db: Session = Depends(get_db), user=Depends(S)):
    people = {}
    for o in db.scalars(select(m.Order).where(m.Order.seller_id == user.id, m.Order.status != "cancelled")
                        .order_by(m.Order.id.desc())):
        c = people.setdefault(o.client_id, dict(u=o.client, n=0, spent=0, last=o.created_at, items={}))
        c["n"] += 1
        if o.status == "delivered":
            c["spent"] += sales(o)
        for it in o.items:
            c["items"][it.product.name] = c["items"].get(it.product.name, 0) + it.qty
    rows, needle = list(people.values()), q.strip().lower()
    for c in rows:
        c["fav"] = max(c["items"], key=c["items"].get) if c["items"] else "—"
    repeat, total = sum(c["n"] > 1 for c in rows), len(rows)
    if needle:
        rows = [c for c in rows if needle in (c["u"].full_name + " " + c["u"].phone).lower()]
    return render(request, "seller/customers.html", db, user, "mijozlar", rows=rows, q=q, total=total, repeat=repeat,
                  spent=sum(c["spent"] for c in people.values()), new_count=new_orders(db, user))


@router.get("/profil")
def shop_profile(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    shop = sv.ensure_shop(db, user)
    db.commit()
    per = sv.month_period("")
    sv.charge_monthly(db, shop)
    return render(request, "seller/shop.html", db, user, "dokonim", shop=shop, per=per, terms=sv.shop_terms(shop),
                  mo=sv.shop_report(db, shop, per["start"], per["end"]), kinds=sv.SHOP_KINDS,
                  new_count=new_orders(db, user))


@router.post("/profil")
async def shop_save(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    f, shop = await request.form(), sv.ensure_shop(db, user)
    if not (f.get("cash_on") or f.get("card_on")):
        flash(request, "Kamida bitta to'lov usulini yoqing", "err")
        return redirect("/sotuvchi/profil")
    await sv.fill_shop(shop, f)
    user.shop_name = shop.name
    db.commit()
    flash(request, "Do'kon ma'lumotlari saqlandi", "ok")
    return redirect("/sotuvchi/profil")


@router.get("/hisob")
def account(request: Request, oy: str = "", db: Session = Depends(get_db), user=Depends(S)):
    shop, per = sv.ensure_shop(db, user), sv.month_period(oy)
    db.commit()
    sv.charge_monthly(db, shop)
    return render(request, "seller/account.html", db, user, "hisob", shop=shop, per=per, terms=sv.shop_terms(shop),
                  mo=sv.shop_report(db, shop, per["start"], per["end"]), new_count=new_orders(db, user))


@router.post("/hisob/tolash")
def pay_debt(request: Request, method: str = Form(""), db: Session = Depends(get_db), user=Depends(S)):
    shop = sv.ensure_shop(db, user)
    db.commit()
    debt = -sv.shop_balance(db, shop)
    if debt <= 0 or method not in pay.card_methods():
        flash(request, "Qarzingiz yo'q" if debt <= 0 else pay.NO_CARD, "err")
        return redirect("/sotuvchi/hisob")
    p = pay.create_payment(db, user, "shop_fee", debt, f"Do'kon to'lovi · {shop.name}"[:200], method, ref_id=shop.id)
    request.session["pay_back"] = request.session["pay_next"] = "/sotuvchi/hisob"
    return redirect(pay.checkout_url(p))
