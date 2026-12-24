from datetime import datetime, date, timedelta
from fastapi import APIRouter, Request, Depends, Form, UploadFile, File
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv
from ..web import render, redirect, flash, require, Forbidden

router = APIRouter(prefix="/salon")
O = require(m.SALON_OWNER)


def my_salon(db, user) -> m.Salon:
    return sv.owner_salon(db, user.id)


def ctx(db, user):
    s = my_salon(db, user)
    if not s:  # roli bor, saloni yo'q — mijoz bo'limiga
        raise Forbidden("/app")
    return s


def month_range(d: date):
    start = d.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt


def revenue(db, salon_id, start, end, azima_only=False):
    q = select(func.coalesce(func.sum(m.Booking.final_price), 0)).where(
        m.Booking.salon_id == salon_id, m.Booking.day >= start, m.Booking.day < end,
        m.Booking.status.in_(["done", "arrived"]))
    if azima_only:
        q = q.where(m.Booking.source == "azima")
    return db.scalar(q) or 0


def rating_of(db, salon_id):
    r = db.execute(select(func.avg(m.Review.rating), func.count(m.Review.id)).where(m.Review.salon_id == salon_id)).one()
    return (round(r[0], 1) if r[0] else 0), r[1]


# ---------------- Panel ----------------
@router.get("")
def panel(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    today = date.today()
    todays = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.day == today,
                                                m.Booking.status.notin_(["cancelled", "rejected"]))
                        .order_by(m.Booking.start)).all()
    pending = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.status == "pending")
                         .order_by(m.Booking.day, m.Booking.start)).all()
    rev_today = sum(b.final_price for b in todays if b.status in ("done", "arrived"))
    rev_yday = revenue(db, s.id, today - timedelta(days=1), today)
    ms, me = month_range(today)
    new_clients = db.scalar(select(func.count(func.distinct(m.Booking.client_id))).where(
        m.Booking.salon_id == s.id, m.Booking.source == "azima", m.Booking.day >= ms, m.Booking.day < me,
        m.Booking.client_id.notin_(select(m.Booking.client_id).where(m.Booking.salon_id == s.id, m.Booking.day < ms,
                                                                       m.Booking.client_id.isnot(None)))))
    rating, cnt = rating_of(db, s.id)
    # bugungi bo'sh soatlar (1 soatlik bloklar)
    free_hours = sum(1 for _, busy in sv.free_slots(db, sv.salon_master(db, s), today, 60, 60) if not busy)
    upcoming = [b for b in todays if b.status in ("pending", "confirmed", "arrived")][:5]
    change = round((rev_today - rev_yday) * 100 / rev_yday) if rev_yday else 0
    return render(request, "salon/panel.html", db, user, "panel", s=s, todays=todays, pending=pending[:5],
                  pending_count=len(pending), rev_today=rev_today, change=change, new_clients=new_clients or 0,
                  rating=rating, cnt=cnt, free_hours=free_hours, upcoming=upcoming,
                  azima_today=sum(1 for b in todays if b.source == "azima"), today=today,
                  steps=[(any(x.active for x in s.services), "Xizmat va narxlarni kiriting", "/salon/xizmatlar"),
                         (bool(s.address and s.phone), "Manzil va telefonni yozing", "/salon/profil"),
                         (bool(s.cover or s.logo), "Logo yoki muqova rasm qo'ying", "/salon/profil"),
                         (bool(s.about), "Salon haqida qisqacha yozing", "/salon/profil")])


