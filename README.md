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

Bor ma'lumotga tegmasdan 6 ta demo salon va 3 ta demo do'kon qo'shish: `python -m app.demo`. Yashirish: `python -m app.demo yashir`. Rasmlari `app/static/img/demo` da (Unsplash).

## Kim nima qiladi

**Admin**
- Salon arizalarini tasdiqlaydi, salon qo'shadi, tahrirlaydi, bloklaydi, o'chiradi; xizmatlari, narxlari va rasmlarini boshqaradi.
- Do'kon ochadi (kosmetika, parfyumeriya va boshqalar), ishlash shartini (komissiya yoki oylik) va to'lov turlarini belgilaydi; hisobini yuritadi.
- Foydalanuvchining ismi, telefoni, logini, paroli va boshqa ma'lumotlarini o'zgartiradi, Premium qo'shadi yoki sababini yozib qaytarib oladi, bloklaydi.
- Asosiy admin foydalanuvchini bazadan butunlay o'chiradi (`sv.delete_user`, telefonning oxirgi 4 raqami so'raladi). Pul hisobi yoki yo'ldagi buyurtma ochiq bo'lsa o'chmaydi (`sv.delete_problem`). Tugagan buyurtma, to'lov va yozilishlar nomsiz qoladi.
- Do'konni mahsulotlari va rasmlari bilan butunlay o'chiradi (`sv.delete_shop`), ochiq buyurtma yoki hisob bo'lsa o'chmaydi (`sv.shop_problem`). Egasi mijoz bo'lib qoladi.
- Asosiy admin (`.env` dagi) boshqa foydalanuvchiga adminlik huquqini beradi yoki oladi (`User.is_admin`). Roli o'zgarmaydi, saytda «Admin panel» tugmasi chiqadi.
- To'lovlar, qaytariladigan pullar, shikoyatlar, foydalanuvchilar va ommaviy xabarlar.

**Salon egasi:** jadval (kunni yopish bilan), so'rovlar, xizmatlar, mijozlar, aksiyalar, sharhlar, statistika.

