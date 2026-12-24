from datetime import date, timedelta
from fastapi import APIRouter, Request, Depends, Form, UploadFile, File
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv
from ..web import render, redirect, flash, require

router = APIRouter(prefix="/usta")
U = require(m.MASTER)


def me(db, user):
    return db.scalar(select(m.Master).where(m.Master.user_id == user.id))


@router.get("")
def schedule(request: Request, d: str = "", db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    if not mm:
        return render(request, "master/none.html", db, user, "jadval")
    day = date.fromisoformat(d) if d else date.today()
    rows = db.scalars(select(m.Booking).where(m.Booking.master_id == mm.id, m.Booking.day == day,
                                              m.Booking.status.notin_(["cancelled", "rejected"]))
                      .order_by(m.Booking.start)).all()
    share = sum(round(b.final_price * mm.share_pct / 100) for b in rows if b.status in ("done", "arrived"))
    days = [date.today() + timedelta(days=i) for i in range(-1, 6)]
    return render(request, "master/schedule.html", db, user, "jadval", mm=mm, rows=rows, day=day, share=share, days=days)


@router.post("/holat")
def toggle_working(request: Request, db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    if mm:
        mm.is_working_now = not mm.is_working_now
        db.commit()
    return redirect("/usta")


@router.post("/yozilish/{bid}/{action}")
def booking_action(bid: int, action: str, request: Request, db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    b = db.get(m.Booking, bid)
    if not mm or not b or b.master_id != mm.id:
        return redirect("/usta")
    if action == "keldi" and b.status in ("pending", "confirmed"):
        b.status = "arrived"
    elif action == "tugadi" and b.status in ("confirmed", "arrived"):
        b.status = "done"
        if b.client:
            plan = sv.user_plan(db, b.client)
            pct = 7 if sv.has_premium(plan) else sv.BONUS_PCT
            sv.add_bonus(db, b.client, round(b.final_price * pct / 100), f"{b.service.name} · {b.salon.name}")
            sv.notify(db, b.client_id, "Xizmat qanday bo'ldi? Sharh qoldiring va +500 bonus oling")
    elif action == "kelmadi" and b.status in ("pending", "confirmed"):
        b.status = "no_show"
        if b.client:
            b.client.no_show_count += 1
    db.commit()
    return redirect(f"/usta?d={b.day.isoformat()}")


@router.post("/dam-olish")
def day_off(request: Request, d: str = Form(...), note: str = Form(""), db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    if mm:
        sv.notify(db, mm.salon.owner_id, f"{mm.name} {d} kuni dam olishni so'radi. {note}".strip())
        db.commit()
        flash(request, "So'rov salon egasiga yuborildi", "ok")
    return redirect("/usta")


@router.get("/portfolio")
def portfolio(request: Request, db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    if not mm:
        return render(request, "master/none.html", db, user, "portfolio")
    works = db.scalars(select(m.MasterWork).where(m.MasterWork.master_id == mm.id).order_by(m.MasterWork.id.desc())).all()
    start = date.today().replace(day=1)
    done = db.scalars(select(m.Booking).where(m.Booking.master_id == mm.id, m.Booking.day >= start,
                                              m.Booking.status.in_(["done", "arrived"]))).all()
    services_sum = sum(b.final_price for b in done)
    share = round(services_sum * mm.share_pct / 100)
    r = db.execute(select(func.avg(m.Review.rating), func.count(m.Review.id)).where(m.Review.master_id == mm.id)).one()
    rating = round(r[0], 1) if r[0] else 0
    bonus = 100000 if rating >= 4.8 and len(done) >= 10 else 0
    no_shows = db.scalar(select(func.count(m.Booking.id)).where(m.Booking.master_id == mm.id, m.Booking.day >= start,
                                                                m.Booking.status == "no_show"))
    reviews = db.scalars(select(m.Review).where(m.Review.master_id == mm.id).order_by(m.Review.id.desc()).limit(5)).all()
    return render(request, "master/portfolio.html", db, user, "portfolio", mm=mm, works=works, n=len(done), share=share,
                  bonus=bonus, total=share + bonus, rating=rating, rcount=r[1], no_shows=no_shows, reviews=reviews,
                  services_sum=services_sum, month=sv.MONTHS[date.today().month - 1])


@router.post("/portfolio")
async def upload_work(request: Request, files: list[UploadFile] = File(...), db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    n = 0
    for f in files:
        path = await sv.save_upload(f)
        if path:
            db.add(m.MasterWork(master_id=mm.id, path=path))
            n += 1
    db.commit()
    flash(request, f"{n} ta rasm yuklandi" if n else "Rasm tanlanmadi (jpg, png, webp)", "ok" if n else "err")
    return redirect("/usta/portfolio")


@router.post("/portfolio/{wid}/ochir")
def delete_work(wid: int, db: Session = Depends(get_db), user=Depends(U)):
    mm = me(db, user)
    w = db.get(m.MasterWork, wid)
    if w and mm and w.master_id == mm.id:
        db.delete(w)
        db.commit()
    return redirect("/usta/portfolio")
