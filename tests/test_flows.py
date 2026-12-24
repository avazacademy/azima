"""To'liq ssenariy testlari. Ishga tushirish:  python -m tests.test_flows
Har safar alohida vaqtinchalik bazada ishlaydi."""
import io, os, re, sys, tempfile
from datetime import date, timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "test.db")

import logging  # noqa: E402
logging.disable(logging.WARNING)
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app import models as m, services as sv  # noqa: E402
from sqlalchemy import select  # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
passed = failed = 0


def ok(cond, name):
    global passed, failed
    if cond:
        passed += 1
        print("  ✓", name)
    else:
        failed += 1
        print("  ✗", name)


def client(phone, role=None):
    c = TestClient(app)
    if role:
        c.get(f"/kirish?rol={role}")
    c.post("/kirish", data={"phone": phone})
    r = c.post("/kirish/kod", data={"code": "1111"}, follow_redirects=False)
    return c, r.headers.get("location")


def db():
    return SessionLocal()


def pay_last(c, html_or_url):
    loc = html_or_url
    pid = int(re.search(r"/tolov/(\d+)", loc).group(1))
    r = c.post(f"/tolov/{pid}", data={"result": "ok"}, follow_redirects=False)
    return r


print("1. Ro'yxatdan o'tish (taklif kodi bilan)")
c, loc = client("+998977770001", "mijoz")
ok(loc == "/royxat", "yangi raqam ro'yxatga yo'naltiriladi")
r = c.post("/royxat", data={"first_name": "Test", "last_name": "Qiz", "agree": "1", "referral": "MADINA25",
                            "interests": ["Soch"]}, follow_redirects=False)
ok(r.headers["location"] == "/app", "ro'yxatdan so'ng /app")
s = db()
u = s.scalar(select(m.User).where(m.User.phone == "+998977770001"))
ok(sv.user_plan(s, u) == "trial", "7 kunlik sinov ochildi")
ok(u.bonus == 5000, "taklif bonusi +5000")
s.close()

print("2. Salonga yozilish → tasdiq → keldi → tugadi → sharh")
s = db()
svc = s.scalar(select(m.Service).where(m.Service.name == "Pedikyur"))
day = date.today() + timedelta(days=3)
while day.weekday() == 6:
    day += timedelta(days=1)
master = s.get(m.Master, svc.master_id_list[0])
slot = next(sv.hm(t) for t, busy in sv.free_slots(s, master, day, svc.duration) if not busy)
s.close()
r = c.get(f"/app/yozilish/{svc.id}?master={master.id}&d={day.isoformat()}&t={slot}")
ok("Tasdiqlash" in r.text, "narx hisoblandi")
r = c.post(f"/app/yozilish/{svc.id}", data={"master_id": master.id, "d": day.isoformat(), "t": slot, "bonus": 1},
           follow_redirects=False)
ok(r.headers["location"].startswith("/app/tasdiq/"), "yozilish yaratildi")
bid = int(r.headers["location"].rsplit("/", 1)[1])
s = db()
b = s.get(m.Booking, bid)
ok(b.status == "pending" and b.discount > 0 and b.bonus_used == 5000, "a'zo chegirmasi va bonus qo'llandi")
s.close()
r = c.post(f"/app/yozilish/{svc.id}", data={"master_id": master.id, "d": day.isoformat(), "t": slot}, follow_redirects=False)
ok("yozilish/" in r.headers["location"], "band vaqtga ikkinchi marta yozib bo'lmaydi")
owner, _ = client("+998911112233")
owner.post(f"/salon/yozilish/{bid}/qabul")
usta, uloc = client("+998912223344")
ok(uloc == "/usta", "usta paneliga kirdi")
usta.post(f"/usta/yozilish/{bid}/keldi")
usta.post(f"/usta/yozilish/{bid}/tugadi")
s = db()
b = s.get(m.Booking, bid)
u = s.scalar(select(m.User).where(m.User.phone == "+998977770001"))
ok(b.status == "done", "holat: bajarildi")
ok(u.bonus > 0, "xizmatdan keyin bonus tushdi")
s.close()
c.post(f"/app/yozilish/{bid}/sharh", data={"rating": 5, "text": "Zo'r!"})
s = db()
ok(s.scalar(select(m.Review).where(m.Review.booking_id == bid)) is not None, "sharh saqlandi")
s.close()