@router.post("/qayta")
def reapply(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    """Rad etilgan ariza kamchilik tuzatilgach qayta yuboriladi."""
    s = ctx(db, user)
    if s.status == "rejected":
        s.status = "pending"
        sv.notify_admins(db, f"Salon arizasi qayta yuborildi: «{s.name}»", user)
        db.commit()
        flash(request, "Ariza qayta yuborildi", "ok")
    return redirect("/salon")


@router.post("/yozilish/{bid}/{action}")
def booking_action(bid: int, action: str, request: Request, back: str = Form("/salon"),
                   db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    if back != "/salon" and not back.startswith(("/salon/", "/salon?")):
        back = "/salon"
    b = db.get(m.Booking, bid)
    if not b or b.salon_id != s.id:
        return redirect(back)
    waiting = ("pending", "confirmed")
    msg = {"qabul": (("pending",), "confirmed", "Yozilishingiz tasdiqlandi"),
           "rad": (waiting, "rejected", "Afsuski, salon yozilishni rad etdi"),
           "keldi": (waiting, "arrived", None), "tugadi": (("confirmed", "arrived"), "done", None),
           "kelmadi": (waiting, "no_show", None)}
    if action not in msg:
        return redirect(back)
    allowed, status, text = msg[action]
    if not sv.move_booking(db, b, allowed, status):
        db.rollback()
        flash(request, "Bu yozilish holati allaqachon o'zgargan", "err")
        return redirect(back)
    if b.client_id:
        if text:
            sv.notify(db, b.client_id, f"{text}: {s.name}, {sv.dayname(b.day)} {sv.hm(b.start)}")
        if status == "rejected" and b.bonus_used:
            sv.add_bonus(db, b.client, b.bonus_used, "Rad etilgan yozilish uchun qaytarildi")
        if status == "done":
            plan = sv.user_plan(db, b.client)
            pct = 7 if sv.has_premium(plan) else sv.BONUS_PCT
            sv.add_bonus(db, b.client, round(b.final_price * pct / 100), f"{b.service.name} · {s.name}")
        if status == "no_show":
            b.client.no_show_count += 1
    db.commit()
    flash(request, "Saqlandi", "ok")
    return redirect(back)


@router.get("/menu")
def menu(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    unanswered = db.scalar(select(func.count(m.Review.id)).where(m.Review.salon_id == s.id, m.Review.reply == ""))
    promos = db.scalar(select(func.count(m.Promotion.id)).where(m.Promotion.salon_id == s.id, m.Promotion.active == True))  # noqa
    return render(request, "salon/menu.html", db, user, "menu", s=s, unanswered=unanswered, promos=promos)


# ---------------- Jadval ----------------
@router.get("/jadval")
def calendar(request: Request, d: str = "", db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    day = sv.parse_day(d) or date.today()
    week_start = day - timedelta(days=day.weekday())
    week = [week_start + timedelta(days=i) for i in range(7)]
    rows = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.day == day,
                                              m.Booking.status.notin_(["cancelled", "rejected"]))).all()
    promos = db.scalars(select(m.Promotion).where(m.Promotion.salon_id == s.id, m.Promotion.day == day,
                                                  m.Promotion.active == True, m.Promotion.kind == "free_slot")).all()  # noqa
    me_ = sv.salon_master(db, s)
    hrs = sv.salon_hours(s, day)
    h_start = min(9, hrs[0].hour) if hrs else 9
    h_end = max(20, hrs[1].hour + (1 if hrs[1].minute else 0)) if hrs else 20
    px = 60

    def top(t):
        return max(0, ((t.hour - h_start) * 60 + t.minute) * px / 60)

    # salonchi — bitta odam: bitta ustun
    evs = [dict(b=b, top=top(b.start), h=max(44, top(b.end) - top(b.start) - 4)) for b in rows]
    evs += [dict(p=p, top=top(p.start), h=max(44, top(p.end) - top(p.start) - 4)) for p in promos if p.start and p.end]
    # bir vaqtga to'g'ri kelgan yozuvlar yonma-yon turadi
    evs.sort(key=lambda e: e["top"])
    group, lanes_end = [], []
    for e in evs + [None]:
        if e is None or (group and e["top"] >= max(x["top"] + x["h"] for x in group)):
            for x in group:
                x["lanes"] = len(lanes_end)
            group, lanes_end = [], []
        if e is None:
            break
        lane = next((i for i, end_ in enumerate(lanes_end) if end_ <= e["top"]), None)
        if lane is None:
            lane = len(lanes_end)
            lanes_end.append(0)
        lanes_end[lane] = e["top"] + e["h"]
        e["lane"] = lane
        group.append(e)
    cols = [dict(m=me_, evs=evs, off=not sv.master_works_on(me_, day), hours=hrs)]
    services = [x for x in s.services if x.active]
    return render(request, "salon/calendar.html", db, user, "jadval", s=s, day=day, week=week, cols=cols,
                  hours=list(range(h_start, h_end)), grid_h=(h_end - h_start) * px, services=services,
                  prev=(week_start - timedelta(days=7)).isoformat(), nextw=(week_start + timedelta(days=7)).isoformat(),
                  closed=day.isoformat() in sv.days_off(s), can_close=day >= date.today())


@router.post("/jadval/dam")
def day_off(request: Request, d: str = Form(""), db: Session = Depends(get_db), user=Depends(O)):
    """Bitta kunni yopish yoki qayta ochish. Bor yozilishlar o'z joyida qoladi."""
    s, day = ctx(db, user), sv.parse_day(d)
    if not day or day < date.today():
        return redirect("/salon/jadval")
    off = {x for x in sv.days_off(s) if x >= date.today().isoformat()}
    closing = day.isoformat() not in off
    off ^= {day.isoformat()}
    s.days_off = ",".join(sorted(off))
    n = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.salon_id == s.id, m.Booking.day == day,
                                                         m.Booking.status.in_(["pending", "confirmed"]))) or 0
    db.commit()
    if closing and n:
        flash(request, f"Kun yopildi, lekin {n} ta yozilish bor. Ularni o'zingiz bekor qiling yoki qabul qiling.", "info")
    else:
        flash(request, "Kun yopildi, yangi yozilish bo'lmaydi" if closing else "Kun yozilish uchun ochildi", "ok")
    return redirect(f"/salon/jadval?d={day.isoformat()}")


