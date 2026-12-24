from datetime import datetime, date, timedelta
from fastapi import APIRouter, Request, Depends, Form
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv, payments as pay, tg
from ..config import settings
from ..web import render, redirect, flash, require, current_user

router = APIRouter(prefix="/admin")
A = require(m.ADMIN)
GOAL = 4000


def paying_users(db):
    now = datetime.now()
    return db.scalars(select(m.Subscription).where(m.Subscription.expires_at > now)).all()


@router.get("")
def panel(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user or user.role != m.ADMIN:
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
    paid_salons = [s for s in salons if s.plan != "free" and s.plan_paid_until and s.plan_paid_until > datetime.now()]
    mrr += sum(sv.SALON_PLANS[s.plan] for s in paid_salons)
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
    return render(request, "admin/panel.html", db, user, "panel", paid=len(paid), trial=len(trial), goal=GOAL,
                  pct=min(100, round(len(paid) * 100 / GOAL)), mrr=mrr, premium_share=round(len(premium) * 100 / max(1, len(paid))),
                  premium=len(premium), salons=len(salons), paid_salons=len(paid_salons), churn=churn, todo=todo,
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
    u = db.scalar(select(m.User).where(m.User.username == username.strip().lower(), m.User.role == m.ADMIN))
    if not u or not sv.verify_password(password, u.password_hash or ""):
        sv.add_fail(ip, key)
        request.session["admin_last"] = username.strip()[:40]
        flash(request, "Login yoki parol noto'g'ri", "err")
        return redirect("/admin")
    sv.clear_fails(ip, key)
    request.session.clear()
    request.session["uid"] = u.id
    return redirect("/admin")


@router.post("/xabar")
def broadcast(request: Request, text: str = Form(...), kimga: str = Form("all"), db: Session = Depends(get_db), user=Depends(A)):
    text = text.strip()
    if not text:
        return redirect("/admin")
    q = select(m.User).where(m.User.is_blocked == False)  # noqa
    if kimga == "clients":
        q = q.where(m.User.role == m.CLIENT)
    elif kimga == "salons":
        q = q.where(m.User.role == m.SALON_OWNER)
    users = db.scalars(q).all()
    for u in users:
        sv.notify(db, u.id, text)
    db.add(m.Broadcast(text=text, recipients=len(users)))
    db.commit()
    flash(request, f"{len(users)} foydalanuvchiga yuborildi", "ok")
    return redirect("/admin")


# ---------------- Salonlar ----------------
@router.get("/salonlar")
def salons(request: Request, tab: str = "pending", db: Session = Depends(get_db), user=Depends(A)):
    status = {"pending": ["pending"], "active": ["active"], "blocked": ["blocked", "rejected"]}.get(tab, ["pending"])
    rows = db.scalars(select(m.Salon).where(m.Salon.status.in_(status)).order_by(m.Salon.id.desc())).all()
    counts = {k: db.scalar(select(func.count(m.Salon.id)).where(m.Salon.status.in_(v)))
              for k, v in {"pending": ["pending"], "active": ["active"], "blocked": ["blocked", "rejected"]}.items()}
    info = {}
    for s in rows:
        r = db.scalar(select(func.avg(m.Review.rating)).where(m.Review.salon_id == s.id))
        photos = db.scalar(select(func.count(m.SalonPhoto.id)).where(m.SalonPhoto.salon_id == s.id))
        no_price = sum(1 for x in s.services if not x.price)
        info[s.id] = dict(rating=round(r, 1) if r else 0, photos=photos, owner=db.get(m.User, s.owner_id),
                          services=len(s.services), no_price=no_price)
    if tab == "active":
        rows.sort(key=lambda s: -info[s.id]["rating"])
    return render(request, "admin/salons.html", db, user, "salonlar", rows=rows, tab=tab, counts=counts, info=info,
                  names=sv.SALON_PLAN_NAMES)


@router.post("/salonlar/{sid}/{action}")
def salon_action(sid: int, action: str, request: Request, note: str = Form(""), db: Session = Depends(get_db), user=Depends(A)):
    s = db.get(m.Salon, sid)
    if not s:
        return redirect("/admin/salonlar")
    if action == "tasdiq":
        s.status = "active"
        sv.notify(db, s.owner_id, "Tabriklaymiz! Salonungiz tasdiqlandi va qizlarga ko'rinmoqda.")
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
    return redirect("/admin/salonlar?tab=" + {"active": "active", "pending": "pending"}.get(s.status, "blocked"))


# ---------------- Foydalanuvchilar ----------------
@router.get("/foydalanuvchilar")
def users(request: Request, f: str = "", q: str = "", rol: str = "client", db: Session = Depends(get_db), user=Depends(A)):
    query = select(m.User).where(m.User.role == rol)
    if q:
        like = f"%{q}%"
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [m.User.first_name.ilike(like), m.User.last_name.ilike(like), m.User.username.ilike(like),
                 m.User.mahalla.ilike(like), m.User.district.ilike(like), m.User.shop_name.ilike(like)]
        if len(digits) >= 3:
            conds.append(m.User.phone.ilike(f"%{digits}%"))
        query = query.where(or_(*conds))
    rows = db.scalars(query.order_by(m.User.id.desc())).all()
    items = []
    for u in rows:
        plan = sv.user_plan(db, u) if rol == m.CLIENT else ""
        sub = sv.active_subscription(db, u) if rol == m.CLIENT else None
        failed = db.scalar(select(func.count(m.Payment.id)).where(m.Payment.user_id == u.id, m.Payment.status == "failed",
                                                                  m.Payment.purpose == "subscription"))
        visits = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.client_id == u.id))
        invited = db.scalar(select(func.count(m.User.id)).where(m.User.referred_by_id == u.id))
        state = plan or ("unpaid" if failed else "none")
        items.append(dict(u=u, plan=plan, state=state, sub=sub, failed=failed, visits=visits, invited=invited))
    if f == "premium":
        items = [i for i in items if i["plan"] == "premium"]
    elif f == "oddiy":
        items = [i for i in items if i["plan"] == "oddiy"]
    elif f == "sinov":
        items = [i for i in items if i["plan"] == "trial"]
    elif f == "tolamagan":
        items = [i for i in items if i["state"] in ("unpaid", "none")]
    total = db.scalar(select(func.count(m.User.id)).where(m.User.role == m.CLIENT))
    return render(request, "admin/users.html", db, user, "foydalanuvchilar", items=items, f=f, q=q, rol=rol,
                  total=total, paid=sum(1 for i in items if i["plan"] in ("oddiy", "premium")) if not f else None,
                  roles={k: v for k, v in m.ROLE_NAMES.items() if k != m.MASTER}, now=datetime.now())


