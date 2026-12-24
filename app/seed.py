"""Demo ma'lumotlar. Ishga tushirish: python -m app.seed  (bazani tozalab qayta to'ldiradi)"""
import random
from datetime import datetime, date, time, timedelta
from sqlalchemy import select, func
from .db import Base, engine, SessionLocal
from . import models as m, services as sv

DEMO = {
    "admin": "+998900000000",
    "client": "+998901234567",
    "salon": "+998911112233",
    "seller": "+998935551122",
}


def run(reset=True):
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.scalar(select(func.count(m.User.id))):
        db.close()
        return
    random.seed(7)
    today = date.today()
    now = datetime.now()

    def user(phone, role, first, last="", **kw):
        kw.setdefault("referral_code", sv.gen_code(6))
        u = m.User(phone=phone, role=role, first_name=first, last_name=last, **kw)
        db.add(u)
        db.flush()
        return u

    admin = user(DEMO["admin"], m.ADMIN, "Avazbek", "Hazratov")

    # --- Mijozlar ---
    madina = user(DEMO["client"], m.CLIENT, "Madina", "Karimova", mahalla="Bo'ston", address="Bo'ston mahallasi, 12-uy",
                  skin_type="Aralash", interests="Manikyur,Qosh-kiprik", referral_code="MADINA25")
    madina.created_at = now - timedelta(days=120)
    names = [("Dilnoza", "Karimova"), ("Gulruh", "Aliyeva"), ("Ziyoda", "To'rayeva"), ("Nigora", "Boboyeva"),
             ("Kamola", "Qodirova"), ("Shahnoza", "Rahimova"), ("Zarina", "Toshpo'latova"), ("Sabina", "Normurodova"),
             ("Lobar", "Ochilova"), ("Feruza", "Nazarova"), ("Malika", "Sattorova"), ("Gulnoza", "Ergasheva"),
             ("Munisa", "Xoliqova"), ("Sevinch", "Murodova"), ("Dildora", "Jo'rayeva"), ("Mohinur", "Abdullayeva")]
    clients = [madina]
    for i, (f, l_) in enumerate(names):
        u = user(f"+99890{1000000 + i * 7919:07d}", m.CLIENT, f, l_, mahalla=random.choice(sv.MAHALLALAR),
                 skin_type=random.choice(sv.SKIN_TYPES), referred_by_id=madina.id if i in (6, 7, 9) else None)
        u.created_at = now - timedelta(days=random.randint(1, 150))
        clients.append(u)
    # obunalar
    db.add(m.Subscription(user_id=madina.id, plan="premium", starts_at=now - timedelta(days=20), expires_at=now + timedelta(days=26)))
    plans = ["premium", "oddiy", "premium", "oddiy", "trial", "premium", "oddiy", "trial", None, "premium", "oddiy",
             "premium", "trial", "oddiy", "premium", "oddiy"]
    for u, p in zip(clients[1:], plans):
        if p:
            days = 6 if p == "trial" else random.randint(3, 28)
            db.add(m.Subscription(user_id=u.id, plan=p, starts_at=now - timedelta(days=5), expires_at=now + timedelta(days=days)))

    # --- Salonlar ---
    def salon(owner_phone, owner_first, owner_last, name, mahalla, address, landmark, disc, plan, status="active", **kw):
        o = user(owner_phone, m.SALON_OWNER, owner_first, owner_last)
        kw.setdefault("doc_uploaded", status == "active")
        s = m.Salon(owner_id=o.id, name=name, mahalla=mahalla, address=address, landmark=landmark, member_discount=disc,
                    phone=sv.pretty_phone(owner_phone), plan=plan, status=status,
                    plan_paid_until=now + timedelta(days=27) if plan != "free" else None, **kw)
        s.created_at = now - timedelta(days=200)
        if plan == "business":
            s.top_until = s.plan_paid_until
        db.add(s)
        db.flush()
        return s

    lola = salon(DEMO["salon"], "Lola", "Ahmedova", "Lola Beauty", "Bo'ston", "Bo'ston mahallasi, Mustaqillik ko'chasi 12",
                 "Bozor yonida, 2-qavat", 20, "business", instagram="@lola_beauty", home_service=True,
                 about="Ayollar uchun shinam salon. Manikyur, soch va qosh-kiprik xizmatlari.")
    gul = salon("+998915550011", "Gulnora", "Saidova", "Gulnora salon", "Markaz", "Markaz, Navoiy ko'chasi 5",
                "Hokimiyat ro'parasida", 15, "standard", about="Soch turmaklari va kelin bezash bo'yicha mutaxassislar.")
    mal = salon("+998915550022", "Malika", "Ismoilova", "Malika studio", "Navro'z", "Navro'z mahallasi, 3-uy",
                "Maktab yonida", 10, "free", open_weekday="10:00-21:00", about="Qosh-kiprik va makiyaj studiyasi.")
    salon("+998935550041", "Sitora", "Nazarova", "Sitora go'zallik", "Navro'z", "Navro'z mahallasi, 18-uy", "", 15, "business",
          status="pending", doc_uploaded=True)
    salon("+998935550042", "Zebo", "Qurbonova", "Zebo salon", "Markaz", "Markaz, 7-uy", "", 10, "business", status="pending")

    # --- Ustalar ---
    def master(s, name, spec, exp, share, phone=None, days="0,1,2,3,4,5", start="09:00", end="18:00", **kw):
        uid = None
        if phone:
            parts = name.split(" ", 1)
            uid = user(phone, m.MASTER, parts[0], parts[1] if len(parts) > 1 else "").id
        mm = m.Master(salon_id=s.id, user_id=uid, name=name, phone=phone or "", specialty=spec, experience=exp,
                      share_pct=share, work_days=days, work_start=start, work_end=end, **kw)
        db.add(mm)
        db.flush()
        return mm

    md = master(lola, "Madina Yusupova", "Manikyur, pedikyur", 6, 40)
    nl = master(lola, "Nilufar Rahimova", "Soch, kelin bezash", 9, 45, "+998912223355", end="19:00")
    sw = master(lola, "Sevara Tosheva", "Qosh-kiprik", 3, 40, "+998912223366")
    g1 = master(gul, "Gulnora Saidova", "Soch, kelin bezash", 12, 50, start="08:30", end="19:00")
    g2 = master(gul, "Oydin Karimova", "Makiyaj", 5, 40)
    k1 = master(mal, "Malika Ismoilova", "Qosh-kiprik, makiyaj", 7, 50, start="10:00", end="20:00")
    k2 = master(mal, "Shirin Olimova", "Manikyur", 2, 35, start="10:00", end="20:00")

    # --- Xizmatlar ---
    def svc(s, cat, name, dur, price, masters, disc=20, free=False):
        x = m.Service(salon_id=s.id, category=cat, name=name, duration=dur, price=price, member_discount=disc,
                      free_for_premium=free, master_ids=",".join(str(mm.id) for mm in masters))
        db.add(x)
        db.flush()
        return x

    L = dict(
        mani=svc(lola, "Manikyur", "Klassik manikyur + gel-lak", 90, 80000, [md]),
        pedi=svc(lola, "Manikyur", "Pedikyur", 60, 90000, [md]),
        soch=svc(lola, "Soch", "Soch turmagi", 60, 100000, [nl], 15),
        bo=svc(lola, "Soch", "Soch bo'yash", 120, 250000, [nl], 15),
        qosh=svc(lola, "Qosh-kiprik", "Qosh to'g'rilash + bo'yash", 40, 50000, [sw], 20, True),
        kip=svc(lola, "Qosh-kiprik", "Kiprik laminatsiya", 60, 120000, [sw]),
        kelin=svc(lola, "Kelin bezash", "Kelin soch turmagi", 120, 350000, [nl], 15),
        mak=svc(lola, "Makiyaj", "Kelin makiyaji", 90, 300000, [nl], 15),
    )
    kr = svc(lola, "Soch", "Keratin", 180, 350000, [nl], 15)
    kr.active = False
    G = dict(
        soch=svc(gul, "Soch", "Soch turmagi", 60, 100000, [g1], 15),
        kelin=svc(gul, "Kelin bezash", "Kelin soch turmagi", 120, 350000, [g1], 15),
        mak=svc(gul, "Makiyaj", "Kelin makiyaji", 90, 300000, [g2], 15),
        mani=svc(gul, "Manikyur", "Manikyur + pedikyur", 120, 150000, [g2], 15),
        qosh=svc(gul, "Qosh-kiprik", "Qosh-kiprik", 60, 80000, [g2], 15),
        sinov=svc(gul, "Makiyaj", "Sinov makiyaji (to'ydan oldin)", 60, 120000, [g2], 15),
    )
    K = dict(
        qosh=svc(mal, "Qosh-kiprik", "Qosh to'g'rilash", 40, 60000, [k1], 10, True),
        kip=svc(mal, "Qosh-kiprik", "Kiprik uzaytirish", 90, 150000, [k1], 10),
        mak=svc(mal, "Makiyaj", "Kechki makiyaj", 60, 120000, [k1], 10),
        mani=svc(mal, "Manikyur", "Manikyur", 60, 60000, [k2], 10),
    )

    # --- Yozilishlar (6 oy) ---
    all_services = [(lola, list(L.values())[:6]), (gul, list(G.values())[:5]), (mal, list(K.values()))]
    masters_by_id = {mm.id: mm for mm in [md, nl, sw, g1, g2, k1, k2]}
    bookings = []
    for back in range(170, 0, -1):
        d = today - timedelta(days=back)
        growth = 1 + (170 - back) / 60
        for s, svcs in all_services:
            n = int(random.random() * 3 * growth) if s is lola else int(random.random() * 2 * growth)
            for _ in range(n):
                x = random.choice(svcs)
                mm = masters_by_id[x.master_id_list[0]]
                if not sv.master_works_on(mm, d):
                    continue
                h = random.randint(int(mm.work_start[:2]), int(mm.work_end[:2]) - 2)
                st = time(h, random.choice([0, 30]))
                c = random.choice(clients)
                azima = random.random() < 0.55
                disc = round(x.price * (s.member_discount if azima else 0) / 100 / 1000) * 1000
                status = random.choices(["done", "no_show", "cancelled"], [0.9, 0.04, 0.06])[0]
                b = m.Booking(client_id=c.id if azima else None, client_name="" if azima else random.choice(names)[0] + " (tel.)",
                              salon_id=s.id, master_id=mm.id, service_id=x.id, day=d, start=st,
                              end=sv.add_minutes(st, x.duration), price=x.price, discount=disc, final_price=x.price - disc,
                              source="azima" if azima else "manual", status=status)
                b.created_at = datetime.combine(d, time(8)) - timedelta(days=1)
                db.add(b)
                bookings.append(b)
    db.flush()

    # bugungi va kelgusi yozilishlar (dizayndagidek)
    def bk(c, x, mm, d, hhmm, status="confirmed", source="azima", name="", note=""):
        st = sv.parse_hm(hhmm)
        plan = "premium"
        pct = x.salon.member_discount if source == "azima" else 0
        disc = round(x.price * pct / 100 / 1000) * 1000
        b = m.Booking(client_id=c.id if c else None, client_name=name, salon_id=x.salon_id, master_id=mm.id, service_id=x.id,
                      day=d, start=st, end=sv.add_minutes(st, x.duration), price=x.price, discount=disc,
                      final_price=x.price - disc, source=source, status=status, note=note)
        db.add(b)
        return b

    t1 = today + timedelta(days=1)
    bk(clients[1], L["mani"], md, today, "10:00", "done")
    bk(clients[2], L["pedi"], md, today, "14:00", "arrived", note="Och pushti rang xohlayman")
    bk(clients[4], L["kip"], sw, today, "13:00", "confirmed", "manual", "Nigora B.")
    bk(clients[3], L["bo"], nl, today, "09:00", "done", "manual", "Ziyoda T.")
    bk(clients[6], L["soch"], nl, today, "12:00", "confirmed")
    bk(clients[11], L["qosh"], sw, today, "11:00", "confirmed")
    bk(clients[10], L["qosh"], sw, today, "15:00", "confirmed")
    bk(clients[1], L["mani"], md, t1, "11:00", "pending")
    bk(clients[6], L["soch"], nl, today + timedelta(days=2), "14:00", "pending")
    bk(madina, L["mani"], md, t1, "15:30", "confirmed")
    b_free = bk(madina, K["qosh"], k1, today + timedelta(days=5), "11:00", "pending")
    b_free.discount, b_free.final_price, b_free.is_free_premium = b_free.price, 0, True
    bk(clients[10], L["mani"], md, today, "17:30", "confirmed")
    # Madinaning o'tgan yozilishlari
    for i, (x, mm, ago) in enumerate([(G["soch"], g1, 7), (L["mani"], md, 12), (L["qosh"], sw, 30), (L["mani"], md, 40)]):
        b = bk(madina, x, mm, today - timedelta(days=ago), "12:00", "done")
        bookings.append(b)
    db.flush()

    # --- Sharhlar ---
    texts = ["Vaqtida qabul qilishdi, gel-lak 3 haftadan beri turibdi.", "Juda yoqdi, yana kelaman!", "Usta juda e'tiborli.",
             "Chegirma ham ishladi, rahmat.", "Toza va shinam salon.", "Natija zo'r chiqdi."]
    reviewed = 0
    for b in bookings:
        if b.status == "done" and b.client_id and random.random() < 0.45 and b.client_id != madina.id:
            r = m.Review(booking_id=b.id, client_id=b.client_id, salon_id=b.salon_id, master_id=b.master_id,
                         rating=random.choices([5, 4, 3], [0.82, 0.14, 0.04])[0], text=random.choice(texts),
                         reply="Rahmat, yana kutamiz!" if random.random() < 0.7 else "")
            r.created_at = datetime.combine(b.day, time(19))
            db.add(r)
            reviewed += 1
    db.flush()
    sh_b = bk(clients[6], G["soch"], g1, today - timedelta(days=1), "14:00", "done")
    db.flush()
    db.add(m.Review(booking_id=sh_b.id, client_id=clients[6].id, salon_id=gul.id, master_id=g1.id, rating=3,
                    text="Xizmat yaxshi, lekin 20 daqiqa kutdim."))
    lb = bk(clients[6], L["soch"], nl, today - timedelta(days=1), "10:00", "done")
    db.flush()
    rv = m.Review(booking_id=lb.id, client_id=clients[6].id, salon_id=lola.id, master_id=nl.id, rating=3,
                  text="Xizmat yaxshi, lekin 20 daqiqa kutdim.")
    db.add(rv)
    db.flush()

    # --- Aksiyalar ---
    db.add(m.Promotion(salon_id=gul.id, kind="free_slot", title="Soch turmagi · −30%", master_id=g1.id, service_id=G["soch"].id,
                       day=today, start=time(14), end=time(16), pct=30, sent_to=1200))
    db.add(m.Promotion(salon_id=mal.id, kind="free_slot", title="Qosh-kiprik · −25%", master_id=k1.id, service_id=K["qosh"].id,
                       day=today, start=time(11), end=time(13), pct=25, sent_to=1200))
    db.add(m.Promotion(salon_id=lola.id, kind="free_slot", title="Soch turmagi · −30%", master_id=nl.id, service_id=L["soch"].id,
                       day=today, start=time(16), end=time(18), pct=30, sent_to=1180))
    db.add(m.Promotion(salon_id=lola.id, kind="comeback", title="\"Sizni sog'indik\" −15%", pct=15, sent_to=54))

    # --- Sotuvchi va mahsulotlar ---
    seller = user(DEMO["seller"], m.SELLER, "Dilshod", "Rahmonov", shop_name="Go'zallik Market")
    prods = [
        ("Namlantiruvchi krem, 50 ml", "CeraVe", "Yuz parvarishi", 185000, 148000, 14, "Quruq, Normal, Aralash",
         "Terini 24 soat namlaydi, himoya qatlamini tiklaydi. Yog'li yaltirash qoldirmaydi. Tarkibida seramidlar va gialuron kislotasi bor.",
         "Ertalab va kechqurun", "2028-yil mart"),
        ("Quyoshdan himoya SPF 50", "La Roche-Posay", "Tana parvarishi", 260000, 221000, 9, "Hammasi",
         "Kundalik himoya, yengil tekstura, oq iz qoldirmaydi.", "Ertalab, tashqariga chiqishdan oldin", "2027-yil dekabr"),
        ("Niatsinamid serum 10%", "The Ordinary", "Dekorativ kosmetika", 140000, 112000, 2, "Yog'li, Aralash",
         "Teshikchalarni toraytiradi, yog'li yaltirashni kamaytiradi.", "Kechqurun", "2027-yil oktabr"),
        ("Yuz yuvish ko'pigi", "Mahalliy brend", "Shaxsiy gigiyena", 75000, 67500, 20, "Hammasi",
         "Yumshoq tozalovchi ko'pik, terini quritmaydi.", "Ertalab va kechqurun", "2027-yil iyun"),
        ("Soch uchun niqob", "Mahalliy brend", "Soch parvarishi", 95000, 85000, 6, "Hammasi",
         "Sochni oziqlantiradi va tiklovchi ta'sir ko'rsatadi.", "Haftada 2 marta", "2027-yil may"),
    ]
    P = []
    for name, brand, cat, price, mp, stock, skins, desc, usage, exp in prods:
        p = m.Product(seller_id=seller.id, name=name, brand=brand, category=cat, price=price, member_price=mp, stock=stock,
                      skin_types=skins, description=desc, usage=usage, expiry=exp, certificate="/static/img/sertifikat.png",
                      status="active" if "niqob" not in name.lower() else "pending")
        db.add(p)
        P.append(p)
    db.flush()

    def order(c, items, status, method="click", days_ago=0, delivery="home"):
        full = sum(p.price * q for p, q in items)
        sub = sum(p.member_price * q for p, q in items)
        o = m.Order(client_id=c.id, seller_id=seller.id, delivery=delivery, address=c.address or f"{c.mahalla} mahallasi",
                    pickup_salon_id=lola.id if delivery == "pickup" else None, method=method, subtotal=full,
                    member_saving=full - sub, total=sub, paid=method != "naqd", status=status)
        o.created_at = now - timedelta(days=days_ago, hours=1)
        db.add(o)
        db.flush()
        for p, q in items:
            db.add(m.OrderItem(order_id=o.id, product_id=p.id, qty=q, price=p.member_price))
        return o

    order(madina, [(P[0], 1), (P[3], 1)], "new")
    order(clients[7], [(P[1], 1)], "new", "naqd", delivery="pickup")
    order(clients[2], [(P[2], 1)], "new")
    order(clients[5], [(P[3], 2)], "new", "payme")
    order(clients[9], [(P[0], 1)], "shipping", days_ago=1)
    for i in range(14):
        order(random.choice(clients), [(random.choice(P[:4]), 1)], "delivered", days_ago=random.randint(1, 25))

    # --- Bonuslar ---
    for amount, reason, ago in [(5000, "Dugona taklifi · Zarina", 13), (-6000, "Krem xaridida ishlatildi", 9),
                                (3200, "Manikyur · Lola Beauty", 4), (500, "Sharh uchun", 4), (5000, "Dugona taklifi · Feruza", 3),
                                (4700, "Soch turmagi · Gulnora salon", 1)]:
        t = m.BonusTx(user_id=madina.id, amount=amount, reason=reason)
        t.created_at = now - timedelta(days=ago)
        db.add(t)
    madina.bonus = 12400

    # --- To'lovlar ---
    for u in clients:
        sub = db.scalar(select(m.Subscription).where(m.Subscription.user_id == u.id))
        if sub and sub.plan in ("oddiy", "premium"):
            for k in range(3):
                p = m.Payment(user_id=u.id, purpose="subscription", amount=sv.PLAN_PRICES.get(sub.plan, sv.PLAN_PRICES["premium"]),
                              description=f"{sub.plan.capitalize()} obuna · 30 kun", provider=random.choice(["click", "click", "payme", "uzum"]),
                              status="paid", meta=f"plan={sub.plan};days=30")
                p.created_at = now - timedelta(days=30 * k + random.randint(0, 5))
                db.add(p)
    lobar = clients[9]
    db.add(m.Payment(user_id=lobar.id, purpose="subscription", amount=15000, description="Oddiy obuna · 30 kun",
                     provider="click", status="failed", error="Kartada mablag' yetmadi", meta="plan=oddiy;days=30"))
    for s in (lola, gul):
        p = m.Payment(user_id=s.owner_id, purpose="salon_plan", amount=sv.SALON_PLANS[s.plan],
                      description=f"{sv.SALON_PLAN_NAMES[s.plan]} tarif · 30 kun", provider="payme", status="paid",
                      meta=f"plan={s.plan};salon={s.id}")
        p.created_at = now - timedelta(days=3)
        db.add(p)

    # --- Kosmetolog chati ---
    for from_c, text, mins in [(True, "Assalomu alaykum. Peshonamda mayda toshmalar chiqyapti, qaysi krem ishlatsam bo'ladi?", 50),
                               (False, "Va alaykum assalom! Teri testingizga ko'ra teringiz aralash. Kechqurun niatsinamidli serum, ertalab yengil namlantiruvchi krem va SPF tavsiya qilaman.", 40),
                               (False, "", 39),
                               (False, "2 haftadan keyin natijani rasmga olib yuboring, solishtiramiz.", 38)]:
        cm = m.ChatMessage(client_id=madina.id, from_client=from_c, text=text, product_id=P[2].id if not text else None)
        cm.created_at = now - timedelta(days=20, minutes=mins)
        db.add(cm)
    cm = m.ChatMessage(client_id=clients[5].id, from_client=True, text="Yuzim qizarib ketyapti, qaysi krem yumshoqroq?")
    db.add(cm)

    # --- Shikoyatlar ---
    sb = bk(clients[6], K["qosh"], k1, today - timedelta(days=2), "15:00", "done")
    db.flush()
    db.add(m.Complaint(kind="discount", author_id=clients[6].id, salon_id=mal.id, booking_id=sb.id,
                       text="Premium a'zoman, lekin salonda chegirmani berishmadi."))
    db.add(m.Complaint(kind="review", author_id=lola.owner_id, salon_id=lola.id, review_id=rv.id,
                       text="Sharhda haqoratli so'zlar ishlatilgan"))

    db.commit()
    db.close()


if __name__ == "__main__":
    run(reset=True)
    print("Demo ma'lumotlar yozildi.")
    for k, v in DEMO.items():
        print(f"  {k:7} {v}")