@router.post("/jadval/qolda")
def manual_booking(request: Request, name: str = Form(...), phone: str = Form(""), service_id: int = Form(...),
                   d: str = Form(...), t: str = Form(...),
                   db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    x = db.get(m.Service, service_id)
    ms = sv.salon_master(db, s)
    day = sv.parse_day(d)
    if not x or x.salon_id != s.id or not x.active or not day or not name.strip():
        flash(request, "Mijoz ismi, xizmat va sanani to'g'ri kiriting", "err")
        return redirect("/salon/jadval")
    start = sv.parse_hm(t)
    free = {sv.hm(tm): busy for tm, busy in sv.free_slots(db, ms, day, x.duration, 15)}
    if free.get(t, True):
        flash(request, "Bu vaqt band yoki ish vaqtidan tashqarida", "err")
        return redirect(f"/salon/jadval?d={d}")
    end = sv.add_minutes(start, x.duration)
    with sv.booking_lock:
        taken = sv.is_busy(db, s.id, day, start, end)
        if not taken:
            db.add(m.Booking(client_name=name.strip(), client_phone=sv.normalize_phone(phone), salon_id=s.id,
                             master_id=ms.id, service_id=x.id, day=day, start=start, end=end,
                             price=x.price, final_price=x.price, source="manual", status="confirmed"))
            db.commit()
    if taken:
        flash(request, "Bu vaqt band yoki ish vaqtidan tashqarida", "err")
        return redirect(f"/salon/jadval?d={d}")
    flash(request, "Qo'lda yozildi", "ok")
    return redirect(f"/salon/jadval?d={d}")


PROMOS_PER_DAY = 3


def promo_problem(db, s) -> str:
    """Aksiya hamma mijozga xabar yuboradi: faqat tasdiqlangan salon va kuniga cheklangan marta."""
    if s.status != "active":
        return "Aksiya salon tasdiqlangach ochiladi"
    n = db.scalar(select(func.count(m.Promotion.id)).where(
        m.Promotion.salon_id == s.id, m.Promotion.created_at >= datetime.combine(date.today(), datetime.min.time()))) or 0
    return f"Bir kunda {PROMOS_PER_DAY} tagacha aksiya yuborish mumkin" if n >= PROMOS_PER_DAY else ""


# ---------------- Mijozlar ----------------
@router.get("/mijozlar")
def clients(request: Request, seg: str = "", q: str = "", db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    rows = db.execute(select(m.Booking.client_id, func.count(m.Booking.id), func.coalesce(func.sum(m.Booking.final_price), 0),
                             func.max(m.Booking.day), func.min(m.Booking.day))
                      .where(m.Booking.salon_id == s.id, m.Booking.client_id.isnot(None),
                             m.Booking.status.in_(["done", "arrived", "confirmed", "pending", "no_show"]))
                      .group_by(m.Booking.client_id)).all()
    today = date.today()
    ms, _ = month_range(today)
    items = []
    for cid, visits, spent, last, first in rows:
        u = db.get(m.User, cid)
        if q and q.lower() not in (u.full_name + u.phone).lower():
            continue
        no_show = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.salon_id == s.id, m.Booking.client_id == cid,
                                                                   m.Booking.status == "no_show"))
        days_since = (today - last).days if last <= today else 0
        tag = "doimiy" if visits >= 5 else ("yangi" if first >= ms else "")
        if days_since >= 45:
            tag = "uzoq"
        items.append(dict(u=u, visits=visits, spent=spent, last=last, days=days_since, tag=tag, no_show=no_show,
                          plan=sv.user_plan(db, u)))
    counts = {k: sum(1 for i in items if i["tag"] == k) for k in ("doimiy", "yangi", "uzoq")}
    premium = sum(1 for i in items if i["plan"] == "premium")
    if seg:
        items = [i for i in items if i["tag"] == seg]
    items.sort(key=lambda i: i["last"], reverse=True)
    return render(request, "salon/clients.html", db, user, "mijozlar", s=s, items=items, seg=seg, q=q,
                  counts=counts, total=len(rows), premium=premium)