@router.post("/foydalanuvchilar/{uid}/{action}")
def user_action(uid: int, action: str, request: Request, days: int = Form(7), role: str = Form(""), name: str = Form(""),
                db: Session = Depends(get_db), user=Depends(A)):
    u = db.get(m.User, uid)
    if not u or u.role == m.ADMIN:
        return redirect("/admin/foydalanuvchilar")
    if action == "rol":
        if role not in (m.CLIENT, m.SALON_OWNER, m.SELLER):
            return redirect(f"/admin/foydalanuvchilar?rol={u.role}")
        sv.set_user_role(db, u, role, name)
        flash(request, f"{u.full_name}: {m.ROLE_NAMES[u.role]} roli berildi", "ok")
        return redirect(f"/admin/foydalanuvchilar?rol={u.role}&q={u.phone[-9:]}")
    if action == "blok":
        u.is_blocked = not u.is_blocked
    elif action == "premium":
        sv.extend_subscription(db, u, "premium", max(1, min(days, 365)))
        sv.notify(db, u.id, f"Sizga {days} kun Premium sovg'a qilindi")
    db.commit()
    flash(request, "Saqlandi", "ok")
    return redirect(f"/admin/foydalanuvchilar?rol={u.role}")


# ---------------- To'lovlar ----------------
@router.get("/tolovlar")
def payments(request: Request, holat: str = "", db: Session = Depends(get_db), user=Depends(A)):
    month_start = datetime.combine(date.today().replace(day=1), datetime.min.time())
    paid = db.scalars(select(m.Payment).where(m.Payment.status == "paid", m.Payment.created_at >= month_start)).all()
    src = {"Qizlar obunasi": 0, "Salon tariflari": 0, "Krem komissiyasi": 0, "Boshqa": 0}
    for p in paid:
        if p.purpose == "subscription":
            src["Qizlar obunasi"] += p.amount
        elif p.purpose == "salon_plan":
            src["Salon tariflari"] += p.amount
        elif p.purpose == "question":
            src["Boshqa"] += p.amount
    delivered = db.scalars(select(m.Order).where(m.Order.status == "delivered", m.Order.created_at >= month_start)).all()
    src["Krem komissiyasi"] = sum(round((o.total - o.delivery_fee + o.bonus_used) * sv.SELLER_COMMISSION / 100) for o in delivered)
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
                  holat=holat, month=sv.MONTHS[date.today().month - 1].capitalize())