**Sotuvchi:** buyurtmalar (yangi → mijozga qo'ng'iroq qilib tasdiqlash → yo'lda → yetkazildi; yetkazilgach hisobga tushadi), mahsulotlar, mijozlar, do'kon profili; hisobda savdo, naqd, karta, komissiya yoki oylik, qarz va to'lovlar daftari.

**Mijoz:** salonga yozilish, do'kon va savat, obuna, bonuslar, teri testi, kosmetolog, to'y paketi.

## Salonlar uchun bepul

Salon egasi qo'shilish uchun ham, ishlatish uchun ham pul to'lamaydi. U `/app/salon-ochish` sahifasida ariza beradi, admin tasdiqlagach salon mijozlarga ko'rinadi. Admin salonni o'zi ham qo'sha oladi, bunda u darhol faol bo'ladi.

## Premium

Mijozning bosh sahifasida Premium imtiyozlari slayderi aylanadi (`app/templates/client/_premium_ads.html`). Salon aksiyasining xabari va narxi faqat Premium a'zolarga (sinov davri kirmaydi). Har bir salon xizmatidan mijozga 3% bonus qaytadi (`SERVICE_CASHBACK`). Sovg'a o'yinlarini admin `/admin/sovga` da e'lon qiladi (bir vaqtda bir nechta bo'lishi mumkin): sovg'a, xabar matni, necha kishi yutishi va vaqti. E'lon hamma mijozga boradi, vaqti kelganda bot jarayoni (`run_giveaways`) g'oliblarni faol Premium a'zolar orasidan o'zi tanlab, xabar yuboradi. Karta to'lovi ulanmagan bo'lsa mijoz Premium'ni admindan so'raydi.

## Do'konlar bilan hisob-kitob

Admin har bir do'konga ikki shartdan birini tanlaydi:

- **Komissiya:** yetkazilgan har bir buyurtmadan foiz. Foiz yetkazilgan paytda buyurtmaga yoziladi, keyin o'zgarsa eski savdo o'zgarmaydi.
- **Oylik:** belgilangan summa tanlangan kuni va keyin har oy avtomatik yoziladi. Yopilgan do'konga yozilmaydi.

Karta puli platformaga, naqd pul do'konga tushadi. Qoldiq = karta tushumi + bonus bilan yopilgan qism − komissiya − oylik − do'konga berilgan pul + do'kondan olingan pul. Berilgan va olingan pulni admin `/admin/dokonlar/ID/hisob` sahifasida yozadi; xato yozuv o'chirilmaydi, bekor qilinadi. Do'kon egasi shu hisobni `/sotuvchi/hisob` da ko'radi va provayder ulangan bo'lsa qarzini Click/Payme orqali to'laydi.

## Kosmetolog chati

Premium mijoz kosmetologga kuniga 5 ta xabar yozadi (`CHAT_PER_DAY`), hisob har kuni yangilanadi. Savol avval adminga keladi (sayt va bot). Admin `/admin/kosmetolog` da suhbatni kosmetologga ulaydi yoki o'zi javob beradi; ulangandan keyin ham admin yozishi mumkin. Kosmetologni admin foydalanuvchi sahifasida tayinlaydi, u faqat o'ziga ulangan mijozlarni `/kosmetolog` da ko'radi.

Xabarlar ochiq sahifada yangilamasdan chiqadi: `/jonli` (SSE, `app/live.py`). Turtkilar jarayon xotirasida, shuning uchun uvicorn bitta worker bilan ishlashi kerak.

## Xarita

`/xarita` ilova ichida ochiladi va faqat joyi belgilangan faol salon va do'konlarni ko'rsatadi (`sv.map_places`), Yandex'ning o'z joylari yashiriladi (`app/static/js/map.js`). Joy salon va do'kon formalarida belgilanadi (`partials/map_pick.html`). Kalit: **Admin panel → Ilovalar** (Yandex JavaScript API v3, HTTP Referer: `azima.uz`). Kalitsiz oddiy Yandex vidjeti chiqadi va joy faqat «Turgan joyim» bilan belgilanadi. Bepul tarif sharti: xarita sahifasi hammaga ochiq turishi va Yandex logotipi yopilmasligi kerak.

## Raqamni tasdiqlash

Ro'yxatdan o'tishda kod yo'q: mijoz saytdagi «Telegram orqali tasdiqlash» tugmasi bilan botni ochadi va kontaktini yuboradi. Raqam saytda yozilganiga teng bo'lsa hisob ochiladi va sayt o'zi hisobga kiradi; raqamda hisob bo'lsa «Bu raqamda hisob mavjud» deyiladi. Havola 30 daqiqa ishlaydi va faqat shu ro'yxatga tegishli. Buning uchun `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_NAME` va webhook kerak. `SMS_MODE=live` va `SMS_TOKEN` yozilsa o'rniga SMS kod ishlaydi. Bot ham, SMS ham bo'lmasa kod ekranda ko'rinadi (faqat kompyuterda sinash uchun).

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

- **Do'konlarga pul o'tkazish** avtomatik emas: pulni admin o'zi o'tkazadi va daftarga yozadi.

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

## Android ilova

`android/` — saytni ilova ko'rinishida ochadigan yengil APK (`uz.azima.app`, Android 7 va yangisi). Sayt yangilansa ilovada ham yangilanadi, APK ni faqat `android/` o'zgarganda qayta yig'ish kerak.

`android/yig.sh` → `android/chiqish/azima-<versiya>.apk`. Yangi versiyada skriptdagi `KOD` ni oshiring. Imzo kaliti git'da yo'q: `~/azima-android-kalit/` (nusxasini saqlang, kalitsiz yangilanish chiqarib bo'lmaydi).

## Windows dasturi

`windows/` — C# (.NET Framework 4.8, WinForms + WebView2) dastur, bitta `Azima.exe`. Windows 10/11 da qo'shimcha hech narsa kerak emas. Yig'ish: `dotnet build windows -c Release` → `windows/bin/Release/net48/Azima.exe`.

Saytda beriladigan fayllar: `app/static/ilova/azima.apk` va `Azima.exe`, yoki admin yuklagani (`uploads/ilova/`), qaysi biri yangi bo'lsa. Yuklab olish sahifasi `/ilova`.

### Avtomatik yangilanish

1. `android/yig.sh` da `KOD` va `VERSIYA` ni (yoki `windows/yig.sh` da `VERSIYA` ni) oshiring va skriptni ishga tushiring.
2. Tayyor fayl (`android/chiqish/azima-<versiya>.apk` yoki `windows/chiqish/Azima.exe`) ni asosiy admin **Admin panel → Ilovalar** bo'limida joylaydi.
3. Ilovalar `/ilova/{android|windows}/versiya` ni 6 soatda bir tekshiradi. Android yuklab olib «Yangilash» tugmasini ko'rsatadi; Windows fonda almashtiradi, keyingi ochilishda yangisi ishlaydi. 1.2 dan boshlab dastur ichida yuklab olish bosilsa, shu zahoti yangilanadi; eski versiya ochiq turganda yangi fayl ochilsa, eskisi o'zi yopiladi.

Windows fayli `windows.pem` kaliti bilan imzolanadi, ochiq kalit `app/static/ilova/windows-kalit.txt`. Sayt ham, dastur ham imzosiz faylni rad etadi. Ikkala kalit `~/azima-android-kalit/` da. 1.0 versiya o'zini yangilay olmaydi: undagilarga sayt qo'lda o'rnatishni taklif qiladi.
