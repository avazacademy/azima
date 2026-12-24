# Azima — go'zallik salonlariga onlayn yozilish platformasi

Mijoz salonni topib, bo'sh vaqtga onlayn yoziladi va kosmetika/parfyumeriya do'konlaridan xarid qiladi. Salon egasi, sotuvchi va admin uchun alohida panellar bor. FastAPI, SQLAlchemy, Jinja2 va SQLite'da yozilgan.

## Ishga tushirish

Python 3.10+ kerak.

- **Windows:** `run.bat`
- **Linux / macOS:** `bash run.sh`

Qo'lda:
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # qiymatlarni to'ldiring
uvicorn app.main:app --reload
```
Sayt: http://127.0.0.1:8000, admin: http://127.0.0.1:8000/admin

Birinchi ishga tushishda bo'sh baza (`salon.db`) va admin hisobi yaratiladi. Admin paroli `.env` dagi `ADMIN_PASSWORD`; bo'sh bo'lsa, tasodifiy parol logga yoziladi.

Sinash uchun namunaviy ma'lumot: `python -m app.seed`. **Bu buyruq bazani tozalaydi, uni haqiqiy serverda ishlatmang.** Tayyor loginlar uchun `DEMO_LOGINS=1` qiling.

## Kim nima qiladi

**Admin**
- Salon qo'shadi, tahrirlaydi, bloklaydi, o'chiradi; xizmatlari, narxlari va rasmlarini boshqaradi.
- Har bir salonga qo'shilish to'lovini belgilaydi. Standart summa "Salonlar" sahifasida.
- Do'kon ochadi (kosmetika, parfyumeriya va boshqalar), komissiya va to'lov turlarini belgilaydi.
- To'lovlar, qaytariladigan pullar, shikoyatlar, foydalanuvchilar va ommaviy xabarlar.

**Salon egasi:** jadval, so'rovlar, xizmatlar, mijozlar, aksiyalar, sharhlar, statistika.

**Sotuvchi:** buyurtmalar, mahsulotlar, mijozlar, do'kon profili; hisobda karta, naqd va komissiya alohida.

**Mijoz:** salonga yozilish, do'kon va savat, obuna, bonuslar, teri testi, kosmetolog, to'y paketi.

## Qo'shilish to'lovi

Summa 0 dan katta bo'lsa, salon "To'lov kutilmoqda" holatida turadi: egasi panelga kirib xizmatlarini to'ldira oladi, lekin mijozlarga ko'rinmaydi. Click/Payme orqali to'lansa yoki admin naqd to'lovni tasdiqlasa, salon ochiladi.

## Karta to'lovi (Click / Payme)

1. `.env` da `PAYMENT_MODE=live` qiling va provayder bergan kalitlarni yozing.
2. Provayder kabinetida manzillarni kiriting:

| Provayder | Manzil |
|---|---|
| Click Prepare | `https://SAYT/tolov/click/prepare` |
| Click Complete | `https://SAYT/tolov/click/complete` |
| Payme | `https://SAYT/tolov/payme` (hisob maydoni: `payment_id`) |

3. Ishga tushirishdan oldin provayderning sinov muhitida tekshiring.

Kaliti to'liq bo'lmagan provayder mijozga ko'rsatilmaydi va faqat naqd qoladi. `PAYMENT_MODE=test` da soxta to'lov sahifasi ochiladi, uni haqiqiy saytda ishlatmang.

## Hali ulanmagan

- **SMS:** `app/services.py` dagi `send_sms_code()` ga provayder ulanishi kerak. Hozir kod ekranda ko'rinadi.
- **Salon tarifi muddati** tugaganda salon avtomatik yopilmaydi.
- **Do'konlarga pul o'tkazish** hisoblanadi, lekin o'tkazilgani qayd etilmaydi.

## Testlar

```bash
python -m tests.test_flows
python -m tests.test_manage_pay
```

## Tuzilma

```
app/
  main.py        — ilova va marshrutlar
  models.py      — baza jadvallari
  services.py    — biznes qoidalari
  payments.py    — to'lovlar
  routers/       — public, pay, client, salon, master, seller, admin, telegram
  templates/     — sahifalar
  static/        — CSS va rasmlar
tests/
```