@router.post("/tolovlar/qayta")
def retry_failed(request: Request, db: Session = Depends(get_db), user=Depends(A)):
    if settings.PAYMENT_MODE != "test":  # pul yechilmasdan "to'langan" bo'lib qolmasin
        flash(request, "Qayta urinish faqat sinov rejimida ishlaydi", "err")
        return redirect("/admin/tolovlar")
    rows = db.scalars(select(m.Payment).where(m.Payment.status == "failed")).all()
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


# ---------------- Shikoyatlar ----------------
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


# ---------------- Kosmetolog ----------------
@router.get("/kosmetolog")
def chats(request: Request, c: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    last_ids = db.scalars(select(func.max(m.ChatMessage.id)).group_by(m.ChatMessage.client_id)).all()
    threads = db.scalars(select(m.ChatMessage).where(m.ChatMessage.id.in_(last_ids)).order_by(m.ChatMessage.id.desc())).all()
    clients = {t.client_id: db.get(m.User, t.client_id) for t in threads}
    cur = c or (threads[0].client_id if threads else 0)
    msgs = db.scalars(select(m.ChatMessage).where(m.ChatMessage.client_id == cur).order_by(m.ChatMessage.id)).all() if cur else []
    products = db.scalars(select(m.Product).where(m.Product.status == "active")).all()
    return render(request, "admin/chats.html", db, user, "kosmetolog", threads=threads, clients=clients, cur=cur,
                  cur_user=clients.get(cur), msgs=msgs, products=products)


@router.post("/kosmetolog/{cid}")
def chat_reply(cid: int, request: Request, text: str = Form(""), product_id: int = Form(0), db: Session = Depends(get_db),
               user=Depends(A)):
    if text.strip() or product_id:
        db.add(m.ChatMessage(client_id=cid, from_client=False, text=text.strip(), product_id=product_id or None))
        sv.notify(db, cid, "Kosmetolog savolingizga javob berdi")
        db.commit()
    return redirect(f"/admin/kosmetolog?c={cid}")


# ---------------- Yozishmalar: admin saytdan, foydalanuvchi botdan yozadi ----------------
@router.get("/yozishmalar")
def messages(request: Request, u: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    M = m.AdminMessage
    last_ids = select(func.max(M.id)).group_by(M.user_id)
    threads = db.scalars(select(M).where(M.id.in_(last_ids)).order_by(M.id.desc())).all()
    people = {t.user_id: db.get(m.User, t.user_id) for t in threads}
    new = db.scalars(select(m.User).where(m.User.role != m.ADMIN, m.User.role != m.MASTER, m.User.id.not_in(list(people)))
                     .order_by(m.User.id.desc()).limit(10)).all()
    cur = db.get(m.User, u) if u else None
    if cur and cur.role == m.ADMIN:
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
    if not u or u.role == m.ADMIN:
        return redirect("/admin/yozishmalar")
    if text:
        sv.admin_write(db, u, text)
        db.commit()
    return redirect(f"/admin/yozishmalar?u={uid}")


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
