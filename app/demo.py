"""Demo salon va do'konlar. Bor ma'lumotga tegmaydi, ikki marta ishga tushsa takror qo'shmaydi.

python -m app.demo          — qo'shadi (yashirilgan bo'lsa qayta ochadi)
python -m app.demo yashir   — demo salon, do'kon va mahsulotlarni mijozlardan yashiradi

Demo egalarining logini demo_ bilan boshlanadi, paroli yo'q, telefoni mavjud bo'lmagan 00 kodli.
Rasmlar: Unsplash (bepul litsenziya).
"""
import sys
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models as m, services as sv

IMG = "/static/img/demo/{}.jpg"
# login, ega, nom, manzil, mo'ljal, tavsif, muqova, galereya, chegirma, (lat, lng), qo'shimcha, xizmatlar
SALONS = [
    ("demo_nafosat", ("Nafosat", "Rahimova"), "Nafosat Beauty", "Mustaqillik ko'chasi, 14-uy", "Markaziy bozor yonida",
     "Soch, manikyur va makiyaj bir joyda.", "salon-pushti", ["soch-ukladka", "manikyur-qizil", "makiyaj-kech"], 15, (38.2701, 67.8942),
     dict(wifi=True, card_payment=True), [
         ("Soch turmaklash", "Soch", 60, 100000, "soch-ukladka"), ("Soch bo'yash", "Soch", 120, 250000, "soch-rang"),
         ("Gel-lak manikyur", "Manikyur", 90, 90000, "manikyur-qizil"), ("Kechki makiyaj", "Makiyaj", 60, 150000, "makiyaj-kech")]),
    ("demo_zarina", ("Zarina", "Aliyeva"), "Zarina Studio", "Navoiy ko'chasi, 8-uy", "Hokimiyat ro'parasida",
     "Soch parvarishi va bo'yash studiyasi.", "salon-oq", ["salon-keng", "soch-fen", "soch-yuvish"], 10, (38.2649, 67.9013),
     dict(wifi=True, parking=True), [
         ("Ayollar soch kesish", "Soch", 45, 70000, "soch-fen"), ("Soch yuvish va fen", "Soch", 40, 50000, "soch-yuvish"),
         ("Soch parvarishi (niqob)", "Soch", 60, 120000, "soch-parvarish"), ("Ombre bo'yash", "Soch", 180, 400000, "soch-rang")]),
    ("demo_oydin", ("Oydin", "Karimova"), "Oydin Nails", "Navro'z mahallasi, 3-uy", "Maktab yonida",
     "Manikyur va pedikyur ustaxonasi.", "manikyur-jarayon", ["manikyur-klassik", "manikyur-dizayn", "manikyur-lak"], 20, (38.2732, 67.9035),
     dict(card_payment=True), [
         ("Klassik manikyur", "Manikyur", 60, 60000, "manikyur-klassik"), ("Manikyur + gel-lak", "Manikyur", 90, 90000, "manikyur-lak"),
         ("Tirnoq dizayni", "Manikyur", 120, 130000, "manikyur-dizayn"), ("Pedikyur", "Pedikyur", 75, 100000, "pedikyur")]),
    ("demo_malika", ("Malika", "Ismoilova"), "Malika Makeup", "Bo'ston mahallasi, 21-uy", "To'yxona yonida",
     "Makiyaj va kelin bezash.", "makiyaj-stol", ["makiyaj-kun", "makiyaj-kech", "kelin"], 10, (38.2618, 67.8925),
     dict(home_service=True), [
         ("Kunduzgi makiyaj", "Makiyaj", 45, 100000, "makiyaj-kun"), ("Kechki makiyaj", "Makiyaj", 60, 150000, "makiyaj-kech"),
         ("Kelin makiyaji va turmagi", "Kelin xizmatlari", 180, 700000, "kelin"), ("Qosh shakli va bo'yash", "Qosh", 30, 50000, "qosh")]),
    ("demo_gulshan", ("Gulshan", "Saidova"), "Gulshan SPA", "Bog' ko'chasi, 5-uy", "Istirohat bog'i yonida",
     "Tana va yuz parvarishi, massaj.", "spa-xona", ["massaj", "spa-gul", "yuz-niqob"], 15, (38.2755, 67.8967),
     dict(wifi=True, parking=True, card_payment=True), [
         ("Klassik massaj", "Tana parvarishi va SPA", 60, 180000, "massaj"), ("Aroma-massaj", "Tana parvarishi va SPA", 75, 220000, "aroma"),
         ("Yuz tozalash", "Yuz parvarishi", 60, 160000, "yuz-tozalash"), ("Shokoladli yuz niqobi", "Yuz parvarishi", 45, 120000, "yuz-niqob")]),
    ("demo_style", ("Kamola", "Qodirova"), "Style House", "Sharof Rashidov ko'chasi, 30-uy", "Avtovokzal yonida",
     "Butun oila uchun salon.", "salon-qora", ["erkak-soch", "soch-fen", "salon-keng"], 10, (38.2587, 67.8999),
     dict(wifi=True, kids_area=True, women_only=False), [
         ("Erkaklar soch va soqol", "Erkaklar uchun", 45, 60000, "erkak-soch"), ("Ayollar soch kesish", "Soch", 45, 70000, "soch-fen"),
         ("Soch turmaklash", "Soch", 60, 110000, "soch-ukladka"), ("Soch bo'yash", "Soch", 120, 270000, "soch-rang")]),
]
# login, ega, nom, turi, manzil, tavsif, logo, mahsulotlar: nomi, brend, kategoriya, narx, a'zo narxi, soni, rasm
SHOPS = [
    ("demo_atir", ("Sardor", "Toshev"), "Iforlar uyi", "Parfyumeriya", "Mustaqillik ko'chasi, 20-uy", "Ayollar va erkaklar atirlari.", "atir-coco", [
        ("N°5 atir suvi, 100 ml", "Chanel", "Parfyumeriya", 1900000, 1750000, 6, "atir-n5"),
        ("Bleu de Chanel atir suvi, 100 ml", "Chanel", "Parfyumeriya", 1850000, 1700000, 5, "atir-bleu"),
        ("Coco Noir atir suvi, 50 ml", "Chanel", "Parfyumeriya", 1500000, 1390000, 4, "atir-noir"),
        ("Coco Mademoiselle atir suvi, 100 ml", "Chanel", "Parfyumeriya", 1950000, 1800000, 7, "atir-coco")]),
    ("demo_kosmetika", ("Lobar", "Ochilova"), "Go'zal Kosmetika", "Kosmetika", "Navoiy ko'chasi, 11-uy", "Dekorativ kosmetika va yuz parvarishi.", "kosmetika-toplam", [
        ("Makiyaj to'plami", "", "Dekorativ kosmetika", 320000, 285000, 10, "kosmetika-toplam"),
        ("Lab bo'yog'i va lab jilosi", "Clinique", "Dekorativ kosmetika", 210000, 189000, 15, "lab-boyogi"),
        ("Ko'z soyalari va pudra", "", "Dekorativ kosmetika", 260000, 235000, 12, "soya"),
        ("Yuz kremi, 50 ml", "", "Yuz parvarishi", 140000, 125000, 20, "krem"),
        ("Yuz uchun serum, 30 ml", "", "Yuz parvarishi", 165000, 149000, 18, "serum"),
        ("Yuz parvarishi to'plami", "Origins", "Sovg'a to'plamlari", 480000, 430000, 5, "parvarish-toplam")]),
    ("demo_soch", ("Feruza", "Nazarova"), "Soch Olami", "Soch mahsulotlari", "Bo'ston mahallasi, 9-uy", "Shampun, niqob va soch jihozlari.", "soch-toplam", [
        ("Bambuk tolali shampun, 385 ml", "Maui Moisture", "Soch parvarishi", 135000, 119000, 14, "shampun"),
        ("Tiklovchi soch niqobi", "Act+Acre", "Soch parvarishi", 240000, 215000, 8, "soch-niqob"),
        ("Soch parvarishi to'plami, 3 ta", "", "Soch parvarishi", 290000, 260000, 9, "soch-toplam"),
        ("Fen va taroqlar to'plami", "", "Kosmetika aksessuarlari", 520000, 470000, 4, "soch-jihoz"),
        ("Kokos moyi", "Cocooil", "Tana parvarishi", 95000, 85000, 16, "moy")]),
]


