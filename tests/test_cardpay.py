"""Card Pay: kartaga o'tkazma orqali obuna va buyurtma.  python -m tests.test_cardpay"""
import os, sys, tempfile, uuid
from datetime import datetime, timedelta, timezone

os.environ.update(SECRET_KEY="test", ADMIN_PASSWORD="test-admin", SMS_MODE="test", PAYMENT_MODE="live", TELEGRAM_BOT_TOKEN="", DEMO_LOGINS="0",
                  CLICK_SERVICE_ID="77", CLICK_MERCHANT_ID="88", CLICK_SECRET_KEY="ck", PAYME_MERCHANT_ID="", PAYME_KEY="", CARDPAY_API_KEY="cp_sinov",
                  CARDPAY_URL="https://pay.test", DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db"))
import logging  # noqa: E402
logging.disable(logging.CRITICAL)
import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.config import settings  # noqa: E402
from app import cardpay, models as m, payments as pay, services as sv  # noqa: E402

passed = failed = 0


def ok(cond, name):
    global passed, failed
    passed, failed = passed + bool(cond), failed + (not cond)
    print("  ✓" if cond else "  ✗", name)


class Fake:
    """Card Pay serveri o'rnida."""

    def __init__(self):
        self.rows, self.down, self.key, self.calls, self.n = {}, False, "cp_sinov", 0, 0

    def request(self, method, url, json=None, timeout=0, headers=None):
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("uzildi")
        path = url.split("https://pay.test/api/v1/")[1]
        if headers["Authorization"] != "Bearer " + self.key:
            return httpx.Response(401, json={"xato": "kalit", "matn": "xato"})
        if method == "POST":
            if json["summa"] > 100000:
                return httpx.Response(400, json={"xato": "summa", "matn": "Summa 1000 dan 100000 so'mgacha bo'lsin"})
            old = next((r for r in self.rows.values() if r["order_id"] == json["order_id"] and r["holat"] in ("kutilmoqda", "tolandi")), None)
            if old:
                return httpx.Response(200, json=old)
            self.n += 1
            r = dict(id=str(uuid.uuid4()), order_id=json["order_id"], summa=json["summa"], tolash_kerak=json["summa"] + self.n, holat="kutilmoqda",
                     karta="9860123412344321", karta_egasi="EGA", amal_qiladi=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat())
            self.rows[r["id"]] = r
            return httpx.Response(201, json=r)
        if path == "tolovlar":
            return httpx.Response(200, json={"tolovlar": []})
        r = self.rows.get(path.split("/")[1])
        return httpx.Response(200, json=r) if r else httpx.Response(404, json={"xato": "topilmadi", "matn": ""})

    def set(self, tid, holat):
        self.rows[tid]["holat"] = holat


fake = Fake()
cardpay.httpx = type("H", (), {"request": fake.request, "HTTPError": httpx.HTTPError})


def get(model, *where):
    with SessionLocal() as s:
        return s.scalar(select(model).where(*where).order_by(model.id.desc()))


def count(model, *where):
    with SessionLocal() as s:
        return s.scalar(select(func.count(model.id)).where(*where))


def post(c, url, **data):
    return c.post(url, data=data, follow_redirects=False).headers.get("location", "")


def login(name):
    c = TestClient(app)
    post(c, "/kirish", login=name, password="parol123")
    return c


def tick(hours=0):
    cardpay._next.clear()
    return cardpay.tick(datetime.now().timestamp() + hours * 3600)


admin = TestClient(app)
post(admin, "/admin/kirish", username="admin", password="test-admin")
with SessionLocal() as s:
    for i, n in enumerate(("lola", "nodira")):
        u = m.User(phone=f"+99890111000{i}", first_name=n.capitalize(), username=n, password_hash=sv.hash_password("parol123"), role="client")
        s.add(u)
    o = m.User(phone="+998901119999", first_name="Dokon", username="dokon", password_hash=sv.hash_password("parol123"), role="seller")
    s.add(o)
    s.flush()
    sh = m.Shop(owner_id=o.id, name="Atir", status="active")
    s.add(sh)
    pr = m.Product(seller_id=o.id, name="Krem", price=30000, member_price=28000, stock=10, status="active")
    s.add(pr)
    s.commit()
    PR, SELLER = pr.id, o.id
cl, no = login("lola"), login("nodira")

print("1. Admin usullarni boshqaradi")
ok(pay.card_methods() == ["click", "karta"], "kaliti bor usullar ko'rinadi")
ok("Karta" in cl.get("/app/obuna").text, "obuna sahifasida Karta bor")
ok(post(cl, "/admin/tolovlar/usul", usul="click", yoq="0") != "/admin/tolovlar" and pay.card_methods() == ["click", "karta"], "mijoz usulni o'chira olmaydi")
post(admin, "/admin/tolovlar/usul", usul="click", yoq="0")
ok(pay.card_methods() == ["karta"] and pay.configured() == ["click", "karta"], "Click o'chirildi, kaliti va boshlangan to'lovlari qoldi")
ok("O&#39;chirilgan" in admin.get("/admin/tolovlar").text or "O'chirilgan" in admin.get("/admin/tolovlar").text, "admin sahifasida holat ko'rinadi")
ok(post(cl, "/app/obuna", method="click") == "/app/obuna", "o'chirilgan usul bilan to'lab bo'lmaydi")
post(admin, "/admin/tolovlar/karta-tekshir")
ok("Card Pay ulangan" in admin.get("/admin/tolovlar").text, "ulanishni tekshirish: joyida")
fake.key = "boshqa"
post(admin, "/admin/tolovlar/karta-tekshir")
ok("API kalit noto" in admin.get("/admin/tolovlar").text, "ulanishni tekshirish: kalit xato")
fake.key = "cp_sinov"

print("2. Premium kartaga o'tkazma bilan")
loc = post(cl, "/app/obuna", method="karta")
p = get(m.Payment)
ok(loc == f"/tolov/{p.id}/karta", "Azima'ning o'z sahifasi ochiladi")
fake.down = True
ok("hozir ishlamayapti" in cl.get(loc).text and not get(m.PaymentTx), "Card Pay ishlamasa, xato emas, tushunarli xabar")
fake.down = False
h = cl.get(loc).text
tx = get(m.PaymentTx)
ok("9860 1234 1234 4321" in h and str(tx.amount) in h and tx.amount != p.amount, "karta va aynan to'lanadigan summa ko'rinadi")
cl.get(loc)
ok(count(m.PaymentTx) == 1 and len(fake.rows) == 1, "sahifa yangilansa yangi summa ochilmaydi")
ok(post(cl, "/app/obuna", method="karta") == loc, "tugma qayta bosilsa o'sha to'lov")
ok(no.get(loc, follow_redirects=False).headers["location"] == "/" and no.get(loc + "/holat").json() == {"tolandi": False}, "begona odam ko'rmaydi")
settings.PAYMENT_MODE = "test"
post(cl, f"/tolov/{p.id}", result="ok")
settings.PAYMENT_MODE = "live"
ok(get(m.Payment).status == "pending", "sinov sahifasi orqali tekin to'lab bo'lmaydi")
tick()
ok(get(m.Payment).status == "pending" and not get(m.Subscription, m.Subscription.plan == "premium"), "pul tushmaguncha Premium yo'q")
fake.set(tx.tid, "tolandi")
tick()
sub = get(m.Subscription, m.Subscription.plan == "premium")
ok(get(m.Payment).status == "paid" and sub and sub.method == "karta", "pul tushdi: Premium admin aralashuvisiz yoqildi")
ok(cl.get(loc + "/holat").json() == {"tolandi": True} and cl.get(loc, follow_redirects=False).headers["location"].endswith("/holat"), "sahifa natijaga o'tadi")
end = sub.expires_at
tick()
cl.get(loc)
ok(get(m.Subscription, m.Subscription.plan == "premium").expires_at == end and tick() == 0, "bir to'lov ikki marta hisoblanmaydi")

print("3. Vaqti tugashi va kechikkan pul")
loc = post(no, "/app/obuna", method="karta")
no.get(loc)
t1 = get(m.PaymentTx)
fake.set(t1.tid, "muddati_otdi")
ok("Vaqt tugadi" in no.get(loc).text and count(m.PaymentTx) == 2, "vaqti tugasa o'zidan-o'zi yangi summa ochilmaydi")
post(no, loc)
t2 = get(m.PaymentTx)
ok(t2.id != t1.id and str(t2.amount) in no.get(loc).text, "tugma bosilsa yangi summa")
fake.set(t1.tid, "tolandi")
tick()
ok(get(m.Payment).status == "paid" and get(m.PaymentTx, m.PaymentTx.id == t2.id).state == 1, "eski summaga kechikkan pul ham hisoblanadi")
fake.set(t2.tid, "tolandi")
n = count(m.Notification, m.Notification.text.like("Ikki marta%"))
tick()
ok(count(m.Notification, m.Notification.text.like("Ikki marta%")) == n + 1 and count(m.Subscription, m.Subscription.plan == "premium") == 2, "ikkinchi pul: adminga xabar, obuna ikki marta uzaymaydi")

print("4. Buyurtma")


def buy(qty=1):
    post(cl, f"/app/savat/qosh/{PR}", qty=qty)
    return post(cl, "/app/savat/buyurtma", delivery="home", address="Uy 1", method="karta")


loc = buy()
o = get(m.Order)
ok(o and o.method == "karta" and loc.endswith("/karta"), "buyurtma karta bilan")
cl.get(loc)
tx = get(m.PaymentTx)
with SessionLocal() as s:
    s.get(m.Order, o.id).created_at = datetime.now() - timedelta(minutes=70)
    s.commit()
    pay.expire_orders(s)
ok(get(m.Order).status == "new", "summa olgan mijoz pul o'tkazayotganda buyurtma bekor bo'lmaydi")
fake.set(tx.tid, "tolandi")
tick()
ok(get(m.Order).paid and count(m.Notification, m.Notification.user_id == SELLER) == 1, "pul tushdi: sotuvchiga xabar bordi")
loc = buy()
cl.get(loc)
o, tx = get(m.Order), get(m.PaymentTx)
fake.set(tx.tid, "muddati_otdi")
with SessionLocal() as s:
    s.get(m.Order, o.id).created_at = datetime.now() - timedelta(minutes=70)
    s.get(m.PaymentTx, tx.id).provider_time -= 3600_000
    s.commit()
    pay.expire_orders(s)
ok(get(m.Order).status == "cancelled" and "pul o&#39;tkazmang" in cl.get(loc).text, "to'lanmagan buyurtma bekor, sahifa ogohlantiradi")
fake.set(tx.tid, "tolandi")
tick()
o = get(m.Order)
ok(o.status == "cancelled" and o.refund == "due" and "Pul qaytarish kerak" in admin.get("/admin/tolovlar").text, "bekor buyurtmaga tushgan pul qaytarish ro'yxatida")
ok("100000 so" in cl.get(buy(5)).text, "chegaradan katta summa: sababi yoziladi")

print("5. Click ishlamay qolganda")
post(admin, "/admin/tolovlar/usul", usul="click", yoq="1")
post(cl, f"/app/savat/qosh/{PR}", qty=1)
ok("my.click.uz" in post(cl, "/app/savat/buyurtma", delivery="home", address="Uy 1", method="click"), "Click bilan boshlandi")
o = get(m.Order)
post(admin, "/admin/tolovlar/usul", usul="click", yoq="0")
ok(post(cl, f"/app/buyurtma/{o.id}/tolash").endswith("/karta") and get(m.Order).method == "karta", "Click o'chirilgach o'sha buyurtma kartaga o'tadi")
post(admin, "/admin/tolovlar/usul", usul="karta", yoq="0")
ok(pay.card_methods() == [] and cl.get("/app/obuna").status_code == 200, "hammasi o'chirilsa sahifalar ishlaydi")
cl.get(post(cl, f"/app/buyurtma/{o.id}/tolash"))
post(admin, "/admin/tolovlar/usul", usul="karta", yoq="1")

print("6. Kuzatuv")
loc = post(cl, f"/app/buyurtma/{o.id}/tolash")
cl.get(loc)
tx = get(m.PaymentTx)
fake.down = True
try:
    tick()
except cardpay.CardPayError:
    pass
fake.down = False
fake.set(tx.tid, "muddati_otdi")
with SessionLocal() as s:
    s.get(m.PaymentTx, tx.id).provider_time -= cardpay.LATE + 3600_000
    s.commit()
tick()
ok(get(m.PaymentTx, m.PaymentTx.id == tx.id).state == -1, "24 soatdan keyin kuzatuv to'xtaydi")
settings.CARDPAY_API_KEY, n = "", fake.calls
ok(tick() == 0 and fake.calls == n and "karta" not in pay.card_methods(), "kalit bo'lmasa hech narsa so'ralmaydi")

print(f"\nNatija: {passed} o'tdi, {failed} xato")
sys.exit(1 if failed else 0)
