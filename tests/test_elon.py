"""Admin e'loni: guruhga yoki tanlangan odamlarga.  python -m tests.test_elon"""
import io, os, sys, tempfile
from datetime import datetime, timedelta

os.environ.update(SECRET_KEY="test", ADMIN_PASSWORD="test-admin", SMS_MODE="test", PAYMENT_MODE="live", TELEGRAM_BOT_TOKEN="", DEMO_LOGINS="0",
                  CARDPAY_API_KEY="", DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db"))
import logging  # noqa: E402
logging.disable(logging.CRITICAL)
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app import models as m, services as sv, tg  # noqa: E402

passed = failed = 0
sent = []
tg.queue_message = lambda db, chat, text, button=None, msg_id=None, photo="": sent.append((chat, text, photo))
sv.UPLOAD_DIR = tempfile.mkdtemp()


def ok(cond, name):
    global passed, failed
    passed, failed = passed + bool(cond), failed + (not cond)
    print("  ✓" if cond else "  ✗", name)


def login(name):
    c = TestClient(app)
    c.post("/kirish", data=dict(login=name, password="parol123"))
    return c


def got(bid=None):
    with SessionLocal() as s:
        q = select(m.User.username).join(m.Notification, m.Notification.user_id == m.User.id).where(m.Notification.broadcast_id == (bid or last().id))
        return sorted(s.scalars(q).all())


def last():
    with SessionLocal() as s:
        return s.scalar(select(m.Broadcast).order_by(m.Broadcast.id.desc()))


def n():
    with SessionLocal() as s:
        return s.scalar(select(func.count(m.Broadcast.id)))


now = datetime.now()
with SessionLocal() as s:
    ids = {}
    for i, (name, role, kw) in enumerate([("lola", "client", dict(telegram_id=501)), ("nodira", "client", {}), ("sinovchi", "client", {}), ("blok", "client", dict(is_blocked=True, telegram_id=502)),
                                          ("salonchi", "salon", {}), ("dokonchi", "seller", dict(telegram_id=503))]):
        u = m.User(phone=f"+99890222000{i}", first_name=name.capitalize(), username=name, role=role, password_hash=sv.hash_password("parol123"), **kw)
        s.add(u)
        s.flush()
        ids[name] = u.id
    s.add(m.Subscription(user_id=ids["lola"], plan="premium", starts_at=now - timedelta(days=1), expires_at=now + timedelta(days=9)))
    s.add(m.Subscription(user_id=ids["sinovchi"], plan="trial", starts_at=now - timedelta(days=1), expires_at=now + timedelta(days=9)))
    s.commit()
admin, cl = TestClient(app), login("lola")
admin.post("/admin/kirish", data=dict(username="admin", password="test-admin"))
E = "/admin/elon"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


def send(to, title="Salom", text="Matn", ids=(), file=None, c=admin):
    return c.post(E, data=dict(kimga=to, title=title, text=text, ids=list(ids)), files={"photo": file} if file else None).text


ok(admin.get(E).status_code == 200 and "Hammaga · 5" in admin.get(E).text, "sahifa, guruhda necha kishi borligi")
send("hamma", c=cl)
ok(n() == 0 and not cl.get(E + "/izla?q=lola").text.startswith("[{"), "mijoz e'lon yubora olmaydi, odam qidira olmaydi")
send("hamma", "Yangi yil <b>", "Chegirma!\nKeling", file=("a.png", io.BytesIO(PNG), "image/png"))
b = last()
ok(got() == ["dokonchi", "lola", "nodira", "salonchi", "sinovchi"] and b.recipients == 5, "hammaga: bloklangan odamga bormaydi")
ok(sorted(x[0] for x in sent) == [501, 503] and sent[0][1] == "📢 Yangi yil <b>\n\nChegirma!\nKeling" and sent[0][2] == b.image and b.with_tg == 2, "Telegramga sarlavha, matn va rasm")
h = cl.get("/xabarlar").text
ok("Yangi yil &lt;b&gt;" in h and "Chegirma!" in h and b.image in h, "saytdagi xabarda ham, belgilar xavfsiz")
ok("saytda 1 tasi" in admin.get(E).text, "nechta odam ko'rgani hisoblanadi")
send("hamma", "Yangi yil <b>", "Chegirma!\nKeling")
ok(n() == 1, "tugma ikki marta bosilsa bitta ketadi")
for to, who in (("premium", ["lola"]), ("obunasiz", ["nodira", "sinovchi"]), ("mijoz", ["lola", "nodira", "sinovchi"]), ("salon", ["salonchi"]), ("dokon", ["dokonchi"])):
    send(to)
    ok(got() == who, f"guruh: {to}")
r = admin.get(E + "/izla?q=nod").json()
ok([x["id"] for x in r] == [ids["nodira"]] and admin.get(E + "/izla?q=n").json() == [] and admin.get(E + "/izla?q=blok").json() == [], "qidiruv")
send("tanlangan", ids=[ids["nodira"], ids["salonchi"], ids["blok"], 1, 9999])
ok(got() == ["nodira", "salonchi"], "faqat tanlanganlarga")
k = n()
ok("Kamida bitta" in send("tanlangan") and "Kimga yuborishni" in send("xato") and "Sarlavha va matnni" in send("hamma", " "), "bo'sh yoki xato forma")
h = send("tanlangan", "Uzun", "Matnim", ids=[ids["lola"]], file=("a.pdf", io.BytesIO(b"x"), "application/pdf"))
ok("Rasm saqlanmadi" in h and "Matnim" in h and f'value="{ids["lola"]}" checked' in h and n() == k, "rasm xato: yozilganlar yo'qolmaydi")
f = os.path.join(sv.UPLOAD_DIR, os.path.basename(b.image))
ok(os.path.exists(f), "rasm saqlangan")
admin.post(f"{E}/{b.id}/ochir")
ok(got(b.id) == [] and not os.path.exists(f) and n() == k - 1 and "Yangi yil" not in cl.get("/xabarlar").text, "o'chirilsa saytdan va diskdan ketadi")
with SessionLocal() as s:
    for t in s.scalars(select(m.User).where(m.User.role == "seller")):
        t.is_blocked = True
    s.commit()
ok("hech kim yo" in send("dokon", "Boshqa"), "bo'sh guruh")

print(f"\nNatija: {passed} o'tdi, {failed} xato")
sys.exit(1 if failed else 0)
