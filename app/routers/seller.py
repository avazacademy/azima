from datetime import date
from fastapi import APIRouter, Request, Depends, Form, UploadFile
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv, payments as pay
from ..web import render, redirect, flash, require

router = APIRouter(prefix="/sotuvchi")
S = require(m.SELLER)

TABS = {"yangi": "new", "tasdiq": "accepted", "yolda": "shipping", "yetkazildi": "delivered", "bekor": "cancelled"}
SHOWN = 100


def new_orders(db: Session, user) -> int:
    return db.scalar(select(func.count(m.Order.id)).where(m.Order.seller_id == user.id, m.Order.status == "new")) or 0


sales = sv.order_sales


@router.get("")
def orders(request: Request, tab: str = "yangi", q: str = "", db: Session = Depends(get_db), user=Depends(S)):
    pay.expire_orders(db)
    O, tab = m.Order, tab if tab in TABS else "yangi"
    n = dict(db.execute(select(O.status, func.count(O.id)).where(O.seller_id == user.id).group_by(O.status)).all())
    counts = {k: n.get(v, 0) for k, v in TABS.items()}
    found = select(O).where(O.seller_id == user.id, O.status == TABS[tab]).order_by(O.id if tab in ("tasdiq", "yolda") else O.id.desc())
    needle = q.strip().lower().lstrip("#")
    if needle:
        digits = "".join(ch for ch in needle if ch.isdigit())
        rows = [o for o in db.scalars(found).all() if needle in " ".join(
            [str(o.id), o.client.full_name] + [it.product.name for it in o.items]).lower() or (len(digits) > 2 and digits in o.client.phone)]
    else:
        rows = db.scalars(found.limit(SHOWN + 1)).all()
    low = db.scalars(select(m.Product).where(m.Product.seller_id == user.id, m.Product.status == "active",
                                             m.Product.stock <= 3)).all()
    last = db.scalar(select(func.max(O.id)).where(O.seller_id == user.id, O.status == "new",
                                                  (O.paid == True) | (O.method == "naqd"))) or 0  # noqa: E712
    return render(request, "seller/orders.html", db, user, "buyurtmalar", rows=rows[:SHOWN], more=len(rows) > SHOWN, tab=tab, q=q,
                  counts=counts, low=low, last=last, today=date.today(), new_count=counts["yangi"])


@router.post("/buyurtma/{oid}/{action}")
def order_action(oid: int, action: str, request: Request, boglandi: int = Form(0), sabab: str = Form(""),
                 db: Session = Depends(get_db), user=Depends(S)):
    o, sabab = db.get(m.Order, oid), " ".join(sabab.split())[:200]
    if not o or o.seller_id != user.id:
        return redirect("/sotuvchi")
    back = "/sotuvchi?tab=" + next((k for k, v in TABS.items() if v == o.status), "yangi")
    pickup, no = o.delivery == "pickup", f"Buyurtmangiz #{o.id}"
    where = o.pickup_salon.name if pickup and o.pickup_salon else user.shop_name
    steps = {"qabul": (("new",), "accepted", f"{no} tasdiqlandi, " + (f"tayyor bo'lgach xabar beramiz. Olib ketish joyi: {where}." if pickup
                                                                       else "tez orada yetib boradi.")),
             "yolga": (("accepted",), "shipping", f"{no} " + (f"tayyor, olib ketishingiz mumkin: {where}." if pickup else "yo'lga chiqdi.")),
             "ortga": (("shipping",), "accepted", ""),
             "yetkazildi": (("accepted", "shipping"), "delivered", f"{no} topshirildi. Xaridingiz uchun rahmat!"),
             "bekor": (sv.OPEN_ORDER, "cancelled", f"{no} bekor qilindi. Sababi: {sabab}")}
    if action not in steps:
        return redirect(back)
    allowed, new, text = steps[action]
    problem = ""
    if action == "qabul" and o.method != "naqd" and not o.paid:
        problem = "Karta to'lovi hali tushmagan. To'lov kelgach tasdiqlaysiz."
    elif action == "qabul" and not boglandi:
        problem = "Avval mijoz bilan bog'laning, keyin tasdiqlang"
    elif action == "bekor" and len(sabab) < 3:
        problem = "Bekor qilish sababini yozing"
    if problem:
        flash(request, problem, "err")
        return redirect(back)
    if not (sv.cancel_order(db, o, allowed) if new == "cancelled" else sv.move_order(db, o, allowed, new)):
        db.rollback()
        flash(request, "Bu buyurtma holati allaqachon o'zgargan", "err")
        return redirect(back)
    if new == "cancelled":
        o.cancel_reason = sabab
        if o.paid and o.method != "naqd" and o.total > 0:
            o.refund = "due"
            text += f"\n{sv.money(o.total)} so'm sizga qaytariladi."
            sv.notify_admins(db, f"Buyurtma #{o.id} bekor bo'ldi: mijozga {sv.money(o.total)} so'm qaytarish kerak", o.client)
    if new == "delivered":
        o.paid = True
        sv.close_order(o)
        plan = sv.user_plan(db, o.client)
        pct = 7 if sv.has_premium(plan) else sv.BONUS_PCT
        sv.add_bonus(db, o.client, round((o.total - o.delivery_fee) * pct / 100), f"Buyurtma #{o.id}")
    if text:
        sv.notify(db, o.client_id, text)
    db.commit()
    flash(request, f"#{o.id}: {o.state_name}" + (". Mijozga xabar yuborildi" if text else ""), "ok")
    return redirect("/sotuvchi?tab=" + next(k for k, v in TABS.items() if v == new))