@router.post("/mijozlar/sogindik")
def comeback(request: Request, pct: int = Form(15), db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    pct = max(5, min(pct, 70))
    problem = promo_problem(db, s)
    if problem:
        flash(request, problem, "err")
        return redirect("/salon/aksiya")
    last = db.execute(select(m.Booking.client_id, func.max(m.Booking.day)).where(
        m.Booking.salon_id == s.id, m.Booking.client_id.isnot(None)).group_by(m.Booking.client_id)).all()
    targets = [cid for cid, d in last if (date.today() - d).days >= 45]
    for cid in targets:
        sv.notify(db, cid, f"{s.name}: sizni sog'indik! Keyingi tashrifga −{pct}% chegirma")
    db.add(m.Promotion(salon_id=s.id, kind="comeback", title=f"\"Sizni sog'indik\" −{pct}%", pct=pct, sent_to=len(targets)))
    db.commit()
    flash(request, f"{len(targets)} mijozga xabar yuborildi", "ok")
    return redirect("/salon/aksiya")


# ---------------- Statistika ----------------
@router.get("/statistika")
def stats(request: Request, davr: str = "oy", db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    today = date.today()
    if davr == "kun":
        start, end = today, today + timedelta(days=1)
    elif davr == "hafta":
        start, end = today - timedelta(days=today.weekday()), today + timedelta(days=1)
    elif davr == "yil":
        start, end = today.replace(month=1, day=1), today + timedelta(days=1)
    else:
        start, end = month_range(today)
    rev = revenue(db, s.id, start, end)
    rev_azima = revenue(db, s.id, start, end, True)
    upto = today + timedelta(days=1)
    if davr == "kun":
        prev_s = today - timedelta(days=1)
    elif davr == "hafta":
        prev_s = start - timedelta(days=7)
    elif davr == "yil":
        prev_s = start.replace(year=start.year - 1)
    else:
        prev_s = (start - timedelta(days=1)).replace(day=1)
    prev_e = min(prev_s + (upto - start), start)

    def summary(a, b):
        rows = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.day >= a, m.Booking.day < b)).all()
        total = sum(x.status not in ("cancelled", "rejected") for x in rows)
        done = [x for x in rows if x.status in ("done", "arrived")]
        return dict(rev=sum(x.final_price for x in done), total=total,
                    noshow=round(sum(x.status == "no_show" for x in rows) * 100 / total) if total else 0,
                    avg=int(sum(x.final_price for x in done) / len(done)) if done else 0)

    cur, old = summary(start, upto), summary(prev_s, prev_e)

    def grow(k):
        return round((cur[k] - old[k]) * 100 / old[k]) if old[k] else None
    bars = []
    d = today.replace(day=1)
    months = []
    for _ in range(6):
        months.append(d)
        d = (d - timedelta(days=1)).replace(day=1)
    months.reverse()
    for mo in months:
        a, b = month_range(mo)
        bars.append(dict(label=sv.MONTHS_SHORT[mo.month - 1], v=revenue(db, s.id, a, b), cur=mo.month == today.month))
    mx = max([b["v"] for b in bars] + [1])
    unit = 10 ** (len(str(int(mx / 5) or 1)) - 1)
    step = next(k * unit for k in (1, 2, 5, 10) if k * unit * 5 >= mx)
    ticks = [step * i for i in range(5, -1, -1)]
    bk = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id, m.Booking.day >= start, m.Booking.day < end)).all()
    total = len([b for b in bk if b.status not in ("cancelled", "rejected")])
    noshow = len([b for b in bk if b.status == "no_show"])
    done = [b for b in bk if b.status in ("done", "arrived")]
    avg = int(sum(b.final_price for b in done) / len(done)) if done else 0
    busy = {}
    for b in bk:
        if b.status in ("done", "arrived", "confirmed"):
            k = (b.day.weekday(), b.start.hour)
            busy[k] = busy.get(k, 0) + 1
    peak = max(busy, key=busy.get) if busy else None
    peak_txt = f"{sv.WEEKDAYS[peak[0]]} {peak[1]}:00 – {peak[1] + 3}:00" if peak else "—"
    by_day = {}
    for (wd, _), n in busy.items():
        by_day[wd] = by_day.get(wd, 0) + n
    day_names = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
    peak_day = day_names[max(by_day, key=by_day.get)] if by_day else "—"
    # reyting: mijozlar qo'ygan yulduzlar asosida; boshqa salonchilar orasidagi o'rin
    my_rating, my_cnt = rating_of(db, s.id)
    dist = dict(db.execute(select(m.Review.rating, func.count(m.Review.id)).where(m.Review.salon_id == s.id)
                           .group_by(m.Review.rating)).all())
    stars = [dict(n=k, c=dist.get(k, 0), pct=round(dist.get(k, 0) * 100 / my_cnt) if my_cnt else 0) for k in (5, 4, 3, 2, 1)]
    active_ids = set(db.scalars(select(m.Salon.id).where(m.Salon.status == "active")).all()) | {s.id}
    board = [(sid, round(a, 2), c) for sid, a, c in db.execute(
        select(m.Review.salon_id, func.avg(m.Review.rating), func.count(m.Review.id)).group_by(m.Review.salon_id)).all()
        if sid in active_ids]
    mine = next(((a, c) for sid, a, c in board if sid == s.id), None)
    rank = (1 + sum(1 for sid, a, c in board if sid != s.id and (a, c) > mine)) if mine else None
    period_reviews = db.scalar(select(func.count(m.Review.id)).where(
        m.Review.salon_id == s.id, m.Review.created_at >= datetime.combine(start, datetime.min.time()),
        m.Review.created_at < datetime.combine(end, datetime.min.time()))) or 0
    tops = {}
    for b in done:
        tops[b.service.name] = tops.get(b.service.name, 0) + 1
    top_services = sorted(tops.items(), key=lambda kv: -kv[1])[:5]
    versus = {"kun": "kechagiga nisbatan", "hafta": "o'tgan haftaga nisbatan",
              "yil": "o'tgan yilga nisbatan"}.get(davr, "o'tgan oyga nisbatan")
    range_label = sv.dayname(start) if davr == "kun" else f"{sv.dayname(start)} – {sv.dayname(today)}"
    return render(request, "salon/stats.html", db, user, "statistika", s=s, davr=davr, rev=rev, rev_azima=rev_azima,
                  change=grow("rev"), d_total=grow("total"), d_avg=grow("avg"),
                  d_noshow=cur["noshow"] - old["noshow"] if old["total"] else None, versus=versus,
                  range_label=range_label, bars=bars, ticks=ticks, total=total,
                  noshow_pct=round(noshow * 100 / total) if total else 0, avg=avg, peak=peak_txt, peak_day=peak_day,
                  top_services=top_services, my_rating=my_rating, my_cnt=my_cnt, stars=stars, rank=rank,
                  salon_total=len(active_ids), period_reviews=period_reviews)


