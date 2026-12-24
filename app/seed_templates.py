"""Xizmat shablonlarini bazaga yozish."""
from .db import Base, engine, SessionLocal
from . import models as m

TEMPLATES = [
    # section, section_name, subcategory, [names...]
    ("soch", "Soch", "Kesish", [
        "Soch kesish — ayollar (qisqa)",
        "Soch kesish — ayollar (o'rta)",
        "Soch kesish — ayollar (uzun)",
        "Soch kesish — erkaklar (klassik)",
        "Soch kesish — erkaklar (mashine)",
        "Soch kesish — bolalar (qiz)",
        "Soch kesish — bolalar (o'g'il)",
    ]),
    ("soch", "Soch", "Yuvish / Quritish", [
        "Soch yuvish + quritish",
        "Soch yuvish + turmak",
        "Soch kesish + turmak",
    ]),
    ("soch", "Soch", "Bo'yash", [
        "Soch bo'yash — to'liq (qisqa)",
        "Soch bo'yash — to'liq (o'rta)",
        "Soch bo'yash — to'liq (uzun)",
        "Ildiz bo'yash (retouche)",
        "Highlights (bir rang)",
        "Highlights (ko'p rang)",
        "Balayage",
        "Ombre",
        "Shatush",
        "Kolorirovanie",
        "Tonirovanie",
    ]),
    ("soch", "Soch", "To'g'irlash / Parvarish", [
        "Keratin to'g'irlash (qisqa)",
        "Keratin to'g'irlash (o'rta)",
        "Keratin to'g'irlash (uzun)",
        "Braziliya to'g'irlash",
        "Koreys to'g'irlash",
        "Laminatsiya (qisqa)",
        "Laminatsiya (o'rta)",
        "Laminatsiya (uzun)",
        "Soch botox",
        "Soch maskasi",
        "Soch ampulasi (intensiv parvarish)",
        "Oleum (yog' bilan parvarish)",
    ]),
    ("soch", "Soch", "Buklash / Styling", [
        "Perm — klassik",
        "Perm — biologik",
        "Soch turmak (oddiy)",
        "Soch turmak (to'y / rasmiy)",
        "Soch o'rish (oddiy)",
        "Soch o'rish (murakkab)",
        "Braids / Cornrows",
        "Dredlar / Afro",
    ]),
    ("soch", "Soch", "Uzaytirish", [
        "Soch uzaytirish — kaps",
        "Soch uzaytirish — lenta",
        "Soch uzaytirish — mikroring / terma",
        "Soch uzaytirish olib tashlash",
    ]),

    ("qosh_kirpik", "Qosh va Kirpik", "Qosh", [
        "Qosh dizayni (shakllantirish)",
        "Qosh dizayni — ip bilan",
        "Qosh dizayni — mum bilan",
        "Qosh bo'yash — henna",
        "Qosh bo'yash — kimyoviy boya",
        "Qosh laminatsiyasi",
        "Qosh permanent — microblading",
        "Qosh permanent — microshading",
        "Qosh permanent — ombre brow",
        "Qosh permanent — kombinatsion",
        "Qosh permanent korreksiyasi",
    ]),
    ("qosh_kirpik", "Qosh va Kirpik", "Kirpik", [
        "Kirpik uzaytirish — klassik (1D)",
        "Kirpik uzaytirish — 2D hajmli",
        "Kirpik uzaytirish — 3D–6D hajmli",
        "Kirpik uzaytirish — mega hajm",
        "Kirpik uzaytirish korreksiyasi",
        "Kirpik uzaytirish olib tashlash",
        "Kirpik laminatsiyasi",
        "Kirpik Lift (ko'tarish)",
        "Kirpik bo'yash",
        "Kirpik + qosh bo'yash (kompleks)",
    ]),

    ("makiyaj", "Makiyaj", "Makiyaj", [
        "Kundalik makiyaj",
        "Oqshomgi makiyaj",
        "To'y makiyaji — kelin",
        "To'y makiyaji — mehmon",
        "Foto / video makiyaj",
        "Sahna makiyaji",
        "Makiyaj master-klassi",
    ]),
    ("makiyaj", "Makiyaj", "Permanent makiyaj", [
        "Permanent — qoshlar",
        "Permanent — lablar (kontur)",
        "Permanent — lablar (to'liq)",
        "Permanent — yuqori eyeliner",
        "Permanent — quyi eyeliner",
        "Permanent makiyaj korreksiyasi",
        "Permanent makiyaj olib tashlash",
    ]),

    ("tirnoq", "Tirnoq", "Qo'l (manikur)", [
        "Manikur — klassik",
        "Manikur — apparatli (quruq)",
        "Manikur — kombinatsiyali",
        "Frantsuz manikur",
        "SPA manikur",
        "Gel-lak (qo'l)",
        "Gel-lak olib tashlash",
        "Akril uzaytirish",
        "Gel uzaytirish",
        "Akril / gel olib tashlash",
        "Nail-art (1 tirnoq)",
        "Nail-art (to'liq set)",
        "Rhinestone / dizayn",
    ]),
    ("tirnoq", "Tirnoq", "Oyoq (pedikur)", [
        "Pedikur — klassik",
        "Pedikur — apparatli",
        "Pedikur — kombinatsiyali",
        "SPA pedikur",
        "Tibbiy pedikur",
        "Gel-lak (oyoq)",
        "Pata (qattiq teri)",
    ]),
    ("tirnoq", "Tirnoq", "Kompleks", [
        "Manikur + pedikur",
    ]),

    ("yuz", "Yuz Parvarishi", "Tozalash", [
        "Yuz tozalash — ultratovush",
        "Yuz tozalash — mexanik",
        "Yuz tozalash — vakuum",
        "Yuz tozalash — kombinatsiyali",
        "Kimyoviy piling (yengil)",
        "Kimyoviy piling (o'rta)",
        "Mexanik piling (skrab)",
    ]),
    ("yuz", "Yuz Parvarishi", "Niqoblar", [
        "Gilina niqobi",
        "Alginate niqobi",
        "Kollogen niqobi",
    ]),
    ("yuz", "Yuz Parvarishi", "Massaj", [
        "Yuz massaji — klassik",
        "Yuz massaji — plastinka",
        "Yuz massaji — Zhen-chjen",
    ]),
    ("yuz", "Yuz Parvarishi", "Apparatli", [
        "Darsonval",
        "Kriomassaj",
        "Ultrafonoforez",
        "Mikrotoklarli terapiya",
        "RF ko'tarish (radio chastota)",
        "Mikronidling",
    ]),
    ("yuz", "Yuz Parvarishi", "Ukol / Injeksiya", [
        "Mezoterapiya (igna)",
        "Mezoterapiya (igsiz)",
        "Biorevitalizatsiya",
        "Plazmolifting (PRP)",
        "Botulin (Botox) ukoli",
        "Filler (lab, yonoq)",
        "Gialuron ukoli",
    ]),

    ("depilatsiya", "Depilatsiya", "Mum / Shugaring", [
        "Qo'ltiq — mum",
        "Bikini (kichik) — mum",
        "Bikini (chuqur / to'liq) — mum",
        "Oyoq (to'liq) — mum",
        "Oyoq (yarim) — mum",
        "Yuz (mo'ylov, iyak) — mum",
        "Qo'l — mum",
        "Qo'ltiq — shugaring (pasta)",
        "Bikini — shugaring",
        "Oyoq — shugaring",
    ]),
    ("depilatsiya", "Depilatsiya", "Lazer", [
        "Lazer depilatsiya — qo'ltiq",
        "Lazer depilatsiya — bikini",
        "Lazer depilatsiya — oyoq to'liq",
        "Lazer depilatsiya — yuz",
        "Lazer depilatsiya — qo'l",
        "Elektroepilatsiya",
    ]),

    ("tana", "Tana Parvarishi", "Massaj", [
        "Klassik massaj — umumiy",
        "Klassik massaj — orqa / kamar",
        "Sport massaji",
        "Relaxatsion massaj",
        "Aromatterapiya massaji",
        "Issiq toshlar bilan massaj",
        "Thai massaji",
        "Limfodrenaj massaj",
        "Antigsellyulit massaj",
    ]),
    ("tana", "Tana Parvarishi", "Apparatli", [
        "Pressoterapiya",
        "LPG massaj",
        "Kavitatsiya (ultratovush)",
        "RF tana ko'tarish",
        "Kriolipoliz",
    ]),
    ("tana", "Tana Parvarishi", "O'rash", [
        "Tana o'rash — balchi",
        "Tana o'rash — shokolad",
        "Tana o'rash — dengiz o'ti",
    ]),
    ("tana", "Tana Parvarishi", "Boshqa", [
        "Spray-tan (bronzlash)",
        "Krioterapiya",
    ]),

    ("spa", "SPA va Hamom", "SPA", [
        "SPA marosim — umumiy",
        "Hamom (hammom)",
        "Sauna",
        "Solarium",
        "Jakuzi",
        "SPA paketi — soch + yuz + tana",
        "To'y SPA paketi",
    ]),

    ("konsultatsiya", "Konsultatsiya", "Konsultatsiya", [
        "Soch konsultatsiyasi",
        "Teri konsultatsiyasi",
        "Makiyaj maslahat",
        "Makiyaj master-klassi",
        "Qosh dizayn o'rgatish",
        "Nail-art o'rgatish",
    ]),
]


def run():
    Base.metadata.create_all(engine)
    db = SessionLocal()
    existing = db.query(m.ServiceTemplate).count()
    if existing > 0:
        print(f"Allaqachon {existing} ta shablon bor — o'tkazib yuborildi.")
        db.close()
        return
    order = 0
    for section, section_name, subcat, names in TEMPLATES:
        for name in names:
            db.add(m.ServiceTemplate(
                section=section,
                section_name=section_name,
                subcategory=subcat,
                name=name,
                sort_order=order,
            ))
            order += 1
    db.commit()
    total = db.query(m.ServiceTemplate).count()
    print(f"{total} ta xizmat shabloni qo'shildi.")
    db.close()


if __name__ == "__main__":
    run()
