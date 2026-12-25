"""Kosmetolog savollari: avval adminga keladi, admin kosmetologga ulaydi yoki o'zi javob beradi."""
from fastapi import APIRouter, Request, Depends, Form
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..db import get_db
from .. import models as m, services as sv
from ..web import render, flash, require, answer, Forbidden, ROLE_HOME

router = APIRouter()
A = require(m.ADMIN)


def K(user=Depends(require())):
    if not user.is_cosmet:
        raise Forbidden(ROLE_HOME.get(user.role, "/"))
    return user


def _page(request, db, user, cur: int, base: str, only: int | None = None):
    C = m.ChatMessage
    last = select(func.max(C.id)).group_by(C.client_id)
    query = select(C, m.User).join(m.User, m.User.id == C.client_id).where(C.id.in_(last)).order_by(C.id.desc())
    if only:
        query = query.where(m.User.cosmet_id == only)
    threads = db.execute(query).all()
    client = next((u for _, u in threads if u.id == cur), None)
    msgs = db.scalars(select(C).where(C.client_id == client.id).order_by(C.id.desc()).limit(200)).all()[::-1] if client else []
    products = db.scalars(select(m.Product).where(m.Product.status == "active")).all() if client else []
    cosmets = sv.cosmetologists(db)
    return render(request, "admin/chats.html", db, user, "savollar" if only else "kosmetolog", threads=threads, cur_user=client, msgs=msgs, products=products,
                  base=base, admin_view=not only, cosmets=[c for c in cosmets if not client or c.id != client.id],
                  cosmet_names={c.id: c.full_name for c in cosmets}, authors=sv.chat_authors(db, msgs))


@router.get("/admin/kosmetolog")
def admin_chats(request: Request, c: int = 0, db: Session = Depends(get_db), user=Depends(A)):
    return _page(request, db, user, c, "/admin/kosmetolog")


@router.post("/admin/kosmetolog/{cid}")
def admin_reply(cid: int, request: Request, text: str = Form(""), product_id: int = Form(0), db: Session = Depends(get_db),
                user=Depends(A)):
    client = db.get(m.User, cid)
    if client:
        sv.chat_reply(db, client, user, text, product_id)
        db.commit()
    return answer(request, f"/admin/kosmetolog?c={cid}")


@router.post("/admin/kosmetolog/{cid}/ulash")
def assign(cid: int, request: Request, cosmet_id: int = Form(0), db: Session = Depends(get_db), user=Depends(A)):
    client = db.get(m.User, cid)
    target = next((c for c in sv.cosmetologists(db) if c.id == cosmet_id), None)
    if client and (not cosmet_id or (target and target.id != cid)) and client.cosmet_id != (cosmet_id or None):
        sv.assign_cosmetologist(db, client, target)
        db.commit()
        flash(request, f"{client.full_name} endi {target.full_name}ga ulandi" if target else "Suhbatni o'zingiz davom ettirasiz", "ok")
    return answer(request, f"/admin/kosmetolog?c={cid}")


@router.get("/kosmetolog")
def my_chats(request: Request, c: int = 0, db: Session = Depends(get_db), user=Depends(K)):
    return _page(request, db, user, c, "/kosmetolog", user.id)


@router.post("/kosmetolog/{cid}")
def my_reply(cid: int, request: Request, text: str = Form(""), product_id: int = Form(0), db: Session = Depends(get_db),
             user=Depends(K)):
    client = db.get(m.User, cid)
    if not client or client.cosmet_id != user.id:
        flash(request, "Bu suhbat sizga ulanmagan", "err")
        return answer(request, "/kosmetolog")
    sv.chat_reply(db, client, user, text, product_id)
    db.commit()
    return answer(request, f"/kosmetolog?c={cid}")
