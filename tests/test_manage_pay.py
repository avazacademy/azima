"""Bo'sh bazada: salonlar (bepul), do'konlar, Click va Payme.  python -m tests.test_manage_pay"""
import base64, hashlib, os, re, sys, tempfile
from datetime import date, datetime, timedelta

os.environ.update(SECRET_KEY="test", ADMIN_PASSWORD="test-admin", PAYMENT_MODE="live",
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


print("1. Admin salon qo'shadi")
admin = TestClient(app)
post(admin, "/admin/kirish", username="admin", password="test-admin")
new = dict(owner_phone="+998901234567", owner_name="Dilnoza", login="dilnoza", password="parol123", name="Lola", district="Denov",
           open_weekday="09:00-20:00", open_saturday="09:00-20:00", open_sunday="09:00-20:00", auto_confirm="1")
ok(post(admin, "/admin/salonlar/yangi", **{**new, "open_weekday": "ertalab"}).endswith("/yangi")
   and not get(m.User, m.User.username == "dilnoza"), "xato ish vaqti rad etiladi, yarim hisob qolmaydi")
loc = post(admin, "/admin/salonlar/yangi", **new)
sal = get(m.Salon)
ok(sal and sal.status == "active" and f"/admin/salonlar/{sal.id}" in loc, "salon qo'shildi va to'lovsiz darhol faol")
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
day = (date.today() + timedelta(days=2)).isoformat()
ok("Lola" in cl.get("/app/salonlar").text, "salon mijozga ko'rinadi")
owner = login("dilnoza")
ok("so'm/oy" not in owner.get("/salon/menu").text and owner.get("/salon/tarif").status_code == 404, "salonchidan pul so'ralmaydi")
ok(post(cl, f"/app/yozilish/{x.id}", d=day, t="10:00").startswith("/app/tasdiq/"), "mijoz joy band qildi")
ok(cl.get(f"/app/yozilish/{x.id}?d=xato").status_code == 200, "noto'g'ri sana 500 bermaydi")
loc = post(cl, "/app/obuna", method="click")
p = get(m.Payment)
ok(loc.startswith("https://my.click.uz/") and f"transaction_param={p.id}" in loc and "amount=45000" in loc, "Click havolasi to'g'ri")

print("2. Click")
ok(click(p.id, "45000", 0, key="xato")["error"] == -1, "soxta imzo rad etiladi")
ok(click(p.id, "1000", 0)["error"] == -2, "noto'g'ri summa rad etiladi")
ok(click(99999, "45000", 0)["error"] == -5, "yo'q to'lov rad etiladi")
ok(click(p.id, "45000", 1, trans="1", prepare=str(p.id))["error"] == -6, "prepare'siz complete rad etiladi")
r = click(p.id, "45000.00", 0)
ok(r["error"] == 0 and r["merchant_prepare_id"] == p.id, "prepare o'tdi")
ok(get(m.Payment).status == "processing", "prepare'dan keyin hali to'lanmagan")
ok(click(p.id, "45000.00", 1, prepare=str(p.id))["error"] == 0 and get(m.Subscription).plan == "premium", "complete: obuna faollashdi")
ok(click(p.id, "45000.00", 1, prepare=str(p.id))["error"] == -4, "takroriy complete: allaqachon to'langan")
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
    post(seller, f"/sotuvchi/buyurtma/{o.id}/{a}", boglandi=1)
ok(get(m.Order).paid and get(m.Order).status == "delivered", "naqd: yetkazilgach to'langan")

print("4. Payme")
loc = order("payme")
p, o = get(m.Payment), get(m.Order)
raw = base64.b64decode(loc.rsplit("/", 1)[1]).decode()
ok(f"ac.payment_id={p.id}" in raw and f"a={o.total * 100}" in raw, "Payme havolasi to'g'ri")
post(seller, f"/sotuvchi/buyurtma/{o.id}/qabul", boglandi=1)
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
    post(seller, f"/sotuvchi/buyurtma/{o.id}/{a}", boglandi=1)
ok(payme("CancelTransaction", id="tx3", reason=5)["error"]["code"] == -31007, "yetkazilganini qaytarib bo'lmaydi")
with SessionLocal() as s:
    mo = sv.shop_report(s, s.get(m.Shop, sh.id))
ok(mo["n_cash"] == 1 and mo["n_card"] == 1 and mo["gross"] == 360000 and mo["commission"] == 54000 and mo["balance"] == 126000,
   "hisob-kitob: karta, naqd, komissiya")

print("4a. Do'kon hisobi: komissiya, oylik, daftar")


def rep(oy="hammasi"):
    with SessionLocal() as s:
        per = sv.month_period(oy)
        return sv.shop_report(s, s.get(m.Shop, sh.id), per["start"], per["end"])


ok(rep("")["gross"] == 360000 and rep("2026-01")["gross"] == 0 and rep("xato")["n"] == 2, "savdo oy bo'yicha ajraladi")
base = dict(name="Atir Olami", kind="Parfyumeriya", cash_on="1", card_on="1")
H, T = f"/admin/dokonlar/{sh.id}/hisob", f"/admin/dokonlar/{sh.id}/tahrir"
post(admin, T, **base, billing="commission", commission="40")
ok(get(m.Shop).commission == 40 and rep()["commission"] == 54000, "foiz o'zgarsa eski savdo komissiyasi o'zgarmaydi")
for d in (dict(kind="payout", amount="0", method="naqd"), dict(kind="x", amount="5", method="naqd"), dict(kind="payout", amount="-5", method="karta"),
          dict(kind="payout", amount="5", method="x")):
    post(admin, H, **d)
ok(get(m.ShopEntry) is None, "xato yozuv daftarga tushmaydi")
for _ in range(2):
    post(admin, H, kind="payout", amount="100000", method="karta", note="dekabr")
ok(rep()["payout"] == 100000 and rep()["balance"] == 26000, "do'konga berilgan pul bir marta yoziladi")
post(admin, H, kind="payout", amount="26000", method="naqd")
ok(rep()["balance"] == 0 and "Hisob teng" in seller.get("/sotuvchi/hisob").text, "to'liq berilgach qarz qolmaydi")
post(admin, f"{H}/{get(m.ShopEntry).id}/bekor")
ok(rep()["balance"] == 26000 and get(m.ShopEntry).void, "bekor qilingan yozuv qoldiqqa kirmaydi, tarixda qoladi")
post(seller, H, kind="payout", amount="999", method="naqd")
ok(rep()["balance"] == 26000, "do'kon egasi daftarga yoza olmaydi")
post(admin, T, **base, billing="monthly", monthly_fee="")
ok(get(m.Shop).billing == "commission", "oylik summasiz saqlanmaydi")
post(admin, T, **base, billing="monthly", monthly_fee="300 000")
ok(rep()["monthly"] == 300000 and rep()["balance"] == -274000 and get(m.Shop).monthly_next == sv.next_month(date.today()),
   "oylikka o'tganda birinchi to'lov yoziladi")
admin.get(H), seller.get("/sotuvchi/hisob")
post(admin, T, **base, billing="commission", commission="15")
post(admin, T, **base, billing="monthly", monthly_fee="300000")
ok(rep()["monthly"] == 300000, "bir oy ikki marta yozilmaydi")
order("naqd")
for a in ("qabul", "yolga", "yetkazildi"):
    post(seller, f"/sotuvchi/buyurtma/{get(m.Order).id}/{a}", boglandi=1)
ok(get(m.Order).fee == 0 and rep()["commission"] == 54000 and rep()["n_cash"] == 2, "oylik do'kondan komissiya olinmaydi")
ok("274 000" in seller.get("/sotuvchi/hisob").text and "300 000" in seller.get("/sotuvchi/profil").text and "274 000" in admin.get("/admin/dokonlar").text,
   "qarz do'kon egasi va adminga ko'rinadi")
post(seller, "/sotuvchi/hisob/tolash", method="click")
p = get(m.Payment)
ok(p.purpose == "shop_fee" and p.amount == 274000, "qarz uchun to'lov ochiladi")
click(p.id, "274000", 0, trans="901")
click(p.id, "274000", 1, trans="901", prepare=str(p.id))
click(p.id, "274000", 1, trans="901", prepare=str(p.id))
ok(rep()["income"] == 274000 and rep()["balance"] == 0, "onlayn to'lov daftarga bir marta tushadi")
post(admin, f"{H}/{get(m.ShopEntry).id}/bekor")
ok(not get(m.ShopEntry).void, "onlayn to'lov yozuvi bekor qilinmaydi")
ok(post(seller, "/sotuvchi/hisob/tolash", method="click") == "/sotuvchi/hisob", "qarz bo'lmasa to'lov ochilmaydi")
nxt = get(m.Shop).monthly_next
with SessionLocal() as s:
    ok(sv.charge_monthly(s, today=nxt - timedelta(days=1)) == 0 and sv.charge_monthly(s, today=sv.next_month(nxt)) == 2
       and sv.charge_monthly(s, today=sv.next_month(nxt)) == 0, "har oy bir marta yoziladi")
    s.get(m.Shop, sh.id).status = "blocked"
    s.commit()
    ok(sv.charge_monthly(s, today=date(2030, 1, 1)) == 0, "yopilgan do'konga oylik yozilmaydi")
    s.get(m.Shop, sh.id).status = "active"
    s.get(m.Order, get(m.Order).id).fee = None
    s.commit()
    sv.fill_old_fees(s)
ok(get(m.Order).fee is not None, "eski buyurtma komissiyasi to'ldiriladi")
ok(sv.next_month(date(2026, 12, 24)) == date(2027, 1, 24) and sv.next_month(date(2026, 1, 31)) == date(2026, 3, 1)
   and sv.next_month(date(2026, 11, 30)) == date(2027, 1, 1) and sv.next_month(date(2026, 12, 31)) == date(2027, 2, 1), "oy hisobi")
for u in (H, H + "?oy=hammasi", H + "?oy=2026-11", H + "?oy=9999-99", "/admin/dokonlar?oy=hammasi", "/admin/tolovlar"):
    ok(admin.get(u).status_code == 200, u)
ok(seller.get("/sotuvchi/hisob?oy=hammasi").status_code == 200 and seller.get(H, follow_redirects=False).status_code == 303, "begona hisob yopiq")
post(admin, T, **base, billing="commission", commission="15")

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
K, PM = "/sotuvchi/kategoriyalar", "/sotuvchi/mahsulotlar"
with SessionLocal() as s:
    AZ_ = s.get(m.Shop, sh.id).owner_id
cats = lambda uid=None: sv.product_categories(SessionLocal(), uid or AZ_)
pcat = lambda: get(m.Product, m.Product.id == pr.id).category
ok(cats()[:15] == sv.PRODUCT_CATEGORIES and "1 ta mahsulot" in seller.get(K).text, "kategoriyalar: boshida tayyor ro'yxat")
post(seller, K, names="Lab  parvarishi\r\nVitaminlar, Qo\u2019l kremi\nvitaminlar\nparfyumeriya\n\n<b>x</b>")
ok(cats()[15:] == ["Lab parvarishi", "Vitaminlar", "Qo'l kremi", "<b>x</b>"] and "<b>x</b>" not in seller.get(K).text, "bir yo'la bir nechta qo'shish, takrori tushib qoladi")
ok("Lab parvarishi" in seller.get(PM).text and len(cats(1)) == 15, "mahsulot formasida ko'rinadi, boshqa sotuvchiga tegmaydi")
post(seller, K + "/nomi", old="Parfyumeriya", name="Atirlar")
ok(pcat() == "Atirlar" and "Parfyumeriya" not in cats() and cats()[2] == "Atirlar", "nomi o'zgarsa mahsulot ham birga o'tadi")
post(seller, K + "/nomi", old="Atirlar", name="VITAMINLAR")
post(seller, K + "/nomi", old="Atirlar", name=" ")
post(seller, K + "/nomi", old="Yo'q narsa", name="Yangi")
post(seller, K + "/ochir", old="Atirlar")
post(seller, K + "/ochir", old="Atirlar", to="Yo'q narsa")
ok(pcat() == "Atirlar" and len(cats()) == 19, "bor nom, bo'sh nom, mahsulotli kategoriyani joy ko'rsatmay o'chirish o'tmaydi")
post(seller, K + "/ochir", old="Atirlar", to="Vitaminlar")
post(seller, K + "/ochir", old="Soch parvarishi")
ok(pcat() == "Vitaminlar" and len(cats()) == 17 and "Soch parvarishi" not in cats(), "o'chirilsa mahsulot tanlangan joyga o'tadi")
pz = get(m.Product, m.Product.id == pr.id)
base_ = dict(stock=pz.stock, price=pz.price, member_price=pz.member_price)
post(seller, f"{PM}/{pr.id}", **base_, category="Lab parvarishi")
post(seller, f"{PM}/{pr.id}", **base_, category="Begona")
ok(pcat() == "Lab parvarishi", "mahsulotning kategoriyasi tahrirda o'zgaradi")
seller.post(PM, data=dict(name="Balzam", brand="B", price="1000", member_price="900", stock="1", category="__new", new_category="Balzamlar", skin="Hammasi"),
            files={"certificate": ("c.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40, "image/png")})
with SessionLocal() as s:
    ok("Balzamlar" in s.scalars(sv.select(m.ShopCategory.name).where(m.ShopCategory.seller_id == AZ_, m.ShopCategory.kind == "cat")).all(), "formada yozilgan yangi kategoriya ham ro'yxatga tushadi")
    s.delete(s.scalar(sv.select(m.Product).where(m.Product.name == "Balzam")))
    s.commit()
post(seller, K, names="\n".join(f"Tur {i}" for i in range(90)))
ok(len(cats()) == sv.MAX_CATEGORIES, "eng ko'pi 60 ta")
with SessionLocal() as s:
    sv.save_shop_list(s, AZ_, "cat", [])
    s.get(m.Product, pr.id).category = "Parfyumeriya"
    s.commit()
ok(cl.get(K, follow_redirects=False).status_code == 303, "mijozga yopiq")
N = "/sotuvchi/teri-turlari"
skins, pskin = lambda: sv.shop_list(SessionLocal(), AZ_, "skin"), lambda: get(m.Product, m.Product.id == pr.id).skin_types
ok(skins() == ["Hammasi"] + sv.SKIN_TYPES and "1 ta mahsulot" in seller.get(N).text and "Teri turlari (6)" in seller.get(N).text, "teri turlari: tayyor ro'yxat")
post(seller, N, names="Muammoli, Yetuk\nquruq")
ok(skins()[6:] == ["Muammoli", "Yetuk"] and "Muammoli" in seller.get(PM).text and "Muammoli" not in cats(), "teri turlari birdaniga qo'shiladi, kategoriyaga aralashmaydi")
post(seller, f"{PM}/{pr.id}", **base_, category="Parfyumeriya", skin="Muammoli")
ok(pskin() == "Muammoli" and pcat() == "Parfyumeriya", "mahsulotning teri turi tahrirda o'zgaradi")
post(seller, N + "/nomi", old="Muammoli", name="Husnbuzarli, teri")
ok(pskin() == "Husnbuzarli teri" and "Muammoli" not in skins(), "teri turi nomi mahsulotda ham o'zgaradi")
post(seller, N + "/nomi", old="Quruq", name="Suhoy")
post(seller, N + "/nomi", old="Hammasi", name="Barchasi")
post(seller, N + "/ochir", old="Hammasi")
ok("Quruq" in skins() and skins()[0] == "Hammasi", "teri testi nomlari va Hammasi himoyalangan")
with SessionLocal() as s:
    s.get(m.Product, pr.id).skin_types = "Quruq, Yetuk"
    s.commit()
post(seller, f"{PM}/{pr.id}", **base_, skin="Quruq, Yetuk")
post(seller, N + "/ochir", old="Quruq")
ok(pskin() == "Quruq, Yetuk" and "Quruq" in skins(), "band turni joy ko'rsatmay o'chirib bo'lmaydi")
post(seller, N + "/ochir", old="Quruq", to="Yetuk")
post(seller, N + "/ochir", old="Husnbuzarli teri")
ok(pskin() == "Yetuk" and "Quruq" not in skins() and len(skins()) == 6, "ikki turli mahsulotda ham to'g'ri almashadi")
seller.post(PM, data=dict(name="Sertifikatsiz", brand="B", price="1000", stock="1", category="__new", new_category="Arvoh", skin="__new", new_skin="Arvoh teri"))
ok("Arvoh" not in cats() and "Arvoh teri" not in skins(), "mahsulot saqlanmasa yangi nomlar ro'yxatga tushmaydi")
ok(cl.get(N, follow_redirects=False).status_code == 303 and seller.get(N).status_code == 200, "teri turlari: sahifa ochiladi, mijozga yopiq")
with SessionLocal() as s:
    sv.save_shop_list(s, AZ_, "skin", [])
    s.get(m.Product, pr.id).skin_types = "Hammasi"
    s.commit()
for u in (K, "/sotuvchi", "/sotuvchi/mahsulotlar", "/sotuvchi/mijozlar", "/sotuvchi/hisob", "/sotuvchi/profil"):
    ok(seller.get(u).status_code == 200, u)
for u in ("/salon", "/salon/xizmatlar", "/salon/jadval", "/salon/menu", "/salon/statistika", "/salon/profil", "/salon/aksiya", "/salon/sharhlar", "/salon/mijozlar"):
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
post(admin, "/admin/salonlar/yangi", **{**new, "name": "Yangi"})
s2 = get(m.Salon)
ok(s2.name == "Yangi" and s2.status == "active", "o'chirilgan salon egasiga yangisi ochiladi")
post(admin, f"/admin/salonlar/{s2.id}/ochirish")
ok(get(m.Salon).id == sal.id, "tarixi yo'q salon butunlay o'chadi")

print("6. Salon egasi o'zi ariza beradi")
ap = TestClient(app)
ap.get("/kirish?rol=salon")
post(ap, "/royxat/1", first_name="Nargiza", phone="+998901112233", agree="1", region="Surxondaryo viloyati", district="Denov")
ok(post(ap, "/royxat/2", username="nargiza", password="parol123", password2="parol123") == "/app/salon-ochish", "ro'yxatdan o'tgach ariza sahifasi ochiladi")
ok(ap.get("/app/salon-ochish").status_code == 200, "/app/salon-ochish")
ok(post(ap, "/app/salon-ochish", name="", district="Denov", address="x") == "/app/salon-ochish", "nomsiz ariza qabul qilinmaydi")
ok(post(ap, "/app/salon-ochish", name="Nargiza Beauty", district="Denov", address="Markaz 5") == "/salon", "ariza yuborildi")
s3 = get(m.Salon)
ok(s3.status == "pending" and "Nargiza Beauty" not in cl.get("/app/salonlar").text, "tasdiqlanmaguncha mijozga ko'rinmaydi")
ok("Nargiza Beauty" in admin.get("/admin/salonlar?tab=pending").text, "admin arizani ko'radi")
ok(post(seller, "/app/salon-ochish", name="A", district="Denov", address="B") == "/app/salon-ochish", "do'kon egasi salon ocholmaydi")
post(ap, "/salon/xizmatlar", name="Manikyur", category="Manikyur", price="60000", duration="60")
x3 = get(m.Service)
ok(x3.salon_id == s3.id and post(cl, f"/app/yozilish/{x3.id}", d=day, t="11:00") == "/app/salonlar", "tasdiqlanmagan salonga yozilib bo'lmaydi")
n = get(m.Promotion)
post(ap, "/salon/aksiya", tur="holiday", title="Reklama", pct="20")
post(ap, "/salon/mijozlar/sogindik", pct="20")
ok(get(m.Promotion) == n, "tasdiqlanmagan salon hammaga xabar yubora olmaydi")
post(admin, f"/admin/salonlar/{s3.id}/rad", note="Manzil noaniq")
ok("Qayta yuborish" in ap.get("/salon").text and post(ap, "/salon/qayta") and get(m.Salon).status == "pending", "rad etilgach qayta yuboriladi")
post(admin, f"/admin/salonlar/{s3.id}/tasdiq")
ok(get(m.Salon).status == "active" and "Nargiza Beauty" in cl.get("/app/salonlar").text, "tasdiqlangach ko'rinadi")

print("7. Salon paneli")
wd = date.today() + timedelta(days=1)
while wd.weekday() > 4:
    wd += timedelta(days=1)
wd = wd.isoformat()
post(ap, "/salon/jadval/dam", d=wd)
ok("Kunni ochish" in ap.get(f"/salon/jadval?d={wd}").text and "/tasdiq/" not in post(cl, f"/app/yozilish/{x3.id}", d=wd, t="11:00"), "yopilgan kunga yozilib bo'lmaydi")
post(ap, "/salon/jadval/dam", d=wd)
ok("/tasdiq/" in post(cl, f"/app/yozilish/{x3.id}", d=wd, t="11:00"), "kun qayta ochildi, mijoz yozildi")
b = get(m.Booking)
ok(b.status == "pending" and post(ap, f"/salon/yozilish/{b.id}/qabul") and get(m.Booking).status == "confirmed", "salon qabul qildi")
post(ap, "/salon/profil", name="Nargiza Beauty", open_weekday="25:00-99:00")
ok(get(m.Salon).open_weekday == "09:00-20:00", "xato ish vaqti saqlanmaydi")
post(ap, "/salon/profil", name="", open_weekday="10:00-19:00", member_discount="abc", cancel_hours="-5")
s3 = get(m.Salon)
ok(s3.name == "Nargiza Beauty" and s3.open_weekday == "10:00-19:00" and s3.cancel_hours == 1, "profil: bo'sh nom va xato son 500 bermaydi")
for u, d in (("/salon/jadval/qolda", dict(name="A", service_id=x3.id, d="xato", t="10:00")),
             ("/salon/jadval/qolda", dict(name="A", service_id=x3.id, d=wd, t="xato")), ("/salon/jadval/dam", dict(d="xato")),
             ("/salon/aksiya", dict(tur="free_slot", d="xato", start="10:00", end="12:00")), ("/salon/aksiya", dict(tur="holiday", d="xato"))):
    ok(ap.post(u, data=d, follow_redirects=False).status_code == 303, f"{u}: xato ma'lumot 500 bermaydi")
k = get(m.Promotion).id
for _ in range(4):
    post(ap, "/salon/aksiya", tur="holiday", title="A", pct="20")
ok(get(m.Promotion).id == 3 and k == 1, "kuniga 3 tadan ko'p aksiya ketmaydi")
for u in ("/salon", "/salon/aksiya", "/salon/profil", "/salon/mijozlar"):
    ok(ap.get(u).status_code == 200, u)
with SessionLocal() as s:
    s.get(m.Salon, s3.id).status = "unpaid"
    s.commit()
    sv.ensure_free_salons(s)
ok(get(m.Salon).status == "active", "eski to'lov kutayotgan salon ochiladi")

print("8. Kalitlar yo'q bo'lsa")
settings.CLICK_SECRET_KEY = settings.PAYME_KEY = ""
ok(pay.card_methods() == [], "karta usullari ko'rinmaydi")
ok(cl.get("/app/obuna").status_code == 200 and post(cl, "/app/obuna", method="click") == "/app/obuna", "obuna tekin ochilmaydi")
ok(click(1, "1", 0)["error"] == -8 and "error" in payme("CheckTransaction", key="", id="tx1"), "sozlanmagan callback yopiq")
with SessionLocal() as s:
    ok(s.scalar(select(func.count(m.User.id)).where(m.User.username.in_(["mijoz", "salonchi", "dokonchi"]))) == 0, "demo hisoblar ochilmaydi")

print("9. Demo ma'lumot")
import os.path  # noqa: E402
from app import demo  # noqa: E402
with SessionLocal() as s:
    count = lambda: [s.scalar(select(func.count(x.id))) for x in (m.User, m.Salon, m.Service, m.Shop, m.Product, m.Booking, m.Order)]
    old, res = count(), demo.add(s)
    new = count()
    ok(res["salon"] == 6 and res["dokon"] == 3 and [a - b for a, b in zip(new, old)] == [9, 6, 24, 3, 15, 0, 0], "6 salon, 3 do'kon qo'shildi")
    demo.add(s)
    ok(count() == new, "qayta ishga tushsa takrorlanmaydi")
    pics = [x.cover for x in s.scalars(select(m.Salon)) if "demo" in x.cover] + [x.photo for x in s.scalars(select(m.Service)) if "demo" in x.photo] \
        + [x.image for x in s.scalars(select(m.Product)) if "demo" in x.image] + [x.path for x in s.scalars(select(m.SalonPhoto)) if "demo" in x.path]
    ok(len(pics) == 63 and all(os.path.exists("app" + x) for x in pics), "hamma rasm bor")
    ok(all(x.category in sv.CATEGORIES for x in s.scalars(select(m.Service))), "xizmat turlari to'g'ri")
    ok("Gulshan SPA" in cl.get("/app/salonlar").text and "Iforlar uyi" in cl.get("/app/dokon").text, "mijozga ko'rinadi")
    demo.hide(s)
    ok("Gulshan SPA" not in cl.get("/app/salonlar").text and "Coco Noir" not in cl.get("/app/dokon").text, "yashirsa ko'rinmaydi")
    demo.add(s)
    ok("Gulshan SPA" in cl.get("/app/salonlar").text and count() == new, "qayta ochiladi")

print("10. Telegram orqali tasdiqlash, salon raqami Premium'da")
from app import tg  # noqa: E402
sal2 = get(m.Salon, m.Salon.name == "Gulshan SPA")
secret_no = sal2.phone.replace(" ", "")
page = lambda c: c.get(f"/app/salon/{sal2.id}").text.replace(" ", "")
with SessionLocal() as s:
    me = s.scalar(select(m.User).where(m.User.first_name == "Nargiza"))
    s.query(m.Subscription).filter_by(user_id=me.id).delete()
    s.commit()
    ok(secret_no not in page(ap) and "Premium'da" in ap.get(f"/app/salon/{sal2.id}").text, "obunasiz salon raqami ko'rinmaydi")
    sv.extend_subscription(s, me, "trial", 7)
    s.commit()
    ok(secret_no not in page(ap), "sinov davrida ham ko'rinmaydi")
    sv.extend_subscription(s, me, "premium", 30)
    s.commit()
    ok(secret_no in page(ap), "Premium olgach ko'rinadi")
settings.TELEGRAM_BOT_TOKEN, sent, upd = "1:sinov", [], iter(range(1, 999))
tg._outbox.queue.clear()


def bot(uid, **msg):
    TestClient(app).post("/tg/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": tg.webhook_secret()},
                         json={"update_id": next(upd), "message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, **msg}})
    out = list(tg._outbox.queue)
    tg._outbox.queue.clear()
    return next((x for x in out if x[0] == uid), (0, "", None))


T = "+998901115577"
R1 = dict(agree="1", region="Surxondaryo viloyati", district="Denov")
P2 = dict(password="parol123", password2="parol123")
known = lambda ph=T: get(m.User, m.User.phone == ph)  # noqa: E731
nt, code_ = TestClient(app), get(m.User, m.User.username == "madina").referral_code
inv = lambda: (get(m.User, m.User.username == "madina").bonus, SessionLocal().scalar(select(func.max(m.Subscription.expires_at)).where(m.Subscription.user_id == get(m.User, m.User.username == "madina").id)))  # noqa: E731
was = inv()
post(nt, "/royxat/1", first_name="Sabo", phone="+12345678901" + "2", **R1)
ok("Telefon raqamni" in nt.get("/royxat").text, "faqat +998 raqam")
post(nt, "/royxat/1", first_name="Sabo", phone=T, referral=code_, **R1)
ok("Hisob yaratish" in nt.get("/royxat?qadam=3").text and "Telegram orqali tasdiqlash" not in nt.get("/royxat?qadam=2").text, "ikki qadam, tasdiqlash yo'q")
post(nt, "/royxat/2", username="sabo", password="parol123", password2="boshqa12")
ok(not known(), "parol mos kelmasa ochilmaydi")
stale = dict(nt.cookies)
ok(post(nt, "/royxat/2", username="sabo", **P2) == "/royxat/tayyor" and known().username == "sabo" and not known().telegram_id, "login va paroldan keyin hisob Telegramsiz ochildi")
html = nt.get("/royxat/tayyor").text
ok("Telegramni ulash (ixtiyoriy)" in html and "Sabo" in nt.get("/app/profil").text and "Telegramni ulash" in nt.get("/app/profil").text, "Telegram ixtiyoriy taklif qilinadi")
again = TestClient(app, cookies=stale)
ok(post(again, "/royxat/2", username="sabo", **P2) == "/royxat/tayyor" and SessionLocal().scalar(select(func.count(m.User.id)).where(m.User.phone == T)) == 1, "tugma ikki marta bosilsa ham bitta hisob")
again = TestClient(app, cookies=stale)
ok(post(again, "/royxat/2", username="sabo", password="xato1234", password2="xato1234") == "/kirish", "begona parol bilan kirib bo'lmaydi")
other = TestClient(app)
post(other, "/royxat/1", first_name="Begona", phone=T, **R1)
ok("Bu raqamda hisob mavjud" in other.get("/royxat").text, "saytda: bu raqamda hisob mavjud")
ok(known().bonus == 0 and known().ref_due and inv() == was, "taklif bonusi Telegram ulanmaguncha berilmaydi")
kb = bot(501, text="/start")[2]["inline_keyboard"]
ok(kb[0][0]["web_app"]["url"] and kb[1][0]["url"].endswith("/ilova?tur=android"), "/start da ilovani yuklab olish tugmasi")
ok("shart emas" in bot(501, text="/start royxat_eski")[1] and "shart emas" in bot(501, contact={"phone_number": T, "user_id": 501})[1] and not known().telegram_id, "eski tasdiqlash havolasi tushuntiradi")
link = lambda h: re.search(r"\?start=(ula_[\w-]+)", h).group(1)  # noqa: E731
st = link(html)
ok(len(st) <= 64 and "eskirgan" in bot(501, text="/start " + st[:-1] + ("0" if st[-1] != "0" else "1"))[1] and not known().telegram_id, "buzilgan havola rad etiladi")
r = bot(501, text="/start " + st)
ok("ulandi" in r[1] and known().telegram_id == 501, "xohlasa Telegram ulanadi")
ok(known().bonus == 5000 and not known().ref_due and inv() == (was[0] + 5000, was[1] + timedelta(days=7)), "shunda taklif bonusi ikkalasiga tushadi")
ok("boshqa Telegram" in bot(502, text="/start " + st)[1] and "allaqachon" in bot(501, text="/start " + st)[1] and inv()[0] == was[0] + 5000, "havola boshqaga o'tmaydi, bonus takrorlanmaydi")
ok("Telegramni ulash" not in nt.get("/app/profil").text, "ulangach tugma yo'qoladi")
n2 = TestClient(app)
post(n2, "/royxat/1", first_name="Soxta", phone="+998901115588", referral=code_, **R1)
post(n2, "/royxat/2", username="soxta", **P2)
st2 = link(n2.get("/royxat/tayyor").text)
ok("boshqa hisobga" in bot(501, text="/start " + st2)[1], "bitta Telegram ikkinchi hisobga ulanmaydi")
with SessionLocal() as s:
    f_ = s.scalar(select(m.User).where(m.User.username == "soxta"))
    sv.link_telegram(s, f_, 501)
    s.commit()
    ok(f_.telegram_id == 501 and f_.ref_due and inv()[0] == was[0] + 5000, "ilova ichida ko'chirilsa ham bonus qayta berilmaydi")
    sv.link_telegram(s, s.scalar(select(m.User).where(m.User.phone == T)), 501)
    s.delete(s.scalar(select(m.Subscription).where(m.Subscription.user_id == f_.id)))
    s.query(m.Notification).filter_by(user_id=f_.id).delete()
    s.flush()
    s.delete(f_)
    s.commit()
with sv._fails_lock:
    sv._fails.pop(("signup", "testclient"), None)
got_ = [sv.signup_allowed("testclient") for _ in range(12)]
ok(got_ == [True] * 10 + [False] * 2 and sv.signup_allowed("1.1.1.1"), "bitta IP'dan 15 daqiqada 10 tagacha hisob")
with sv._fails_lock:
    sv._fails.clear()
ok(isinstance(tg._markup(("A", "https://a")), dict) and tg._markup({"remove_keyboard": True}) == {"remove_keyboard": True}, "bot tugmalari")
settings.TELEGRAM_BOT_TOKEN = ""

print("11. Premium slayderi, erta xabar, sovg'a o'yini")
# Nargiza (me): Premium, lekin salon egasi; Sabo: sinov davrida
html = nt.get("/app").text
ok(html.count('class="pr-slide"') == 5 and "80% gacha" in html and "Har oy sovg'a o'yini" in html.replace("&#39;", "'"), "sinovdagi mijozga 5 ta slayd")
with SessionLocal() as s:
    s.query(m.Subscription).filter(m.Subscription.user_id != me.id, m.Subscription.plan == "premium").delete()
    s.commit()
    ok(sv.premium_clients(s) == [], "salon egasi va sinovdagi mijoz o'yinga kirmaydi")
    s.add(m.User(phone="+998900000771", first_name="Lola", role="client", username="lolaprem", password_hash=sv.hash_password("parol123")))
    s.flush()
    vip = s.scalar(select(m.User).where(m.User.username == "lolaprem")).id
    sv.extend_subscription(s, s.get(m.User, vip), "premium", 30)
    s.commit()
sabo = get(m.User, m.User.phone == T).id
notes = lambda uid: get(m.Notification, m.Notification.user_id == uid)


def n_notes(uid):
    with SessionLocal() as s:
        return s.scalar(select(func.count(m.Notification.id)).where(m.Notification.user_id == uid))


with SessionLocal() as s:
    s.query(m.Promotion).delete()  # kunlik 3 ta aksiya chegarasi oldingi bo'limda to'lgan
    s.commit()
own = login("nargiza")
before = n_notes(sabo)
post(own, "/salon/aksiya", tur="holiday", title="", pct="95")
pr1 = get(m.Promotion)
ok(pr1.pct == 80 and pr1.sent_to == 1 and "−80%" in notes(vip).text and n_notes(sabo) == before, "aksiya xabari faqat Premium'ga, 80% gacha")
with SessionLocal() as s:
    x, d = s.get(m.Service, x3.id), date.today() + timedelta(days=1)
    s.add(m.Promotion(salon_id=x.salon_id, kind="free_slot", pct=80, day=d, start=sv.parse_hm("00:00"), end=sv.parse_hm("23:59"), title="t"))
    s.commit()
    q = lambda uid: sv.price_quote(s, s.get(m.User, uid), x, 0, d, sv.parse_hm("12:00"), False)
    ok(q(vip)["pct"] == 80 and q(sabo)["promo"] is None and q(sabo)["pct"] < 80, "aksiya narxi ham faqat Premium'ga")
lp = login("lolaprem")
ok('class="pr-slide"' not in lp.get("/app").text, "Premium a'zoga reklama chiqmaydi")
SV = dict(message="Yangi yil sovg'asi!", places="2", draw_time="18:00", draw_on=(date.today() + timedelta(days=5)).isoformat())
for bad in (dict(prize=""), dict(message=" "), dict(places="0"), dict(places="abc"), dict(draw_on="2020-01-01"), dict(draw_on="")):
    post(admin, "/admin/sovga", **{"prize": "Planshet", **SV, **bad})
ok(get(m.Giveaway) is None, "xato o'yin saqlanmaydi")
ok("Yangi yil" in admin.get("/admin/sovga").text, "xatoda yozilganlar yo'qolmaydi")
with SessionLocal() as s:
    for i in (1, 2):  # yana ikkita Premium a'zo
        s.add(m.User(phone=f"+99890000078{i}", first_name=f"Vip{i}", role="client"))
        s.flush()
        sv.extend_subscription(s, s.scalar(select(m.User).where(m.User.phone == f"+99890000078{i}")), "premium", 30)
    s.commit()
before = n_notes(sabo)
post(admin, "/admin/sovga", prize="Samsung planshet", **SV)
post(admin, "/admin/sovga", prize="Samsung planshet", **SV)
g = get(m.Giveaway)
t = notes(sabo).text
ok(n_notes(sabo) == before + 1 and "Samsung planshet" in t and "Yangi yil" in t and "2 kishi" in t, "e'lon hammaga bir marta boradi")
ok(notes(sabo).image == sv.GIFT_IMG and sv.GIFT_IMG in nt.get("/xabarlar").text, "rasmsiz o'yin xabarida sovg'a rasmi chiqadi")
up = lambda name: admin.post("/admin/sovga", data={**SV, "prize": "AirPods", "places": "50"}, files={"photo": (name, base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="), "image/png")}, follow_redirects=False)
for bad in ("a.heic", "a.pdf"):
    up(bad)
ok(get(m.Giveaway).id == g.id and "Rasm saqlanmadi" in admin.get("/admin/sovga").text, "yaroqsiz rasm jimgina tashlab yuborilmaydi")
up("a.png")
ph = get(m.Giveaway).photo
ok(ph.endswith(".png") and notes(sabo).image == ph and ph in nt.get("/xabarlar").text and ph in nt.get("/app").text, "o'yin rasmi xabarda va slayderda")


class FakeTg:
    """Telegram o'rnida: rasm bir marta yuklanadi, keyin file_id bilan ketadi."""
    def __init__(self, code=200): self.calls, self.code = [], code

    def post(self, url, **kw):
        kind = url.rsplit("/", 1)[1]
        self.calls.append((kind, "files" in kw))
        import httpx
        return httpx.Response(self.code if kind == "sendPhoto" else 200, json={"result": {"photo": [{"file_id": "F1"}]}})


f1, f2 = FakeTg(), FakeTg(400)
ok(tg._send(f1, 1, "x", None, ph) and tg._send(f1, 2, "x", None, ph) and f1.calls == [("sendPhoto", True), ("sendPhoto", False)], "Telegramga rasm bilan ketadi")
ok(tg._send(f2, 1, "x", None, ph) and f2.calls[-1][0] == "sendMessage" and tg._send(FakeTg(), 1, "x", None, "/static/yoq.png"), "rasm o'tmasa matn yetib boradi")
os.remove("app" + ph)
g2 = get(m.Giveaway)
h1, h2 = nt.get("/app").text, lp.get("/app").text
ok(all(p in h for p in ("Samsung planshet", "AirPods") for h in (h1, h2)) and h2.count('class="pr-slide"') == 2 and h1.count('class="pr-slide"') == 6
   and "Siz qatnashyapsiz" in h2, "ikkala o'yin slayderda")
post(admin, f"/admin/sovga/{g.id}/golib")
G1 = lambda: get(m.Giveaway, m.Giveaway.id == g.id)
deputy = me.id  # huquq berilgan admin
with SessionLocal() as s:
    s.get(m.User, deputy).is_admin = True
    s.commit()
with SessionLocal() as s:
    ok(sv.run_giveaways(s) == 0 and G1().status == "open", "vaqtidan oldin g'olib aniqlanmaydi")
    s.get(m.Giveaway, g.id).draw_on = date.today() - timedelta(days=1)
    s.commit()
post(nt, f"/admin/sovga/{g.id}/golib")
ok(G1().status == "open", "mijoz g'olibni aniqlay olmaydi")
with SessionLocal() as s:
    ok(sv.run_giveaways(s) == 1 and sv.run_giveaways(s) == 0, "vaqti kelganda o'zi, bir marta o'ynaladi")
    x, ppl = s.get(m.Giveaway, g.id), [u.id for u in sv.premium_clients(s)]
    won = [u.id for u in x.winners]
    ok(len(won) == 2 and len(ppl) == 3 and set(won) <= set(ppl) and x.entrants == 3, "aytilgancha odam yutdi")
    ok(all(("Tabriklaymiz" in notes(i).text) == (i in won) for i in ppl) and "Yutganlar" in notes(get(m.User, m.User.role == "admin").id).text,
       "yutganlarga, qolganlarga va adminga xabar bordi")
    full = [sv.pretty_phone(s.get(m.User, i).phone) for i in won]
    lose = notes(next(i for i in ppl if i not in won)).text
    boss, dep = notes(get(m.User, m.User.role == "admin").id).text, notes(deputy).text
    ok(all(p in boss and p not in lose and p not in dep and sv.masked_phone(p.replace(" ", "")) in lose for p in full) and "Yutganlar" in dep,
       "yutganlar raqami to'liq faqat asosiy adminga, boshqalarga yarim yashirin")
    ok(s.get(m.Giveaway, g2.id).status == "open", "ikkinchi o'yin davom etadi")
    s.get(m.Giveaway, g2.id).draw_on = date.today() - timedelta(days=1)
    s.commit()
post(admin, f"/admin/sovga/{g2.id}/golib")
with SessionLocal() as s:
    ok(len(s.get(m.Giveaway, g2.id).winners) == 3, "a'zo joydan kam bo'lsa hammasi yutadi")
    s.query(m.Subscription).filter(m.Subscription.user_id.in_([i for i in ppl if i != vip])).delete()
    sub = s.scalar(select(m.Subscription).where(m.Subscription.user_id == vip))
    till, sub.expires_at = sub.expires_at, datetime(2020, 1, 1)
    s.add(m.Giveaway(prize="Bo'sh", draw_on=date.today() - timedelta(days=1)))
    s.commit()
    a_id = get(m.User, m.User.role == "admin").id
    b4 = n_notes(a_id)
    ok(sv.run_giveaways(s) == 0 and sv.run_giveaways(s) == 0 and n_notes(a_id) == b4 + 1 and get(m.Giveaway).status == "open",
       "a'zo yo'q bo'lsa adminga bir marta aytiladi")
    s.get(m.Subscription, sub.id).expires_at = till
    s.commit()
ok("O'ynatish" in admin.get("/admin/sovga").text.replace("&#39;", "'") and post(admin, f"/admin/sovga/{get(m.Giveaway).id}/bekor"), "admin o'zi o'ynatadi yoki bekor qiladi")
pg = login("nargiza").get("/admin/sovga").text
ok("*** **" in pg and full[0] not in pg and full[0] in admin.get("/admin/sovga").text, "admin sahifasida ham")
with SessionLocal() as s:
    s.get(m.User, deputy).is_admin = False
    s.commit()
ok("Oxirgi yut" in nt.get("/app").text and admin.get("/admin/sovga").status_code == 200, "g'olib slayderda")
adm = lambda: len([1 for x in admin_notes() if "Premium so'rayapti" in x])


def admin_notes():
    with SessionLocal() as s:
        return s.scalars(select(m.Notification.text)).all()


post(nt, "/app/obuna/sorov")
post(nt, "/app/obuna/sorov")
ok(adm() == 1 and "Premium olishni so" in nt.get("/app/obuna").text, "Premium so'rovi adminga kuniga bir marta")

print("12. Admin foydalanuvchini tahrirlaydi")
E = f"/admin/foydalanuvchilar/{sabo}"
F = dict(first_name="Sabohat", last_name="Olimova", phone="+998 90 111 55 78", district="Denov", address="Markaz 1", username="sabohat")
who = lambda: get(m.User, m.User.id == sabo)
ok(admin.get(E).status_code == 200 and E in admin.get("/admin/foydalanuvchilar").text, "tahrirlash sahifasi")
ok(nt.get(E, follow_redirects=False).status_code == 303 and post(nt, E + "/tahrir", **F) and who().first_name == "Sabo", "mijoz o'zgartira olmaydi")
post(admin, E + "/tahrir", **F)
u = who()
ok((u.first_name, u.last_name, u.phone, u.username, u.address) == ("Sabohat", "Olimova", "+998901115578", "sabohat", "Markaz 1"), "ma'lumotlar saqlandi")
ok(nt.get("/app", follow_redirects=False).status_code == 200 and login("sabohat").get("/app", follow_redirects=False).status_code == 200,
   "parolsiz saqlansa parol va kirish joyida qoladi")
for bad in (dict(phone="123"), dict(phone="+998901112233"), dict(username="nargiza"), dict(username="A B"), dict(username=""), dict(first_name=" "), dict(password="123")):
    post(admin, E + "/tahrir", **{**F, "last_name": "Xato", **bad})
ok(who().last_name == "Olimova", "band raqam, band login va qisqa parol qabul qilinmaydi")
ok("Xato" in admin.get(E).text and "Xato" not in admin.get(E).text, "xatoda yozilganlar yo'qolmaydi")
post(admin, E + "/tahrir", **F, password="yangi777")
ok(nt.get("/app", follow_redirects=False).status_code == 303, "parol o'zgarsa eski kirish yopiladi")
ok(login("sabohat").get("/app", follow_redirects=False).status_code == 303 and login("sabohat", "yangi777").get("/app", follow_redirects=False).status_code == 200,
   "faqat yangi parol ishlaydi")
ok("yangi777" not in notes(sabo).text and "Parolingiz" in notes(sabo).text, "xabar bordi, parol matnda yo'q")
aid = get(m.User, m.User.role == "admin").id
post(admin, f"/admin/foydalanuvchilar/{aid}/tahrir", **{**F, "phone": "+998901110000", "username": "boshqa"}, password="buzildi1")
ok(get(m.User, m.User.id == aid).username == "admin", "admin hisobi bu yerdan o'zgarmaydi")
ok(post(admin, E + "/premium", days="30", back="1") == E and sv.has_premium(sv.user_plan(SessionLocal(), who())), "Premium shu sahifadan qo'shiladi")
R = E + "/premium-olish"
plan = lambda: sv.user_plan(SessionLocal(), who())
post(nt, R, reason="o'zim")
post(admin, R, reason="  ")
ok(plan() == "premium", "sababsiz yoki mijoz tomonidan qaytarib olinmaydi")
ok("qaytarib olish" in admin.get(E).text and "qaytarib olish" in admin.get("/admin/foydalanuvchilar").text, "qaytarib olish tugmasi")
nt = login("sabohat", "yangi777")
post(admin, R, reason="To'lov <b>kelmadi</b>")
ok(plan() == "" and sabo not in [x.id for x in sv.premium_clients(SessionLocal())], "Premium shu zahoti to'xtadi")
ok(all("To&#39;lov &lt;b&gt;kelmadi" in x for x in (nt.get("/app/obuna").text, admin.get(E).text)) and "Sababi: To" in notes(sabo).text,
   "sababi mijozga va adminga ko'rinadi")
cnt = len(notes(sabo).text)
post(admin, R, reason="Ikkinchi marta")
ok(len(notes(sabo).text) == cnt and "Ikkinchi marta" not in admin.get(E).text, "obunasi yo'q odamdan olinmaydi")
post(admin, E + "/premium", days="10", back="1")
ok(plan() == "premium" and "kelmadi" not in nt.get("/app/obuna").text and "kelmadi" in admin.get(E).text, "qayta berilsa ishlaydi, tarix qoladi")
for x in (vip, me.id):
    ok(admin.get(f"/admin/foydalanuvchilar/{x}").status_code == 200, "boshqa rollar sahifasi")

print("13. Adminlik huquqi")
AD = E + "/admin"
nt = login("sabohat", "yangi777")
post(nt, AD, berish="1")
ok(not who().is_admin and nt.get("/admin/foydalanuvchilar", follow_redirects=False).status_code == 303 and "Admin panel" not in nt.get("/app").text,
   "oddiy foydalanuvchi o'ziga huquq ololmaydi")
ok("Admin qilish" in admin.get(E).text, "huquq berish tugmasi")
post(admin, AD, berish="1")
ok(who().is_admin and who().role == "client" and "adminlik huquqi berildi" in notes(sabo).text, "huquq berildi, roli o'zgarmadi, xabar bordi")
ok("Admin panel" in nt.get("/app").text and all(nt.get(x, follow_redirects=False).status_code == 200 for x in
   ("/admin", "/admin/salonlar", "/admin/dokonlar", "/admin/foydalanuvchilar", "/admin/tolovlar", "/admin/sovga", "/admin/yozishmalar", "/app/profil")), "panel ham, mijoz bo'limi ham ochiladi")
ok("Mijoz bo" in nt.get("/admin").text and "Sabohat" in admin.get("/admin/foydalanuvchilar?rol=admin").text, "adminlar ro'yxatida")
c2 = TestClient(app)
post(c2, "/admin/kirish", username="sabohat", password="yangi777")
ok("Admin kirishi" not in c2.get("/admin").text, "admin kirish sahifasidan ham kiradi")
V = f"/admin/foydalanuvchilar/{vip}"
post(nt, V + "/admin", berish="1")
ok(not get(m.User, m.User.id == vip).is_admin and "Admin qilish" not in nt.get(V).text, "u boshqaga huquq bera olmaydi")
post(admin, V + "/admin", berish="1")
post(nt, V + "/tahrir", first_name="Buzildi", phone="+998900000771", username="lolaprem", password="buzildi1")
post(nt, V + "/blok")
post(nt, V + "/admin", berish="0")
v = get(m.User, m.User.id == vip)
ok(v.is_admin and not v.is_blocked and v.first_name == "Lola" and nt.get(V, follow_redirects=False).status_code == 303
   and f'{V}/blok"' not in nt.get("/admin/foydalanuvchilar").text, "boshqa adminga tegolmaydi")
post(admin, f"/admin/foydalanuvchilar/{aid}/admin", berish="1")
ok(not get(m.User, m.User.id == aid).is_admin, "asosiy admin o'zgarmaydi")
own = login("nargiza")
post(admin, f"/admin/foydalanuvchilar/{me.id}/admin", berish="1")
ok(all(own.get(x, follow_redirects=False).status_code == 200 for x in ("/salon", "/app", "/admin")) and "Salon paneli" in own.get("/admin").text, "salon egasi ham admin bo'la oladi")
post(admin, AD, berish="0")
ok(not who().is_admin and nt.get("/admin/tolovlar", follow_redirects=False).status_code == 303 and "Admin kirishi" in nt.get("/admin").text
   and nt.get("/app", follow_redirects=False).status_code == 200, "huquq olinsa shu zahoti yopiladi")

print("14. Ilovalar")
UA = dict(android="Mozilla/5.0 (Linux; Android 14; SM-A515F) Chrome/120 Mobile", windows="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
          iphone="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)", linux="Mozilla/5.0 (X11; Linux x86_64) Chrome/120")
offer = lambda ua, path="/": [t for t in ("android", "windows") if f'href="/ilova?tur={t}">Yuklab olish' in nt.get(path, headers={"user-agent": ua}).text]
ok(all(offer(UA["android"], p) == ["android"] and offer(UA["windows"], p) == ["windows"] for p in ("/royxat", "/app", "/app/profil")), "Android'ga APK, Windows'ga dastur taklif qilinadi")
ok(not any(offer(u) for u in (UA["iphone"], UA["linux"], UA["android"] + " AzimaApp/1.0", UA["windows"] + " AzimaApp/1.0", UA["android"] + " Telegram-Android/11")), "boshqalarga va ilovaning o'ziga chiqmaydi")
for t, name, head in (("android", "azima.apk", b"PK"), ("windows", "Azima.exe", b"MZ")):
    x = nt.get("/ilova/" + t)
    ok(x.status_code == 200 and x.content[:2] == head and name in x.headers["content-disposition"] and f'href="/ilova/{t}"' in nt.get("/ilova?tur=" + t).text, name + " yuklanadi")
ok(nt.get("/ilova/../../config.py", follow_redirects=False).status_code != 200 and nt.get("/ilova/boshqa", follow_redirects=False).status_code == 303
   and nt.get("/ilova?tur=<x>").status_code == 200, "boshqa fayl berilmaydi")

print("Kosmetolog chati: admin, ulash, kunlik 5 ta, jonli yangilanish")
import asyncio  # noqa: E402
from app import live  # noqa: E402
settings.TELEGRAM_BOT_TOKEN = ""
with SessionLocal() as s:
    for name, ph in (("mijozk", "+998935550781"), ("kosma", "+998935550782"), ("kosmb", "+998935550783")):
        s.add(m.User(phone=ph, first_name=name.title(), role="client", username=name, password_hash=sv.hash_password("parol123")))
    s.commit()
uid = lambda n: get(m.User, m.User.username == n).id  # noqa: E731
kid, k1, k2 = uid("mijozk"), uid("kosma"), uid("kosmb")
mj, ka, kb_ = login("mijozk"), login("kosma"), login("kosmb")
mine = lambda: get(m.ChatMessage, m.ChatMessage.client_id == kid)  # noqa: E731
last_note = lambda who: (get(m.Notification, m.Notification.user_id == who) or m.Notification(text="")).text  # noqa: E731
adm = get(m.User, m.User.role == "admin").id
ok(post(mj, "/app/kosmetolog", text="Salom") == "/app/obuna" and not mine(), "Premiumsiz yozib bo'lmaydi")
with SessionLocal() as s:
    sv.extend_subscription(s, s.get(m.User, kid), "premium", 30)
    s.commit()
post(mj, "/app/kosmetolog", text="Yuzim quruq")
ok("Yuzim quruq" in last_note(adm) and "Yuzim quruq" not in last_note(k1), "savol avval adminga keladi")
ok(post(ka, f"/admin/kosmetolog/{kid}/ulash", cosmet_id=k1) != f"/admin/kosmetolog?c={kid}" and not get(m.User, m.User.id == kid).cosmet_id, "ulashni faqat admin qiladi")
ok(ka.get("/kosmetolog", follow_redirects=False).status_code == 303, "oddiy mijozga kosmetolog bo'limi yopiq")
post(admin, f"/admin/kosmetolog/{kid}/ulash", cosmet_id=k1)
ok(not get(m.User, m.User.id == kid).cosmet_id, "kosmetolog bo'lmagan odamga ulab bo'lmaydi")
for k in (k1, k2):
    post(admin, f"/admin/foydalanuvchilar/{k}/kosmetolog", berish=1)
ok("Mijoz savollari" in ka.get("/app").text and "Kosmetologlikdan olish" in admin.get(f"/admin/foydalanuvchilar/{k1}").text, "admin kosmetolog tayinlaydi")
ok("Yuzim quruq" not in ka.get(f"/kosmetolog?c={kid}").text, "ulanmaguncha kosmetolog ko'rmaydi")
post(admin, f"/admin/kosmetolog/{kid}/ulash", cosmet_id=k1)
ok("Yuzim quruq" in last_note(k1) and "Yuzim quruq" in ka.get(f"/kosmetolog?c={kid}").text, "ulangach kosmetologga keladi")
html = ka.get("/app").text
ok(html.count('href="/kosmetolog"') == 2 and 'class="tab-n">1<' in html and 'href="/app/kosmetolog" class' not in html, "kosmetolog menyusida «Mijoz savollari» va kutayotganlar soni")
ok(ka.get("/app/kosmetolog", follow_redirects=False).headers["location"] == "/kosmetolog", "kosmetolog o'z ish bo'limiga o'tadi")
bt = TestClient(app)
bt.get(f"/kosmetolog?c={kid}")
ok(post(bt, "/kirish", login="kosma", password="parol123") == f"/kosmetolog?c={kid}", "bot tugmasi kirgandan keyin o'sha suhbatni ochadi")
post(ka, f"/kosmetolog/{kid}", text="Namlantiruvchi krem oling")
ok('class="tab-n"' not in ka.get("/app").text, "javobdan keyin son yo'qoladi")
post(admin, f"/admin/kosmetolog/{kid}", text="Admin ham shu yerda")
html = mj.get("/app/kosmetolog").text
ok("Namlantiruvchi krem oling" in html and "Kosma" in html and "Admin ham shu yerda" in html and "Azima admini" in html, "bir suhbatga admin ham, kosmetolog ham yozadi")
was = mine().id
post(kb_, f"/kosmetolog/{kid}", text="begona")
ok(mine().id == was and "Yuzim quruq" not in kb_.get(f"/kosmetolog?c={kid}").text, "boshqa kosmetolog ko'rmaydi va yozolmaydi")
for i in range(2, 7):
    r = mj.post("/app/kosmetolog", data={"text": f"savol {i}"}, headers={"X-Live": "/app/kosmetolog"}).json()
ok(r["same"] and "tugadi" in r["flash"][0][1] and mine().text == "savol 5", "kuniga 5 ta xabar, oltinchisi o'tmaydi")
ok("savol 5" in last_note(k1) and "savol 5" not in last_note(adm), "ulangandan keyin xabar kosmetologga boradi")
with SessionLocal() as s:
    s.query(m.ChatMessage).filter(m.ChatMessage.client_id == kid).update({"created_at": datetime.now() - timedelta(days=1)})
    s.commit()
ok("Bugun <b>5 ta</b>" in mj.get("/app/kosmetolog").text, "ertasi kuni yana 5 ta")
post(admin, f"/admin/foydalanuvchilar/{k1}/kosmetolog", berish=0)
post(mj, "/app/kosmetolog", text="yangi kun")
ok("yangi kun" in last_note(adm) and not get(m.User, m.User.id == kid).cosmet_id, "kosmetologlikdan olinsa suhbat adminga qaytadi")
ok(TestClient(app).get("/jonli").status_code == 204 and mj.get("/jonli/soni").json()["n"] > 0, "jonli ulanish faqat kirganlarga")


async def feel():
    live._loop, live._stop = asyncio.get_running_loop(), False
    g = live.stream(kid)
    await anext(g)
    nxt = asyncio.ensure_future(anext(g))
    await asyncio.sleep(0.05)
    quiet = not nxt.done()
    await asyncio.to_thread(post, admin, f"/admin/kosmetolog/{kid}", text="jonli")
    got = await asyncio.wait_for(nxt, 3)
    await g.aclose()
    return quiet and got.startswith("data") and kid not in live._subs
ok(asyncio.run(feel()), "javob yozilishi bilan mijoz sahifasiga turtki boradi")
live._loop = None

print("Ilovalar: versiya, imzo, joylash")
from app import releases as rel  # noqa: E402
for kind in rel.KINDS:
    v = cl.get(f"/ilova/{kind}/versiya").json()
    body = cl.get(f"/ilova/{kind}").content
    ok(v["code"] > 1 and v["sha256"] == hashlib.sha256(body).hexdigest() and v["size"] == len(body), f"{kind}: {v['version']} versiyasi va xeshi faylga mos")
apk, exe = (open(rel.bundled(k), "rb").read() for k in ("android", "windows"))
ok((cl.get("/ilova/windows/versiya").json()["version"] + ".0").encode("utf-16-le") in exe, "exe versiyasi ichidagi kutubxonaniki emas, o'ziniki")
bad_exe = exe[:5000] + bytes([exe[5000] ^ 1]) + exe[5001:]
ok(rel.signed_by_us(exe) and not rel.signed_by_us(bad_exe) and not rel.signed_by_us(exe[:-392]), "o'zgartirilgan yoki imzosiz exe o'tmaydi")
ok(len(rel._apk_cert(apk)) > 300, "APK sertifikati o'qiladi")
put = lambda c, kind, b, name="f.bin": (c.post(f"/admin/ilovalar/{kind}", files={"file": (name, b)}, data={"notes": "Sinov"}), get(m.AppRelease))[1]  # noqa: E731
ok(not put(admin, "windows", exe) and not put(admin, "android", b"salom"), "eski versiya va begona fayl qabul qilinmaydi")
real = rel.current
rel.current = lambda db, kind: {**real(db, kind), "code": 0}
ok(not put(admin, "windows", bad_exe) and not put(admin, "android", exe), "buzilgan fayl qabul qilinmaydi")
with SessionLocal() as s:
    s.get(m.User, k1).is_admin = True
    s.commit()
ok(not put(ka, "windows", exe) and ka.get("/admin/ilovalar", follow_redirects=False).status_code == 303 and "/admin/ilovalar" not in ka.get("/admin").text, "faqat asosiy admin joylaydi")
row = put(admin, "android", apk)
page_ = admin.get("/admin/ilovalar").text
ok(row and row.version in page_ and "Sinov" in page_ and "yig.sh" in page_, "asosiy admin joylaydi, qo'llanma bor")
rel.current = real
post(admin, f"/admin/ilovalar/{row.id}/olish")
ok(not get(m.AppRelease) and not os.path.exists(os.path.join(rel.STORE, row.file)), "qaytarib olinadi")
old = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AzimaApp/1.0"}
ok("intent://" in cl.get("/ilova", headers=old).text or "appold" in cl.get("/", headers=old).text, "1.0 ilovaga yangilash taklifi")
ok("appold" not in cl.get("/", headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) AzimaApp/1.1"}).text, "1.1 da taklif chiqmaydi")

win_old = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/120 AzimaApp/1.0"}
ok('href="/ilova/windows" download' in cl.get("/", headers=win_old).text and 'href="/ilova/windows" download' in cl.get("/ilova?tur=windows").text
   and 'href="/ilova/windows" download' in admin.get("/admin/ilovalar").text, "Windows fayli sahifa o'tishisiz yuklanadi (aks holda dastur «Internet yo'q» deydi)")

print("Sotuvchi buyurtmalari: bog'lanish, tasdiqlash, holatlar")
with SessionLocal() as s:
    ss_ = s.scalar(select(m.User).where(m.User.username == "aziz"))
    s.get(m.Shop, sh.id).status, s.get(m.Product, pr.id).status, s.get(m.Product, pr.id).stock = "active", "active", 50
    ss_.role, cid_ = "seller", s.scalar(select(m.Order.client_id).where(m.Order.id == o.id))
    AZ = ss_.id
    for i_ in range(2):
        z_ = m.Order(client_id=cid_, seller_id=AZ, method="naqd", subtotal=180000, total=180000, address="Bog' ko'cha 7", delivery="home")
        s.add(z_)
        s.flush()
        s.add(m.OrderItem(order_id=z_.id, product_id=pr.id, price=180000))
        s.flush()
        sv.notify_order(s, z_)
    s.commit()
    N1, N2 = z_.id - 1, z_.id
seller = login("aziz")
pg = lambda t_="": seller.get("/sotuvchi?tab=" + t_).text  # noqa: E731
st = lambda i_: get(m.Order, m.Order.id == i_).status  # noqa: E731
act = lambda i_, a_, **kw: post(seller, f"/sotuvchi/buyurtma/{i_}/{a_}", **kw)  # noqa: E731
cphone = get(m.User, m.User.id == cid_).phone
ok(f'href="tel:{cphone}"' in pg("yangi") and "Bog&#39; ko&#39;cha 7" in pg("yangi") and "Yangi buyurtma #" in notes(AZ).text and cphone not in notes(AZ).text, "mijoz raqami va manzili ko'rinadi, sotuvchiga xabar boradi")
act(N1, "qabul")
ok(st(N1) == "new" and "Avval mijoz bilan" in pg("yangi"), "bog'lanmasdan tasdiqlab bo'lmaydi")
act(N1, "yetkazildi")
ok(st(N1) == "new", "tasdiqlanmagan buyurtma yetkazilgan bo'lmaydi")
act(N1, "qabul", boglandi=1)
ok(st(N1) == "accepted" and "tasdiqlandi, tez orada yetib boradi" in notes(cid_).text and f'id="b{N1}"' in pg("tasdiq") and f'id="b{N1}"' not in pg("yangi"), "tasdiqlandi, mijozga xabar bordi")
act(N1, "yolga")
act(N1, "ortga")
ok(st(N1) == "accepted", "xato bosilsa orqaga qaytadi")
act(N1, "yolga")
act(N1, "yetkazildi")
act(N1, "ortga")
act(N1, "bekor", sabab="kech qoldi")
ok(st(N1) == "delivered" and f"#{N1}" in seller.get("/sotuvchi/hisob").text and f"#{N2}" not in seller.get("/sotuvchi/hisob").text, "yetkazilgani hisobga tushadi va o'zgarmaydi")
act(N2, "bekor", sabab=" ")
ok(st(N2) == "new", "sababsiz bekor bo'lmaydi")
act(N2, "bekor", sabab="Mijoz <voz> kechdi")
ok(st(N2) == "cancelled" and "&lt;voz&gt;" in pg("bekor") and "<voz>" in notes(cid_).text, "bekor sababi mijozga boradi")
ok(all(seller.get("/sotuvchi?tab=" + t_ + "&q=" + q_).status_code == 200 for t_ in ("yangi", "tasdiq", "yolda", "yetkazildi", "bekor", "xato") for q_ in ("", "atir")) and f'id="b{N1}"' in seller.get(f"/sotuvchi?tab=yetkazildi&q=%23{N1}").text, "bo'limlar va qidiruv")

print("Xarita: joy belgilash, faqat tizimdagi joylar")
with SessionLocal() as s:
    act = s.scalar(select(m.Salon).where(m.Salon.status == "active"))
    sid, sname, own = act.id, act.name, act.owner_id
    act.lat, act.lng = sv.NO_PLACE
    s.get(m.User, own).password_hash = sv.hash_password("parol123")
    oname, s_phone = s.get(m.User, own).username, act.phone
    s.commit()
pub = TestClient(app)
html = pub.get(f"/xarita?s={sid}").text
ok(f'data-place="salon-{sid}"' not in html and "belgilanmagan" in html, "belgilanmagan salon xaritada soxta joyda chiqmaydi")
ow = login(oname)
ok('name="lat"' in ow.get("/salon/profil").text and 'yandex.uz/maps' not in cl.get(f"/app/salon/{sid}").text, "salon profilida belgilash bor, tashqi havola yo'q")
post(ow, "/salon/profil", name=sname, lat="38.271", lng="67.901")
html = pub.get("/xarita").text
ok(f'data-place="salon-{sid}"' in html and "67.901" in html and s_phone not in html, "belgilangan salon ochiq xaritada, raqami ko'rinmaydi")
post(ow, "/salon/profil", name=sname)
ok(get(m.Salon, m.Salon.id == sid).lat == 38.271, "xaritasiz forma joyni o'chirmaydi")
post(ow, "/salon/profil", name=sname, lat="1000", lng="nan")
ok(not sv.place_of(get(m.Salon, m.Salon.id == sid)), "noto'g'ri joy saqlanmaydi")
shp = get(m.Shop, m.Shop.status == "active")
with SessionLocal() as s:
    sv.set_place(s.get(m.Shop, shp.id), {"lat": "38.26", "lng": "67.89"})
    s.commit()
ok(f'data-place="shop-{shp.id}"' in pub.get(f"/xarita?d={shp.id}").text, "do'kon ham xaritada")
for u_ in ("/admin/salonlar/yangi", "/admin/dokonlar/yangi", f"/admin/dokonlar/{shp.id}", f"/admin/salonlar/{sid}"):
    ok("data-pick" in admin.get(u_).text, u_ + " da joy belgilash")
key = "1a2b3c4d-1234-5678-90ab-1234567890ab"
post(ka, "/admin/ilovalar/xarita", key=key)
ok(key not in pub.get("/xarita").text, "kalitni faqat asosiy admin kiritadi")
post(admin, "/admin/ilovalar/xarita", key='"><script>')
with SessionLocal() as s:
    ok(not sv.get_setting(s, "yandex_map_key"), "yaroqsiz kalit saqlanmaydi")
post(admin, "/admin/ilovalar/xarita", key=key)
ok(f'data-key="{key}"' in pub.get("/xarita").text, "kalit xaritaga ulandi")

print("Foydalanuvchilar ro'yxati va butunlay o'chirish")
L = "/admin/foydalanuvchilar"
text_ = lambda u_: admin.get(u_).text  # noqa: E731
with SessionLocal() as s:
    s.add_all(m.User(phone=f"+99893000{i:04d}", first_name="Sahifa", last_name=f"N{i}", district="Denov") for i in range(30))
    x1, sl, bx = (m.User(phone=f"+99893777000{i}", first_name=n_, username=n_.lower(), password_hash=sv.hash_password("parol123"))
                  for i, n_ in enumerate(("Ochar", "Sotar", "Olar"), 1))
    for x_ in (x1, sl, bx):
        sv.create_client(s, x_)
    x1.referral_code, bx.referred_by_id, bx.cosmet_id = "OCH1", x1.id, x1.id
    x1.is_cosmet = True
    s.commit()
    sv.set_user_role(s, x1, "salon", "Ochar saloni")
    sv.set_user_role(s, sl, "seller", "Sotar do'koni")
    X, SL, BX = x1.id, sl.id, bx.id
    osal = sv.owner_salon(s, X)
    svc = m.Service(salon_id=osal.id, category="Soch", name="Kesish", price=50000)
    pr1, pr2 = (m.Product(seller_id=SL, name=n_, price=10000, member_price=9000, stock=5, status="active") for n_ in ("Krem", "Sovun"))
    s.add_all([svc, pr1, pr2])
    s.flush()
    mast = s.scalar(select(m.Master).where(m.Master.salon_id == osal.id))
    bk = lambda c, sal_, ma, se, day, st: m.Booking(client_id=c, salon_id=sal_, master_id=ma, service_id=se, day=day, start=datetime.now().time(),  # noqa: E731
                                                  end=datetime.now().time(), price=50000, final_price=50000, status=st, note="sirli izoh")
    b1 = bk(BX, osal.id, mast.id, svc.id, date.today() + timedelta(days=2), "confirmed")
    om, os_ = (s.scalar(select(t_).where(t_.salon_id == sid)) for t_ in (m.Master, m.Service))
    b2, b3 = bk(X, sid, om.id, os_.id, date.today() - timedelta(days=3), "done"), bk(X, sid, om.id, os_.id, date.today() + timedelta(days=3), "pending")
    s.add_all([b1, b2, b3])
    s.flush()
    od = lambda c, st, paid, **kw: m.Order(client_id=c, seller_id=SL, method="naqd", subtotal=9000, total=9000, status=st, paid=paid, address="Uyi 5", **kw)  # noqa: E731
    o1, o2 = od(X, "delivered", True, fee=0, done_at=datetime.now()), od(X, "new", False)
    s.add_all([o1, o2])
    s.flush()
    os.makedirs(sv.UPLOAD_DIR, exist_ok=True)
    pic = os.path.join(sv.UPLOAD_DIR, "sinov-ochirish.jpg")
    open(pic, "wb").write(b"x")
    s.add_all([m.OrderItem(order_id=o1.id, product_id=pr1.id, price=9000), m.OrderItem(order_id=o2.id, product_id=pr1.id, price=9000),
               m.Review(booking_id=b2.id, client_id=X, salon_id=sid, master_id=om.id, rating=5), m.Complaint(kind="other", author_id=X, text="a"),
               m.Payment(user_id=X, purpose="subscription", amount=45000, status="paid"), m.Payment(user_id=X, purpose="subscription", amount=45000),
               m.ChatMessage(client_id=X, text="savol", image="/static/uploads/sinov-ochirish.jpg"), m.ChatMessage(client_id=BX, from_client=False, author_id=X, text="javob"),
               m.AdminMessage(user_id=X, text="a"), m.SmsCode(phone=x1.phone, code="1"), m.Signup(token="och", phone=x1.phone, user_id=X)])
    s.commit()
    B1, B2, B3, O1, O2, P1, P2, OS = b1.id, b2.id, b3.id, o1.id, o2.id, pr1.id, pr2.id, osal.id
h1 = text_(L)
ok(h1.count('<article class="u-row') == 25 and "sahifa=2" in h1 and "Sahifa N" in text_(L + "?sahifa=2") and admin.get(L + "?sahifa=999").status_code == 200, "ro'yxat sahifalarga bo'linadi")
ok("Ochar saloni" in text_(L + "?rol=salon") and "Ochar" not in text_(L + "?rol=seller") and "Olar" in text_(L + "?q=937770003")
   and "Sahifa N7" in text_(L + "?q=sahifa+n7") and "topilmadi" in text_(L + "?q=yoqodam"), "rol, qidiruv, bo'sh natija")
ok(all(admin.get(L + "?f=" + k).status_code == 200 for k in ("premium", "sinov", "obunasiz", "yangi", "blok", "xato")) and "Olar" in text_(L + "?f=sinov")
   and "Olar" not in text_(L + "?f=obunasiz&q=olar").split("u-bar")[1].split("</form>")[1], "holat bo'yicha saralash")
OX = f"{L}/{X}/ochirish"
xc, exists = login("ochar"), lambda i: get(m.User, m.User.id == i)
with SessionLocal() as s:
    s.get(m.User, BX).is_admin = True
    s.commit()
bc = login("olar")
post(bc, OX, raqam="0001")
ok(exists(X) and "ochirish" not in bc.get(f"{L}/{X}").text, "huquq berilgan admin o'chira olmaydi")
post(admin, OX, raqam="9999")
post(admin, f"{L}/{aid}/ochirish", raqam=exists(aid).phone[-4:])
ok(exists(X) and exists(aid), "noto'g'ri raqam o'chirmaydi, asosiy admin o'chmaydi")
with SessionLocal() as s:
    s.get(m.Order, O2).paid = True
    s.commit()
post(admin, OX, raqam="0001")
ok(exists(X) and "Hozir o" in text_(f"{L}/{X}"), "to'langan ochiq buyurtma bo'lsa o'chmaydi")
with SessionLocal() as s:
    s.get(m.Order, O2).paid = False
    s.commit()
ok(post(admin, OX, raqam="0001") == L and not exists(X), "mijoz va salon egasi o'chirildi")
with SessionLocal() as s:
    left = [f"{t_.name}.{c_.name}" for t_ in m.Base.metadata.sorted_tables for c_ in t_.columns
            if (any(k_.column.table.name == "users" for k_ in c_.foreign_keys) or c_.name in ("cosmet_id", "author_id")) and s.scalar(select(func.count()).select_from(t_).where(c_ == X))]
    ok(not left, f"hech bir jadvalda izi qolmadi {left}")
    no = s.scalar(select(m.User).where(m.User.role == m.DELETED))
    b1, b2, b3, o1, o2 = s.get(m.Booking, B1), s.get(m.Booking, B2), s.get(m.Booking, B3), s.get(m.Order, O1), s.get(m.Order, O2)
    ok((b1.status, b3.status, b2.status) == ("cancelled", "cancelled", "done") and b2.client_id is None and not b2.note and b2.display_name == "O'chirilgan mijoz", "yozilishlar bekor, tarix nomsiz")
    ok(o2.status == "cancelled" and o1.client_id == no.id and not o1.address and s.get(m.Product, P1).stock == 6, "ochiq buyurtma bekor, tugagani nomsiz")
    ok(s.scalars(select(m.Payment.status).where(m.Payment.user_id == no.id)).all() == ["paid"], "faqat to'langan to'lov qoldi")
    ok(s.get(m.Salon, OS).status == "deleted" and s.get(m.Salon, OS).owner_id == no.id and not s.scalar(select(m.SmsCode).where(m.SmsCode.phone == "+998937770001")), "saloni yopildi")
ok(not os.path.exists(pic), "rasmi diskdan ham o'chdi")
ok(xc.get("/app", follow_redirects=False).status_code == 303, "eski kirishi yopildi")
with SessionLocal() as s:
    s.get(m.User, BX).is_admin = False
    od_ = s.get(m.Order, O1)
    od_.method, sh_ = "click", s.scalar(select(m.Shop).where(m.Shop.owner_id == SL))
    SH = sh_.id
    s.commit()
DS = f"{L}/{SL}/ochirish"
post(admin, DS, raqam="0002")
ok(exists(SL) and "hisob yopilmagan" in text_(f"{L}/{SL}"), "do'kon bilan hisob ochiq bo'lsa o'chmaydi")
with SessionLocal() as s:
    s.add(m.ShopEntry(shop_id=SH, kind="payout", amount=9000))
    s.commit()
post(admin, DS, raqam="0002")
with SessionLocal() as s:
    p1 = s.get(m.Product, P1)
    ok(not exists(SL) and not s.get(m.Shop, SH) and not s.get(m.Product, P2) and p1.status == "hidden" and p1.seller_id == no.id
       and not s.scalar(select(m.ShopEntry).where(m.ShopEntry.shop_id == SH)), "sotuvchi, do'koni va mahsuloti o'chdi")
with SessionLocal() as s:
    w = m.User(phone="+998937770005", first_name="Dokonchi", username="dokonchi", password_hash=sv.hash_password("parol123"))
    sv.create_client(s, w)
    s.commit()
    sv.set_user_role(s, w, "seller", "Yopiladigan")
    W = w.id
    g1, g2 = (m.Product(seller_id=W, name=n_, price=10000, member_price=9000, stock=5, status="active", image=f"/static/uploads/sinov-{n_}.jpg") for n_ in ("tov1", "tov2"))
    s.add_all([g1, g2])
    s.flush()
    ow_ = m.Order(client_id=BX, seller_id=W, method="naqd", subtotal=9000, total=9000, status="accepted", address="a")
    s.add(ow_)
    s.flush()
    s.add_all([m.OrderItem(order_id=ow_.id, product_id=g1.id, price=9000), m.ProductImage(product_id=g1.id, path="/static/uploads/sinov-tov3.jpg"),
               m.ChatMessage(client_id=BX, from_client=False, text="tavsiya", product_id=g2.id)])
    s.commit()
    WS, G1, G2, OW = w.shop.id, g1.id, g2.id, ow_.id
pics = [os.path.join(sv.UPLOAD_DIR, f"sinov-tov{i}.jpg") for i in (1, 2, 3)]
for p_ in pics:
    open(p_, "wb").write(b"x")
WD = f"/admin/dokonlar/{WS}/ochirish"
post(login("dokonchi"), WD)
post(admin, WD)
ok(get(m.Shop, m.Shop.id == WS) and "Hozir o" in text_(f"/admin/dokonlar/{WS}"), "ochiq buyurtmasi bor do'kon o'chmaydi, begona o'chira olmaydi")
with SessionLocal() as s:
    s.get(m.Order, OW).status = "delivered"
    s.get(m.Order, OW).fee = 0
    s.commit()
ok("Do'konni o'chirish</button>" in text_(f"/admin/dokonlar/{WS}") and post(admin, WD) == "/admin/dokonlar" and not get(m.Shop, m.Shop.id == WS), "do'kon o'chdi")
with SessionLocal() as s:
    g1 = s.get(m.Product, G1)
    ok(not s.get(m.Product, G2) and (g1.status, g1.image, g1.name) == ("hidden", "", "tov1") and not s.scalar(select(m.Product).where(m.Product.seller_id == W))
       and not any(os.path.exists(p_) for p_ in pics), "mahsulotlari va rasmlari ham o'chdi, sotilganining nomi qoldi")
    sv.ensure_shops(s)
    ok(s.get(m.User, W).role == "client" and not s.scalar(select(m.Shop).where(m.Shop.owner_id == W)), "egasi mijoz bo'lib qoldi, do'kon qayta paydo bo'lmaydi")
dk = login("dokonchi")
ok(dk.get("/app", follow_redirects=False).status_code == 200 and login("olar").get("/app/yozilishlarim").status_code == 200 and login("olar").get("/app/kosmetolog").status_code == 200, "egasi va xaridor sahifalari ishlaydi")

bad_ = [u_ for u_ in ("/admin", L, "/admin/salonlar", "/admin/dokonlar", "/admin/tolovlar", "/admin/shikoyatlar", "/admin/kosmetolog", "/admin/yozishmalar", "/admin/mahsulotlar",
                      "/admin/sovga", f"/admin/kosmetolog?c={BX}", f"/admin/yozishmalar?u={no.id}", f"{L}/{no.id}") if admin.get(u_).status_code != 200]
bad_ += [u_ for u_ in ("/salon", "/salon/mijozlar", "/salon/sharhlar", "/salon/statistika") if ow.get(u_).status_code != 200]
ok(not bad_ and "O&#39;chirilgan foydalanuvchi" not in text_(L + "?q=chirilgan"), f"qolgan sahifalar ishlaydi, nomsiz yozuv ro'yxatda yo'q {bad_}")
with SessionLocal() as s:  # eng katta id o'chirilib, keyingi odamga berilsa
    z = m.User(phone="+998937770009", first_name="Zor", username="zorr", password_hash=sv.hash_password("parol123"))
    sv.create_client(s, z)
    s.commit()
    Z = z.id
zc = login("zorr")
ok(zc.get("/app", follow_redirects=False).status_code == 200, "yangi hisob kiradi")
post(admin, f"{L}/{Z}/ochirish", raqam="0009")
with SessionLocal() as s:
    z = m.User(phone="+998937770009", first_name="Boshqa")
    sv.create_client(s, z)
    s.commit()
    ok(z.id == Z and zc.get("/app", follow_redirects=False).status_code == 303, "id qayta berilsa eski cookie yangi hisobni ochmaydi")

print(f"\nNatija: {passed} o'tdi, {failed} xato")
sys.exit(1 if failed else 0)
