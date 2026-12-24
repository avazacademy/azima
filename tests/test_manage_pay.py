"""Bo'sh bazada: admin salon/do'kon qo'shadi, qo'shilish to'lovi, Click va Payme.  python -m tests.test_manage_pay"""
import base64, hashlib, os, sys, tempfile
from datetime import date, datetime, timedelta

os.environ.update(SECRET_KEY="test", ADMIN_PASSWORD="test-admin", SMS_MODE="test", TEST_SMS_CODE="1111", PAYMENT_MODE="live",
                  TELEGRAM_BOT_TOKEN="", DEMO_LOGINS="0", CLICK_SERVICE_ID="77", CLICK_MERCHANT_ID="88",
                  CLICK_SECRET_KEY="ck", PAYME_MERCHANT_ID="pm", PAYME_KEY="pk",
                  DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db"))
import logging  # noqa: E402
logging.disable(logging.WARNING)
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.config import settings  # noqa: E402
from app import models as m, services as sv, payments as pay  # noqa: E402

passed = failed = 0


def ok(cond, name):
    global passed, failed
    passed, failed = passed + bool(cond), failed + (not cond)
    print("  ✓" if cond else "  ✗", name)


def get(model, *where):
    with SessionLocal() as s:
        return s.scalar(select(model).where(*where).order_by(model.id.desc()))


def post(c, url, **data):
    return c.post(url, data=data, follow_redirects=False).headers.get("location", "")


def login(name, pw="parol123"):
    c = TestClient(app)
    post(c, "/kirish", login=name, password=pw)
    return c


def click(pid, amount, action, trans="555", prepare="", error="0", key="ck"):
    t = "2026-12-24 10:00:00"
    sign = hashlib.md5(f"{trans}77{key}{pid}{prepare}{amount}{action}{t}".encode()).hexdigest()
    return TestClient(app).post("/tolov/click/" + ("prepare" if action == 0 else "complete"), data=dict(
        click_trans_id=trans, service_id="77", merchant_trans_id=pid, merchant_prepare_id=prepare, amount=amount,
        action=action, error=error, sign_time=t, sign_string=sign)).json()


def payme(method, key="pk", **params):
    return TestClient(app).post("/tolov/payme", json={"id": 1, "method": method, "params": params}, headers={
        "Authorization": "Basic " + base64.b64encode(f"Paycom:{key}".encode()).decode()}).json()


print("1. Admin salon qo'shadi, qo'shilish to'lovi")
admin = TestClient(app)
post(admin, "/admin/kirish", username="admin", password="test-admin")
post(admin, "/admin/salonlar/qoshilish-narxi", join_fee="300000")
new = dict(owner_phone="+998901234567", owner_name="Dilnoza", login="dilnoza", password="parol123", name="Lola", district="Denov",
           open_weekday="09:00-20:00", open_saturday="09:00-20:00", open_sunday="09:00-20:00", join_fee="250000", auto_confirm="1")
ok(post(admin, "/admin/salonlar/yangi", **{**new, "open_weekday": "ertalab"}).endswith("/yangi")
   and not get(m.User, m.User.username == "dilnoza"), "xato ish vaqti rad etiladi, yarim hisob qolmaydi")
loc = post(admin, "/admin/salonlar/yangi", **new)
sal = get(m.Salon)
ok(sal and sal.status == "unpaid" and sal.join_fee == 250000 and f"/admin/salonlar/{sal.id}" in loc, "salon qo'shildi, to'lov kutilmoqda")
ok(post(admin, "/admin/salonlar/yangi", **{**new, "name": "Ikkinchi"}).endswith("/yangi"), "bir egaga ikkinchi salon ochilmaydi")
post(admin, f"/admin/salonlar/{sal.id}/xizmat", name="Soch kesish", category="Soch", price="80 000", duration="60", discount="10")
x = get(m.Service)
ok(x and x.price == 80000 and x.active, "xizmat qo'shildi")
post(admin, f"/admin/salonlar/{sal.id}/xizmat/{x.id}", name="Soch kesish VIP", category="Soch", price="90000", duration="60",
     discount="0", active="1")
ok(get(m.Service).name == "Soch kesish VIP" and get(m.Service).price == 90000, "xizmat tahrirlandi")
post(admin, f"/admin/salonlar/{sal.id}/xizmat", name="Vaqtincha", category="Soch", price="1000")
post(admin, f"/admin/salonlar/{sal.id}/xizmat/{get(m.Service).id}/ochir")
ok(get(m.Service).id == x.id, "xizmat o'chirildi")

cl = TestClient(app)
post(cl, "/royxat/1", first_name="Madina", phone="+998907654321", agree="1", region="Surxondaryo viloyati", district="Denov")
post(cl, "/royxat/2", username="madina", password="parol123", password2="parol123")
post(cl, "/royxat/3", code="1111")
day = (date.today() + timedelta(days=2)).isoformat()
ok("Lola" not in cl.get("/app/salonlar").text, "to'lanmagan salon mijozga ko'rinmaydi")
ok(post(cl, f"/app/yozilish/{x.id}", d=day, t="10:00") == "/app/salonlar", "to'lanmagan salonga yozilib bo'lmaydi")
owner = login("dilnoza")
ok("250 000" in owner.get("/salon").text, "egasi panelida to'lov summasini ko'radi")
loc = post(owner, "/salon/qoshilish", method="click")
p = get(m.Payment)
ok(loc.startswith("https://my.click.uz/") and f"transaction_param={p.id}" in loc and "amount=250000" in loc, "Click havolasi to'g'ri")

print("2. Click")
ok(click(p.id, "250000", 0, key="xato")["error"] == -1, "soxta imzo rad etiladi")
ok(click(p.id, "1000", 0)["error"] == -2, "noto'g'ri summa rad etiladi")
ok(click(99999, "250000", 0)["error"] == -5, "yo'q to'lov rad etiladi")
ok(click(p.id, "250000", 1, trans="1", prepare=str(p.id))["error"] == -6, "prepare'siz complete rad etiladi")
r = click(p.id, "250000.00", 0)
ok(r["error"] == 0 and r["merchant_prepare_id"] == p.id, "prepare o'tdi")
ok(get(m.Salon).status == "unpaid", "prepare'dan keyin hali faol emas")
ok(click(p.id, "250000.00", 1, prepare=str(p.id))["error"] == 0 and get(m.Salon).status == "active", "complete: salon faollashdi")
ok(click(p.id, "250000.00", 1, prepare=str(p.id))["error"] == -4, "takroriy complete: allaqachon to'langan")
ok("Lola" in cl.get("/app/salonlar").text, "endi mijozga ko'rinadi")
ok(post(cl, f"/app/yozilish/{x.id}", d=day, t="10:00").startswith("/app/tasdiq/"), "mijoz joy band qildi")
ok(cl.get(f"/app/yozilish/{x.id}?d=xato").status_code == 200, "noto'g'ri sana 500 bermaydi")
post(cl, "/app/obuna", method="click")
p = get(m.Payment)
click(p.id, "45000", 0, trans="9")
ok(click(p.id, "45000", 1, trans="9", prepare=str(p.id), error="-5017")["error"] == -9 and get(m.Payment).status == "failed",
   "Click xatosi: to'lov o'tmadi")

print("3. Do'konlar")
shop = dict(owner_phone="+998935551122", owner_name="Aziz", login="aziz", password="parol123", name="Atir Olami",
            kind="Parfyumeriya", commission="15", cash_on="1", card_on="1")
post(admin, "/admin/dokonlar/yangi", **shop)
sh = get(m.Shop)
ok(sh and sh.kind == "Parfyumeriya" and sh.commission == 15, "parfyumeriya do'koni qo'shildi")
post(admin, f"/admin/dokonlar/{sh.id}/mahsulot", name="Atir 50 ml", category="Parfyumeriya", price="200000", member_price="180000", stock="10")
pr = get(m.Product)
ok(pr and pr.status == "active" and pr.stock == 10, "admin mahsulot qo'shdi")
ok("Atir 50 ml" in cl.get("/app/dokon?tur=Parfyumeriya").text and "Atir Olami" in cl.get(f"/app/dokon?d={sh.id}").text,
   "mijoz do'konni va mahsulotni ko'radi")
seller = login("aziz")


def order(method):
    post(cl, f"/app/savat/qosh/{pr.id}", qty=1)
    return post(cl, "/app/savat/buyurtma", delivery="pickup", salon_id=sal.id, method=method)


order("naqd")
o = get(m.Order)
ok(o.method == "naqd" and not o.paid, "naqd buyurtma yetkazilguncha to'lanmagan")
for a in ("qabul", "yolga", "yetkazildi"):
    post(seller, f"/sotuvchi/buyurtma/{o.id}/{a}")
ok(get(m.Order).paid and get(m.Order).status == "delivered", "naqd: yetkazilgach to'langan")

print("4. Payme")
loc = order("payme")
p, o = get(m.Payment), get(m.Order)
raw = base64.b64decode(loc.rsplit("/", 1)[1]).decode()
ok(f"ac.payment_id={p.id}" in raw and f"a={o.total * 100}" in raw, "Payme havolasi to'g'ri")
post(seller, f"/sotuvchi/buyurtma/{o.id}/qabul")
ok(get(m.Order).status == "new", "to'lanmagan karta buyurtmasini do'kon qabul qila olmaydi")
acc, amt = {"payment_id": str(p.id)}, o.total * 100
ok(payme("CheckPerformTransaction", key="xato", amount=amt, account=acc)["error"]["code"] == -32504, "noto'g'ri kalit rad etiladi")
ok(payme("CheckPerformTransaction", amount=1, account=acc)["error"]["code"] == -31001, "noto'g'ri summa")
ok(payme("CheckPerformTransaction", amount=amt, account={"payment_id": "9999"})["error"]["code"] == -31050, "yo'q to'lov")
ok(payme("CheckPerformTransaction", amount=amt, account=acc)["result"]["allow"], "tekshiruv o'tdi")
t1 = payme("CreateTransaction", id="tx1", time=1000, amount=amt, account=acc)["result"]
ok(t1["state"] == 1 and payme("CreateTransaction", id="tx1", time=1000, amount=amt, account=acc)["result"] == t1, "yaratish takrorlansa ham bir xil")
ok(payme("CreateTransaction", id="tx2", time=1000, amount=amt, account=acc)["error"]["code"] == -31052, "ikkinchi tranzaksiya ochilmaydi")
r1 = payme("PerformTransaction", id="tx1")["result"]
ok(r1["state"] == 2 and get(m.Order).paid and payme("PerformTransaction", id="tx1")["result"] == r1, "bajarildi, buyurtma to'landi")
ok(payme("CheckTransaction", id="tx1")["result"]["state"] == 2 and payme("CheckTransaction", id="yoq")["error"]["code"] == -31003, "holat so'rovi")
ok(len(payme("GetStatement", **{"from": 0, "to": 5000})["result"]["transactions"]) == 1, "hisobot")
ok(payme("CancelTransaction", id="tx1", reason=5)["result"]["state"] == -2 and get(m.Order).status == "cancelled", "yetkazilmagan buyurtma puli qaytadi")
order("payme")
p, o = get(m.Payment), get(m.Order)
acc = {"payment_id": str(p.id)}
payme("CreateTransaction", id="tx3", time=9000, amount=amt, account=acc)
payme("PerformTransaction", id="tx3")
for a in ("qabul", "yolga", "yetkazildi"):
    post(seller, f"/sotuvchi/buyurtma/{o.id}/{a}")
ok(payme("CancelTransaction", id="tx3", reason=5)["error"]["code"] == -31007, "yetkazilganini qaytarib bo'lmaydi")
with SessionLocal() as s:
    mo = sv.shop_money(s.scalars(select(m.Order).where(m.Order.status == "delivered")).all(), 15)
ok(mo["n_cash"] == 1 and mo["n_card"] == 1 and mo["gross"] == 360000 and mo["commission"] == 54000 and mo["balance"] == 126000,
   "hisob-kitob: karta, naqd, komissiya")

print("5. To'lanmagan buyurtma, usullar, o'chirish")
order("click")
o = get(m.Order)
stock = get(m.Product).stock
with SessionLocal() as s:
    s.get(m.Order, o.id).created_at = datetime.now() - timedelta(hours=2)
    s.commit()
    pay.expire_orders(s)
ok(get(m.Order).status == "cancelled" and get(m.Product).stock == stock + 1, "1 soatda to'lanmagan buyurtma bekor, ombor qaytdi")
ok(click(get(m.Payment).id, str(o.total), 0, trans="77")["error"] == -9, "bekor buyurtmaga pul qabul qilinmaydi")
post(seller, "/sotuvchi/profil", name="Atir Olami", kind="Parfyumeriya", cash_on="1")
n = get(m.Order).id
order("click")
ok(get(m.Order).id == n, "do'kon kartani o'chirsa, karta bilan buyurtma berilmaydi")
for u in ("/sotuvchi", "/sotuvchi/mahsulotlar", "/sotuvchi/mijozlar", "/sotuvchi/hisob", "/sotuvchi/profil"):
    ok(seller.get(u).status_code == 200, u)
for u in ("/salon", "/salon/xizmatlar", "/salon/tarif", "/salon/jadval", "/salon/menu", "/salon/statistika"):
    ok(owner.get(u).status_code == 200, u)
for u in ("/admin", "/admin/salonlar", "/admin/salonlar/yangi", f"/admin/salonlar/{sal.id}", "/admin/dokonlar", "/admin/dokonlar/yangi",
          f"/admin/dokonlar/{sh.id}", "/admin/tolovlar", "/admin/foydalanuvchilar", "/admin/mahsulotlar", "/admin/shikoyatlar"):
    ok(admin.get(u).status_code == 200, u)
for u in ("/app", "/app/savat", "/app/obuna", "/app/toy", "/app/yozilishlarim", "/app/profil", "/app/bonus", f"/app/salon/{sal.id}", f"/app/mahsulot/{pr.id}"):
    ok(cl.get(u).status_code == 200, u)
ok(cl.get("/admin/salonlar", follow_redirects=False).status_code == 303, "mijoz admin bo'limiga kira olmaydi")
ok(post(seller, f"/admin/salonlar/{sal.id}/ochirish") and get(m.Salon).status == "active", "begona salonni o'chira olmaydi")
post(admin, f"/admin/dokonlar/{sh.id}/holat")
ok("Atir 50 ml" not in cl.get("/app/dokon").text, "yopilgan do'kon mahsuloti ko'rinmaydi")
post(admin, f"/admin/salonlar/{sal.id}/ochirish")
ok(get(m.Salon).status == "deleted" and get(m.Booking).status == "cancelled", "salon o'chirildi, kelgusi yozilish bekor")
ok(login("dilnoza").get("/app").status_code == 200, "sobiq egasi mijoz bo'lib qoladi")
post(admin, "/admin/salonlar/yangi", **{**new, "name": "Yangi", "join_fee": "0"})
s2 = get(m.Salon)
ok(s2.name == "Yangi" and s2.status == "active", "to'lovsiz salon darhol faol")
post(admin, f"/admin/salonlar/{s2.id}/tahrir", name="Yangi", district="Denov", join_fee="100000")
ok(get(m.Salon).status == "unpaid", "summa qo'yilsa, to'lovgacha yashirinadi")
post(admin, f"/admin/salonlar/{s2.id}/tolandi")
ok(get(m.Salon).status == "active" and get(m.Payment).provider == "naqd", "admin naqd to'lovni qabul qildi")
post(admin, f"/admin/salonlar/{s2.id}/ochirish")
ok(get(m.Salon).id == sal.id, "tarixi yo'q salon butunlay o'chadi")

print("6. Kalitlar yo'q bo'lsa")
settings.CLICK_SECRET_KEY = settings.PAYME_KEY = ""
ok(pay.card_methods() == [], "karta usullari ko'rinmaydi")
ok(cl.get("/app/obuna").status_code == 200 and post(cl, "/app/obuna", method="click") == "/app/obuna", "obuna tekin ochilmaydi")
ok(click(1, "1", 0)["error"] == -8 and "error" in payme("CheckTransaction", key="", id="tx1"), "sozlanmagan callback yopiq")
with SessionLocal() as s:
    ok(s.scalar(select(func.count(m.User.id)).where(m.User.username.in_(["mijoz", "salonchi", "dokonchi"]))) == 0, "demo hisoblar ochilmaydi")

print(f"\nNatija: {passed} o'tdi, {failed} xato")
sys.exit(1 if failed else 0)