print("3. Bekor qilish")
s = db()
slot2 = next(sv.hm(t) for t, busy in sv.free_slots(s, master, day, svc.duration) if not busy)
s.close()
r = c.post(f"/app/yozilish/{svc.id}", data={"master_id": master.id, "d": day.isoformat(), "t": slot2}, follow_redirects=False)
bid2 = int(r.headers["location"].rsplit("/", 1)[1])
c.post(f"/app/yozilish/{bid2}/bekor")
s = db()
ok(s.get(m.Booking, bid2).status == "cancelled", "yozilish bekor qilindi")
s.close()

print("4. Do'kon: savat → Click → sotuvchi yetkazadi")
s = db()
prod = s.scalar(select(m.Product).where(m.Product.status == "active", m.Product.stock > 3))
stock0 = prod.stock
s.close()
c.post(f"/app/savat/qosh/{prod.id}", data={"qty": 2})
r = c.get("/app/savat")
ok(prod.name in r.text, "savatda mahsulot bor")
r = c.post("/app/savat/buyurtma", data={"delivery": "home", "address": "Test ko'cha 1", "method": "click"},
           follow_redirects=False)
ok(r.headers["location"].startswith("/tolov/"), "to'lov sahifasiga o'tdi")
pay_last(c, r.headers["location"])
s = db()
o = s.scalar(select(m.Order).order_by(m.Order.id.desc()))
ok(o.paid and s.get(m.Product, prod.id).stock == stock0 - 2, "buyurtma to'landi, ombor kamaydi")
oid = o.id
s.close()
seller, _ = client("+998935551122")
for a in ("qabul", "yolga", "yetkazildi"):
    seller.post(f"/sotuvchi/buyurtma/{oid}/{a}")
s = db()
ok(s.get(m.Order, oid).status == "delivered", "buyurtma yetkazildi")
s.close()

print("5. Teri testi")
for i in range(6):
    c.post("/app/teri-test", data={"s": i, "a": 0})
r = c.get("/app/teri-test/natija")
ok("Quruq" in r.text, "natija: Quruq teri")

print("6. Obuna to'lovi")
r = c.post("/app/obuna", data={"tarif": "premium", "davr": "oy", "method": "payme"}, follow_redirects=False)
pay_last(c, r.headers["location"])
s = db()
u = s.scalar(select(m.User).where(m.User.phone == "+998977770001"))
ok(sv.user_plan(s, u) == "premium", "Premium faollashdi")
s.close()

print("7. Kosmetolog va to'y paketi")
c.post("/app/kosmetolog", data={"text": "Qaysi krem mos?"}, files={"image": ("y.png", PNG, "image/png")})
s = db()
ok(s.scalar(select(m.ChatMessage).where(m.ChatMessage.client_id == u.id)) is not None, "savol yuborildi (rasm bilan)")
s.close()
admin, aloc = client("+998900000000")
ok(aloc == "/admin", "admin kirdi")
admin.post(f"/admin/kosmetolog/{u.id}", data={"text": "Namlantiruvchi krem ishlating", "product_id": prod.id})
r = c.get("/app/kosmetolog")
ok("Namlantiruvchi krem ishlating" in r.text, "kosmetolog javobi ko'rindi")
s = db()
gs = s.scalar(select(m.Salon).where(m.Salon.name == "Gulnora salon"))
ws = [x.id for x in gs.services if x.category in ("Kelin bezash", "Makiyaj")][:2]
s.close()
r = c.post("/app/toy", data={"salon_id": gs.id, "services": ws, "group": 4, "day": (date.today() + timedelta(days=40)).isoformat(),
                              "time": "08:00", "tur": "kelin"}, follow_redirects=False)
ok(r.headers["location"].startswith("/tolov/"), "to'y paketi: oldindan to'lov")
pay_last(c, r.headers["location"])

print("8. Salon egasi amallari")
r = owner.post("/salon/xizmatlar", data={"name": "Test xizmat", "category": "Soch", "duration": 60, "price": 70000, "discount": 20},
               follow_redirects=False)