def _owner(db: Session, login: str, name: tuple, role: str, n: int) -> tuple[m.User, bool]:
    u = db.scalar(select(m.User).where(m.User.username == login))
    if u:
        return u, False
    u = m.User(phone=f"+99800{n:07d}", username=login, role=role, first_name=name[0], last_name=name[1], region="Surxondaryo viloyati",
               district=sv.DEFAULT_DISTRICT, referral_code=sv.gen_code(6))
    db.add(u)
    db.flush()
    return u, True


def add(db: Session) -> dict:
    done = dict(salon=0, xizmat=0, dokon=0, mahsulot=0)
    for i, (login, who, name, address, landmark, about, cover, gallery, disc, (lat, lng), extra, services) in enumerate(SALONS, 1):
        u, fresh = _owner(db, login, who, m.SALON_OWNER, i)
        if not fresh:
            for s in db.scalars(select(m.Salon).where(m.Salon.owner_id == u.id, m.Salon.status == "blocked")):
                s.status = "active"
            continue
        s = sv.new_salon(db, u, "active", name=name, address=address, landmark=landmark, about=about + " Demo salon.", cover=IMG.format(cover),
                         member_discount=disc, lat=lat, lng=lng, auto_confirm=True, open_sunday="10:00-16:00" if i % 2 else "", **extra)
        db.add_all(m.SalonPhoto(salon_id=s.id, path=IMG.format(g)) for g in gallery)
        db.add_all(m.Service(salon_id=s.id, name=n, category=c, duration=d, price=p, member_discount=disc, photo=IMG.format(ph), master_ids="")
                   for n, c, d, p, ph in services)
        done["salon"] += 1
        done["xizmat"] += len(services)
    for i, (login, who, name, kind, address, about, logo, products) in enumerate(SHOPS, 101):
        u, fresh = _owner(db, login, who, m.SELLER, i)
        if not fresh:
            if u.shop:
                u.shop.status = "active"
            continue
        sh = sv.ensure_shop(db, u, name, kind)
        sh.address, sh.about, sh.logo = address, about + " Demo do'kon.", IMG.format(logo)
        db.add_all(m.Product(seller_id=u.id, name=n, brand=b, category=c, price=p, member_price=mp, stock=st, image=IMG.format(ph),
                             description="Demo mahsulot.", status="active") for n, b, c, p, mp, st, ph in products)
        done["dokon"] += 1
        done["mahsulot"] += len(products)
    db.commit()
    return done


def hide(db: Session):
    owners = select(m.User.id).where(m.User.username.in_([x[0] for x in SALONS + SHOPS]))
    for s in db.scalars(select(m.Salon).where(m.Salon.owner_id.in_(owners), m.Salon.status == "active")):
        s.status = "blocked"
    for sh in db.scalars(select(m.Shop).where(m.Shop.owner_id.in_(owners))):
        sh.status = "blocked"
    db.commit()


if __name__ == "__main__":
    from .db import SessionLocal
    with SessionLocal() as _db:
        if sys.argv[1:] == ["yashir"]:
            hide(_db)
            print("Demo salon va do'konlar yashirildi")
        elif not sys.argv[1:]:
            print("Qo'shildi:", add(_db))
        else:
            sys.exit(__doc__)