@router.get("/mahsulotlar")
def products(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    rows = db.scalars(select(m.Product).where(m.Product.seller_id == user.id, m.Product.status != "deleted")
                      .order_by(m.Product.id.desc())).all()
    return render(request, "seller/products.html", db, user, "mahsulotlar", rows=rows, categories=sv.product_categories(db, user.id),
                  skin_types=sv.shop_list(db, user.id, "skin"), new_count=new_orders(db, user))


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
        category = sv.clean_category(f.get("new_category"))
        if not category:
            flash(request, "Yangi kategoriya nomini kiriting", "err")
            return redirect("/sotuvchi/mahsulotlar")
    skin = (f.get("skin") or "").strip()
    if skin == "__new":
        skin = sv.clean_category((f.get("new_skin") or "").replace(",", " "))
        if not skin:
            flash(request, "Yangi teri turi nomini kiriting", "err")
            return redirect("/sotuvchi/mahsulotlar")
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
    if f.get("category") == "__new":  # ro'yxatga faqat mahsulot saqlansa tushadi
        category = sv.add_to_shop_list(db, user.id, "cat", category)
    if f.get("skin") == "__new":
        skin = sv.add_to_shop_list(db, user.id, "skin", skin)
    p = m.Product(seller_id=user.id, name=f.get("name").strip(), brand=(f.get("brand") or "").strip(),
                  category=category[:40] or sv.product_categories(db, user.id)[0], price=price, member_price=min(mprice, price), stock=num("stock"),
                  skin_types=skin[:80] or sv.ALL_SKIN, description=(f.get("description") or "").strip(),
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
                   category: str = Form(""), skin: str = Form(""), db: Session = Depends(get_db), user=Depends(S)):
    p = db.get(m.Product, pid)
    if p and p.seller_id == user.id and p.status != "deleted":
        if category in sv.product_categories(db, user.id):
            p.category = category
        if skin in sv.shop_list(db, user.id, "skin"):
            p.skin_types = skin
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


# ---------------- Kategoriyalar va teri turlari ----------------
LISTS = {"kategoriyalar": dict(kind="cat", title="Kategoriyalar", one="Kategoriya", icon="tag", new="Yangi kategoriyalar", fixed=[], locked=[],
                               ph="Lab parvarishi\nQuyoshdan himoya\nVitaminlar"),
         "teri-turlari": dict(kind="skin", title="Teri turlari", one="Teri turi", icon="leaf", new="Yangi teri turlari", fixed=sv.SKIN_TYPES,
                              locked=[sv.ALL_SKIN], ph="Muammoli\nYetuk\nAllergiyaga moyil")}


def which(request: Request) -> tuple[str, dict]:
    page = request.url.path.split("/")[2]
    return "/sotuvchi/" + page, LISTS[page]


@router.get("/kategoriyalar")
@router.get("/teri-turlari")
def names_page(request: Request, db: Session = Depends(get_db), user=Depends(S)):
    url, L = which(request)
    return render(request, "seller/categories.html", db, user, url.split("/")[-1], rows=sv.shop_list(db, user.id, L["kind"]), L=L, url=url,
                  used=sv.shop_list_used(db, user.id, L["kind"]), new_count=new_orders(db, user))


@router.post("/kategoriyalar")
@router.post("/teri-turlari")
def names_add(request: Request, names: str = Form(""), db: Session = Depends(get_db), user=Depends(S)):
    """Bir yo'la bir nechta: har qatorda yoki vergul bilan."""
    url, L = which(request)
    mine, added = sv.shop_list(db, user.id, L["kind"]), []
    seen = {c.lower() for c in mine}
    asked = [c for c in map(sv.clean_category, names.replace(",", "\n").split("\n")) if c]
    for c in asked:
        if c.lower() not in seen and len(mine) + len(added) < sv.MAX_CATEGORIES:
            seen.add(c.lower())
            added.append(c)
    if added:
        sv.save_shop_list(db, user.id, L["kind"], mine + added)
        db.commit()
        flash(request, f"Qo'shildi: {', '.join(added)}"[:300], "ok")
    elif not asked:
        flash(request, f"{L['one']} nomini yozing", "err")
    elif len(mine) >= sv.MAX_CATEGORIES:
        flash(request, f"Ro'yxatda ko'pi bilan {sv.MAX_CATEGORIES} ta bo'ladi", "err")
    else:
        flash(request, f"Bu {L['one'].lower()} ro'yxatda bor", "err")
    return redirect(url)


@router.post("/kategoriyalar/nomi")
@router.post("/teri-turlari/nomi")
def names_rename(request: Request, old: str = Form(""), name: str = Form(""), db: Session = Depends(get_db), user=Depends(S)):
    url, L = which(request)
    mine, name = sv.shop_list(db, user.id, L["kind"]), sv.clean_category(name.replace(",", " "))
    if old not in mine:
        flash(request, f"{L['one']} topilmadi", "err")
    elif not name:
        flash(request, f"{L['one']} nomini yozing", "err")
    elif old in L["fixed"] + L["locked"]:
        flash(request, f"«{old}» nomi o'zgarmaydi: teri testi shu nom bilan ishlaydi", "err")
    elif any(c.lower() == name.lower() for c in mine if c != old):
        flash(request, f"«{name}» ro'yxatda bor", "err")
    elif name != old:
        sv.save_shop_list(db, user.id, L["kind"], [name if c == old else c for c in mine])
        sv.move_products(db, user.id, L["kind"], old, name)
        db.commit()
        flash(request, f"«{old}» endi «{name}»", "ok")
    return redirect(url)


@router.post("/kategoriyalar/ochir")
@router.post("/teri-turlari/ochir")
def names_delete(request: Request, old: str = Form(""), to: str = Form(""), db: Session = Depends(get_db), user=Depends(S)):
    url, L = which(request)
    mine = sv.shop_list(db, user.id, L["kind"])
    rest, busy = [c for c in mine if c != old], sv.shop_list_used(db, user.id, L["kind"]).get(old, 0)
    if old not in mine:
        flash(request, f"{L['one']} topilmadi", "err")
    elif not rest or old in L["locked"]:
        flash(request, f"«{old}» o'chirilmaydi", "err")
    elif busy and to not in rest:
        flash(request, "Mahsulotlar qayerga o'tishini tanlang", "err")
    else:
        if busy:
            sv.move_products(db, user.id, L["kind"], old, to)
        sv.save_shop_list(db, user.id, L["kind"], rest)
        db.commit()
        flash(request, f"«{old}» o'chirildi" + (f", {busy} ta mahsulot «{to}»ga o'tdi" if busy else ""), "ok")
    return redirect(url)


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