s = db()
ok(s.scalar(select(m.Service).where(m.Service.name == "Test xizmat")) is not None, "xizmat qo'shildi")
s.close()
owner.post("/salon/ustalar", data={"name": "Yangi Usta", "phone": "+998977770099", "specialty": "Soch", "days": ["0", "1", "2"]})
nu, nloc = client("+998977770099")
ok(nloc == "/usta", "yangi qo'shilgan usta kira oladi")
owner.post("/salon/aksiya", data={"tur": "free_slot", "d": date.today().isoformat(), "start": "18:00", "end": "19:00", "pct": 30})
s = db()
ok(s.scalar(select(m.Promotion).where(m.Promotion.start == sv.parse_hm("18:00"))) is not None, "aksiya e'lon qilindi")
s.close()
owner.post("/salon/profil", data={"name": "Lola Beauty", "about": "Yangilangan", "women_only": "1"},
           files={"photos": ("a.png", PNG, "image/png")})
s = db()
ok(s.scalar(select(m.Salon).where(m.Salon.name == "Lola Beauty")).about == "Yangilangan", "profil saqlandi")
s.close()
rv = None
s = db()
rv = s.scalar(select(m.Review).where(m.Review.reply == "", m.Review.salon_id == 1))
s.close()
owner.post(f"/salon/sharhlar/{rv.id}/javob", data={"reply": "Rahmat!"})
r = owner.post("/salon/tarif", data={"tarif": "standard", "method": "click"}, follow_redirects=False)
pay_last(owner, r.headers["location"])
s = db()
ok(s.get(m.Salon, 1).plan == "standard", "salon tarifi o'zgardi")
s.close()
for u_ in ["/salon", "/salon/jadval", "/salon/mijozlar", "/salon/statistika"]:
    ok(owner.get(u_).status_code == 200, f"{u_} ochiladi")

print("9. Sotuvchi mahsulot qo'shadi → admin tasdiqlaydi")
seller.post("/sotuvchi/mahsulotlar", data={"name": "Test krem", "price": 50000, "member_price": 45000, "stock": 5, "category": "Yuz parvarishi"},
            files={"certificate": ("c.png", PNG, "image/png")})
s = db()
p = s.scalar(select(m.Product).where(m.Product.name == "Test krem"))
ok(p and p.status == "pending", "mahsulot tekshiruvda")
s.close()
admin.post(f"/admin/mahsulotlar/{p.id}/tasdiq")
s = db()
ok(s.get(m.Product, p.id).status == "active", "mahsulot tasdiqlandi")
s.close()

print("10. Yangi salon ro'yxatdan o'tadi → admin tasdiqlaydi")
ns, nsloc = client("+998977770055", "salon")
ns.post("/royxat", data={"first_name": "Yangi", "salon_name": "Test salon", "salon_address": "Markaz 1", "mahalla": "Markaz"})
s = db()
sal = s.scalar(select(m.Salon).where(m.Salon.name == "Test salon"))
ok(sal.status == "pending", "salon tekshiruvda")
s.close()
admin.post(f"/admin/salonlar/{sal.id}/tasdiq")
s = db()
ok(s.get(m.Salon, sal.id).status == "active", "salon tasdiqlandi")
s.close()

print("11. Admin: shikoyat, xabar, to'lovlar")
s = db()
comp = s.scalar(select(m.Complaint).where(m.Complaint.kind == "discount"))
s.close()
admin.post(f"/admin/shikoyatlar/{comp.id}/bonus")
s = db()
ok(s.get(m.Complaint, comp.id).status == "closed", "shikoyat yopildi, bonus qaytarildi")
s.close()
admin.post("/admin/xabar", data={"text": "Sinov xabari", "kimga": "clients"})
r = c.get("/xabarlar")
ok("Sinov xabari" in r.text, "ommaviy xabar mijozga yetdi")
admin.post("/admin/tolovlar/qayta")
for u_ in ["/admin", "/admin/foydalanuvchilar", "/admin/tolovlar", "/admin/shikoyatlar"]:
    ok(admin.get(u_).status_code == 200, f"{u_} ochiladi")

print("12. Ruxsatlar")
r = c.get("/admin", follow_redirects=False)
ok(r.headers["location"] == "/app", "mijoz admin paneliga kira olmaydi")
anon = TestClient(app)
r = anon.get("/app", follow_redirects=False)
ok(r.headers["location"] == "/kirish", "kirmagan foydalanuvchi /kirish ga")
r = anon.post("/kirish/kod", data={"code": "0000"}, follow_redirects=False)
ok(r.headers["location"] == "/kirish", "noto'g'ri kod qabul qilinmaydi")

print(f"\nNatija: {passed} o'tdi, {failed} xato")
sys.exit(1 if failed else 0)