@router.get("/statistika.csv")
def stats_csv(db: Session = Depends(get_db), user=Depends(O)):
    from fastapi.responses import Response
    s = ctx(db, user)
    rows = db.scalars(select(m.Booking).where(m.Booking.salon_id == s.id).order_by(m.Booking.day.desc())).all()
    lines = ["Sana;Vaqt;Mijoz;Xizmat;Narx;Chegirma;To'lov;Holat;Manba"]
    for b in rows:
        lines.append(";".join([b.day.isoformat(), sv.hm(b.start), b.display_name, b.service.name,
                               str(b.price), str(b.discount), str(b.final_price), b.status, b.source]))
    return Response("﻿" + "\n".join(lines), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=azima-statistika.csv"})


# ---------------- Xizmatlar ----------------
@router.get("/xizmatlar")
def services_page(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    groups = {}
    for x in sorted((x for x in s.services if not x.archived), key=lambda x: (x.category, x.id)):
        groups.setdefault(x.category, []).append(x)
    return render(request, "salon/services.html", db, user, "xizmatlar", s=s, groups=groups,
                  categories=sv.CATEGORIES)


@router.post("/xizmatlar")
async def service_add(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    f = await request.form()
    x = m.Service(salon_id=s.id, master_ids="", active=True)
    problem = sv.fill_service(x, f)
    if problem:
        flash(request, problem, "err")
        return redirect("/salon/xizmatlar")
    x.photo = await sv.save_upload(f.get("photo")) if f.get("photo") else ""
    db.add(x)
    db.commit()
    flash(request, "Xizmat qo'shildi", "ok")
    return redirect("/salon/xizmatlar")


@router.post("/xizmatlar/{xid}/holat")
def service_toggle(xid: int, request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    x = db.get(m.Service, xid)
    if x and x.salon_id == s.id and not x.archived:
        x.active = not x.active
        db.commit()
    return redirect("/salon/xizmatlar")


@router.post("/xizmatlar/{xid}/tahrir")
async def service_edit(xid: int, request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    x = db.get(m.Service, xid)
    if x and x.salon_id == s.id and not x.archived:
        f = await request.form()
        problem = sv.fill_service(x, f)
        if problem:
            db.rollback()
        else:
            x.photo = (await sv.save_upload(f.get("photo")) if f.get("photo") else "") or x.photo
            db.commit()
        flash(request, problem or "Xizmat yangilandi", "err" if problem else "ok")
    return redirect("/salon/xizmatlar")


@router.post("/xizmatlar/{xid}/ochir")
def service_delete(xid: int, request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    x = db.get(m.Service, xid)
    if x and x.salon_id == s.id:
        sv.delete_service(db, x)
        flash(request, "Xizmat o'chirildi", "ok")
    return redirect("/salon/xizmatlar")


# ---------------- Ustalar ----------------
# Salonchi — bitta odam (o'zi usta), alohida ustalar yo'q: eski havolalar profilga yo'naltiriladi.
@router.get("/ustalar")
@router.post("/ustalar")
@router.post("/ustalar/{mid}")
def masters_gone(mid: int = 0, user=Depends(O)):
    return redirect("/salon/profil")


# ---------------- Aksiyalar ----------------
@router.get("/aksiya")
def promos(request: Request, tur: str = "free_slot", db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    rows = db.scalars(select(m.Promotion).where(m.Promotion.salon_id == s.id).order_by(m.Promotion.id.desc())).all()
    for p in rows:
        p.booked = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.promo_id == p.id)) or 0
    audience = db.scalar(select(func.count(m.User.id)).where(m.User.role == m.CLIENT, m.User.notify_promos == True))  # noqa
    days = [date.today() + timedelta(days=i) for i in range(7)]
    return render(request, "salon/promos.html", db, user, "aksiya", s=s, rows=rows, tur=tur, audience=audience,
                  days=days, services=[x for x in s.services if x.active])


@router.post("/aksiya")
def promo_create(request: Request, tur: str = Form("free_slot"), d: str = Form(""), start: str = Form(""),
                 end: str = Form(""), master_id: int = Form(0), service_id: int = Form(0), pct: int = Form(30),
                 title: str = Form(""), db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    pct = max(5, min(pct, 70))
    if tur == "comeback":
        return comeback(request, pct, db, user)
    day = sv.parse_day(d)
    x = db.get(m.Service, service_id) if service_id else None
    problem = promo_problem(db, s)
    if not problem and ((x and x.salon_id != s.id) or (service_id and not x)):
        problem = "Xizmatni tanlang"
    if not problem and day and day < date.today():
        problem = "O'tgan kunga aksiya qo'yib bo'lmaydi"
    if problem:
        flash(request, problem, "err")
        return redirect("/salon/aksiya")
    p = m.Promotion(salon_id=s.id, kind=tur, pct=pct, master_id=None, service_id=service_id or None)
    if tur == "free_slot":
        if not (day and start and end) or sv.parse_hm(end) <= sv.parse_hm(start):
            flash(request, "Kun va vaqt oralig'ini to'g'ri tanlang", "err")
            return redirect("/salon/aksiya")
        p.day, p.start, p.end = day, sv.parse_hm(start), sv.parse_hm(end)
        p.title = f"{x.name if x else 'Barcha xizmatlar'} · −{pct}%"
    else:
        p.title = title.strip() or f"Bayram aksiyasi −{pct}%"
        p.day = day
    clients = db.scalars(select(m.User).where(m.User.role == m.CLIENT, m.User.notify_promos == True)).all()  # noqa
    for c in clients:
        sv.notify(db, c.id, f"{s.name}: {p.title}" + (f", {sv.dayname(p.day)} {sv.hm(p.start)}–{sv.hm(p.end)}" if p.start else ""))
    p.sent_to = len(clients)
    db.add(p)
    db.commit()
    flash(request, f"Aksiya e'lon qilindi — {len(clients)} a'zoga xabar ketdi", "ok")
    return redirect("/salon/aksiya")


@router.post("/aksiya/{pid}/toxtat")
def promo_stop(pid: int, request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    p = db.get(m.Promotion, pid)
    if p and p.salon_id == s.id:
        p.active = False
        db.commit()
    return redirect("/salon/aksiya")


# ---------------- Sharhlar ----------------
@router.get("/sharhlar")
def reviews(request: Request, y: int = 0, davr: int = 0, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    every = db.scalars(select(m.Review).where(m.Review.salon_id == s.id)
                       .order_by(m.Review.reply != "", m.Review.id.desc())).all()
    rating, cnt = rating_of(db, s.id)
    dist = {i: 0 for i in range(1, 6)}
    for r in every:
        dist[r.rating] += 1
    since = datetime.now() - timedelta(days=davr) if davr in (30, 90) else None
    rows = [r for r in every if (not y or r.rating == y) and (not since or r.created_at >= since)]
    latest = sorted(every, key=lambda r: r.created_at, reverse=True)[:3]
    return render(request, "salon/reviews.html", db, user, "sharhlar", s=s, rows=rows, rating=rating, cnt=cnt,
                  dist=dist, y=y, davr=davr, latest=latest)


@router.post("/sharhlar/{rid}/javob")
def review_reply(rid: int, request: Request, reply: str = Form(...), db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    r = db.get(m.Review, rid)
    if r and r.salon_id == s.id:
        r.reply = reply.strip()
        sv.notify(db, r.client_id, f"{s.name} sharhingizga javob berdi")
        db.commit()
        flash(request, "Javob yuborildi", "ok")
    return redirect("/salon/sharhlar")


@router.post("/sharhlar/{rid}/shikoyat")
def review_report(rid: int, request: Request, text: str = Form("Nomaqbul sharh"), db: Session = Depends(get_db),
                  user=Depends(O)):
    s = ctx(db, user)
    r = db.get(m.Review, rid)
    if r and r.salon_id == s.id:
        db.add(m.Complaint(kind="review", author_id=user.id, salon_id=s.id, review_id=r.id, text=text.strip()))
        db.commit()
        flash(request, "Adminga xabar berildi", "ok")
    return redirect("/salon/sharhlar")


# ---------------- Profil ----------------
@router.get("/profil")
def profile(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    photos = db.scalars(select(m.SalonPhoto).where(m.SalonPhoto.salon_id == s.id)).all()
    return render(request, "salon/profile.html", db, user, "profil", s=s, photos=photos, mahallalar=sv.MAHALLALAR)


@router.post("/profil")
async def profile_save(request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    f = await request.form()
    for k in ("open_weekday", "open_saturday", "open_sunday"):
        if k in f:
            v = str(f.get(k)).replace(" ", "")
            if sv.hours_problem(v):
                db.rollback()
                flash(request, "Ish vaqti 09:00-20:00 ko'rinishida bo'lsin (dam olish kuni bo'lsa, bo'sh qoldiring)", "err")
                return redirect("/salon/profil")
            setattr(s, k, v)
    for k, n in (("name", 100), ("address", 200), ("landmark", 200), ("phone", 30), ("instagram", 60), ("telegram", 80),
                 ("about", 3000), ("mahalla", 60)):
        v = str(f.get(k) or "").strip()[:n]
        if k in f and (v or k != "name"):
            setattr(s, k, v)
    for k in ("women_only", "parking", "home_service", "auto_confirm", "card_payment", "wifi", "kids_area"):
        setattr(s, k, bool(f.get(k)))
    if f.get("cancel_hours"):
        s.cancel_hours = sv.to_int(f.get("cancel_hours"), 3, 1, 48)
    if f.get("opened_year"):
        try:
            s.opened_year = int(f.get("opened_year"))
        except ValueError:
            pass
    if f.get("member_discount"):
        s.member_discount = sv.to_int(f.get("member_discount"), 0, 0, 50)
    for key in ("logo", "cover", "doc"):
        up = f.get(key)
        if up is not None and getattr(up, "filename", ""):
            path = await sv.save_upload(up)
            if path and key == "doc":
                s.doc_uploaded = True
            elif path:
                setattr(s, key, path)
    for up in f.getlist("photos"):
        if getattr(up, "filename", ""):
            path = await sv.save_upload(up)
            if path:
                db.add(m.SalonPhoto(salon_id=s.id, path=path))
    db.commit()
    flash(request, "Salon profili saqlandi", "ok")
    return redirect("/salon/profil")


@router.post("/profil/rasm/{pid}/ochir")
def photo_delete(pid: int, request: Request, db: Session = Depends(get_db), user=Depends(O)):
    s = ctx(db, user)
    p = db.get(m.SalonPhoto, pid)
    if p and p.salon_id == s.id:
        db.delete(p)
        db.commit()
    return redirect("/salon/profil")
