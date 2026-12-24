# Nafis — Denov go'zallik salonlari platformasi (sayt)

Qizlar salonlarga onlayn yoziladi, kremlarni a'zo narxida oladi. Salonlar, ustalar, krem sotuvchilar va admin uchun alohida panellar bor. Dizayn Telegram Web App maketidan olingan: kompyuterda chap menyu, telefonda pastki menyu.

## Ishga tushirish

Kerak: **Python 3.10+**

**Windows:** `run.bat` faylini ikki marta bosing.
**Linux / macOS:** `bash run.sh`

Qo'lda ishga tushirish:
```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # Linux/macOS
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Brauzerda oching: **http://127.0.0.1:8000**

Birinchi ishga tushishda `nafis.db` bazasi yaratiladi va demo ma'lumotlar yoziladi.
Demo ma'lumotlarni qaytadan yozish (baza tozalanadi): `python -m app.seed`

## Demo hisoblar (sinov rejimi)

Kirishda SMS kod: **1111**

| Rol | Telefon |
|---|---|
| Mijoz (Premium) | +998 90 123 45 67 |
| Salon egasi (Lola Beauty) | +998 91 111 22 33 |
| Usta (Madina) | +998 91 222 33 44 |
| Krem sotuvchi | +998 93 555 11 22 |
| Admin | +998 90 000 00 00 |

Yangi raqam kiritsangiz, ro'yxatdan o'tish ochiladi: mijoz, salon egasi yoki sotuvchi bo'lib ro'yxatdan o'tish mumkin. Ustani salon egasi "Ustalar" bo'limidan telefon raqami bilan qo'shadi.

## Imkoniyatlar

**Qiz (mijoz):** salonlar ro'yxati va filtrlar, salon sahifasi (xizmatlar, ustalar, portfolio, sharhlar), usta/kun/bo'sh vaqtni tanlab yozilish, a'zo chegirmasi, aksiya va bonus hisobi, Premium uchun oylik bepul xizmat, yozilishni bekor qilish va ko'chirish, sharh (+500 bonus), shikoyat, kremlar do'koni, savat, yetkazish yoki salondan olish, teri turi testi (6 savol), kosmetolog chati (rasm bilan), to'y paketi (guruh chegirmasi, 20% oldindan to'lov), obuna (Oddiy / Premium, oylik / 3 oylik), bonus darajalari, taklif kodi, profil sozlamalari, xabarlar.

**Salon egasi:** bugungi panel, so'rovlarni qabul qilish yoki rad etish, ustalar kesimida kunlik jadval, qo'lda yozish, mijozlar bazasi va segmentlar, "Sizni sog'indik" xabari, statistika (6 oylik grafik, CSV eksport), xizmatlar va narxlar, ustalar (ish kunlari, ulush, ta'til, avtomatik maosh), aksiyalar (bo'sh vaqt, bayram), sharhlarga javob, salon profili (rasmlar, hujjat), tarif va to'lov.

**Usta:** kunlik jadval, "Keldi / Kelmadi / Xizmat tugadi" belgilari, portfolio rasmlari, oylik daromad.

**Krem sotuvchi:** buyurtmalar (qabul, yo'lda, yetkazildi), mahsulot qo'shish (sertifikat majburiy), ombor, oylik hisob va komissiya.

**Admin:** 4000 a'zo maqsadi bo'yicha progress, MRR, salonlarni tasdiqlash, mahsulot sertifikatlarini tekshirish, foydalanuvchilar (bloklash, Premium sovg'a qilish), to'lovlar va qayta urinish, shikoyatlar, kosmetolog javoblari, ommaviy xabar.

## Sinov rejimidan haqiqiyga o'tish

`.env.example` dan nusxa olib `.env` deb nomlang.

- **To'lov:** `PAYMENT_MODE=live`, Click/Payme kalitlarini yozing. `app/payments.py` dagi `checkout_url()` ga to'lov havolasini, provayder callback'iga esa `apply_paid()` chaqiruvini qo'shing.
- **SMS:** `SMS_MODE=live`. `app/services.py` dagi `send_sms_code()` ga provayderni (Eskiz, Playmobile) ulang.
- **Telegram xabarlari:** `app/services.py` dagi `notify()` hozir xabarni saytdagi "Xabarlar" bo'limiga yozadi. Bot tokenini qo'yib, shu funksiyadan Telegram API ga yuborishni qo'shasiz.
- **Baza:** ko'p foydalanuvchi uchun `DATABASE_URL` orqali PostgreSQL'ga o'ting.
- **Xavfsizlik:** `SECRET_KEY` ni albatta o'zgartiring.

## Testlar

```bash
python -m tests.test_flows
```
45 ta ssenariy tekshiriladi: ro'yxatdan o'tish, yozilish → tasdiq → bajarildi → sharh, bekor qilish, do'kon va to'lov, teri testi, obuna, kosmetolog, to'y paketi, salon/sotuvchi/admin amallari, ruxsatlar.

## Tuzilma

```
app/
  main.py          — ilova, marshrutlar ulanishi
  models.py        — baza jadvallari
  services.py      — biznes qoidalari (chegirma, bo'sh vaqt, bonus, SMS)
  payments.py      — to'lovlar (sinov rejimi)
  seed.py          — demo ma'lumotlar
  routers/         — public, client, salon, master, seller, admin
  templates/       — sahifalar (Jinja2)
  static/css/app.css — dizayn tizimi
tests/test_flows.py
```
