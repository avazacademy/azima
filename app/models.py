import secrets
from datetime import datetime, date, time
from sqlalchemy import (BigInteger, Integer, String, Text, Boolean, DateTime, Date, Time, ForeignKey, Float)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base  # noqa: F401 (services Base ni shu yerdan oladi)

# Rollar
CLIENT, SALON_OWNER, SELLER, ADMIN = "client", "salon", "seller", "admin"
MASTER = "master"  # faqat ichki: ustalar alohida login qilmaydi
DELETED = "deleted"  # bitta nomsiz yozuv: o'chirilganlarning hisob-kitobda qolgan buyurtma va to'lovlari shunga o'tadi
ROLE_NAMES = {CLIENT: "Mijoz", SALON_OWNER: "Salonchi", SELLER: "Sotuvchi", ADMIN: "Admin", MASTER: "Usta"}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(10), default=CLIENT)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)  # asosiy admin bergan huquq; roli o'zgarmaydi
    is_cosmet: Mapped[bool] = mapped_column(Boolean, default=False)  # kosmetolog: ulangan mijozlar savoliga javob beradi
    cosmet_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # mijozning savollari kimga ulangan; bo'sh — admin
    first_name: Mapped[str] = mapped_column(String(60), default="")
    last_name: Mapped[str] = mapped_column(String(60), default="")
    birth_date: Mapped[str] = mapped_column(String(20), default="")
    mahalla: Mapped[str] = mapped_column(String(60), default="")
    region: Mapped[str] = mapped_column(String(60), default="")
    district: Mapped[str] = mapped_column(String(60), default="")
    username: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    notify_tg: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # admin xabar oladigan chat
    address: Mapped[str] = mapped_column(String(200), default="")
    skin_type: Mapped[str] = mapped_column(String(30), default="")
    interests: Mapped[str] = mapped_column(String(200), default="")
    shop_name: Mapped[str] = mapped_column(String(100), default="")
    bonus: Mapped[int] = mapped_column(Integer, default=0)
    referral_code: Mapped[str] = mapped_column(String(20), default="")
    referred_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    ref_due: Mapped[bool] = mapped_column(Boolean, default=False)  # taklif bonusi Telegram ulanishini kutyapti
    notify_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_promos: Mapped[bool] = mapped_column(Boolean, default=True)
    hide_photo: Mapped[bool] = mapped_column(Boolean, default=True)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    session_ver: Mapped[int] = mapped_column(Integer, default=lambda: secrets.randbelow(2 ** 30))  # oshsa, ochiq sessiyalar yopiladi.
    # Tasodifiy: SQLite o'chirilgan id ni qayta beradi, eski cookie yangi odamning hisobini ochmasin
    no_show_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    shop = relationship("Shop", back_populates="owner", uselist=False)

    @property
    def full_name(self):
        return (self.first_name + " " + self.last_name).strip() or self.phone

    @property
    def initials(self):
        a = (self.first_name[:1] + self.last_name[:1]).upper()
        return a or "?"


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), default="")


class Shop(Base):
    """Do'kon (kosmetika, parfyumeriya ...). Mahsulotlar egasi orqali bog'lanadi: Product.seller_id == Shop.owner_id."""
    __tablename__ = "shops"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(40), default="Kosmetika")
    phone: Mapped[str] = mapped_column(String(30), default="")
    address: Mapped[str] = mapped_column(String(200), default="")
    about: Mapped[str] = mapped_column(Text, default="")
    logo: Mapped[str] = mapped_column(String(200), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)  # xaritadagi joyi, belgilanmagan bo'lsa bo'sh
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    billing: Mapped[str] = mapped_column(String(12), default="commission")  # commission / monthly
    commission: Mapped[int] = mapped_column(Integer, default=10)  # platforma ulushi, %
    monthly_fee: Mapped[int] = mapped_column(Integer, default=0)  # oylik to'lov, so'm
    monthly_next: Mapped[date | None] = mapped_column(Date, nullable=True)  # keyingi oylik to'lov kuni
    cash_on: Mapped[bool] = mapped_column(Boolean, default=True)
    card_on: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active/blocked
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    owner = relationship("User", back_populates="shop")


class ShopCategory(Base):
    """Sotuvchining o'z kategoriyalari va teri turlari. Yozuv bo'lmasa, tayyor ro'yxat ishlaydi (sv.shop_list)."""
    __tablename__ = "shop_categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="cat")  # cat / skin
    name: Mapped[str] = mapped_column(String(40))


class ShopEntry(Base):
    """Do'kon bilan hisob-kitob daftari. O'chirilmaydi, xato yozuv bekor qilinadi (void)."""
    __tablename__ = "shop_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # monthly: oylik yozildi / payout: do'konga berildi / income: do'kondan olindi
    amount: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(10), default="")  # naqd/karta/click/payme
    note: Mapped[str] = mapped_column(String(200), default="")
    payment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # onlayn to'langan bo'lsa
    void: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    plan: Mapped[str] = mapped_column(String(10))  # trial / oddiy / premium
    starts_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=True)
    method: Mapped[str] = mapped_column(String(10), default="click")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # admin qaytarib olgan
    revoke_reason: Mapped[str] = mapped_column(String(200), default="")
    revoked_days: Mapped[int] = mapped_column(Integer, default=0)  # olib qo'yilganda qolgan kunlar


class Salon(Base):
    __tablename__ = "salons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(200), default="")
    landmark: Mapped[str] = mapped_column(String(200), default="")
    mahalla: Mapped[str] = mapped_column(String(60), default="")
    phone: Mapped[str] = mapped_column(String(30), default="")
    instagram: Mapped[str] = mapped_column(String(60), default="")
    telegram: Mapped[str] = mapped_column(String(80), default="")
    opened_year: Mapped[int] = mapped_column(Integer, default=0)
    card_payment: Mapped[bool] = mapped_column(Boolean, default=False)
    wifi: Mapped[bool] = mapped_column(Boolean, default=False)
    kids_area: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_hours: Mapped[int] = mapped_column(Integer, default=3)
    about: Mapped[str] = mapped_column(Text, default="")
    lat: Mapped[float] = mapped_column(Float, default=38.2667)
    lng: Mapped[float] = mapped_column(Float, default=67.8981)
    open_weekday: Mapped[str] = mapped_column(String(20), default="09:00-20:00")
    open_saturday: Mapped[str] = mapped_column(String(20), default="09:00-18:00")
    open_sunday: Mapped[str] = mapped_column(String(20), default="")
    days_off: Mapped[str] = mapped_column(Text, default="")  # yopiq kunlar: 2026-12-31,2027-01-01
    member_discount: Mapped[int] = mapped_column(Integer, default=20)
    women_only: Mapped[bool] = mapped_column(Boolean, default=True)
    parking: Mapped[bool] = mapped_column(Boolean, default=False)
    home_service: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending/active/rejected/blocked/deleted
    # salonlar uchun hammasi bepul: join_fee, join_paid_at, plan, plan_paid_until ishlatilmaydi, eski bazalar uchun qoldirilgan
    join_fee: Mapped[int] = mapped_column(Integer, default=0)
    join_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reject_note: Mapped[str] = mapped_column(String(300), default="")
    doc_uploaded: Mapped[bool] = mapped_column(Boolean, default=False)
    plan: Mapped[str] = mapped_column(String(10), default="free")  # free/standard/business
    plan_paid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    top_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    logo: Mapped[str] = mapped_column(String(200), default="")
    cover: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    masters = relationship("Master", back_populates="salon")
    services = relationship("Service", back_populates="salon")


class SalonPhoto(Base):
    __tablename__ = "salon_photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    path: Mapped[str] = mapped_column(String(200))


class Master(Base):
    __tablename__ = "masters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(20), default="")
    specialty: Mapped[str] = mapped_column(String(120), default="")
    experience: Mapped[int] = mapped_column(Integer, default=1)
    share_pct: Mapped[int] = mapped_column(Integer, default=40)
    work_days: Mapped[str] = mapped_column(String(20), default="0,1,2,3,4,5")  # 0=Du
    work_start: Mapped[str] = mapped_column(String(5), default="09:00")
    work_end: Mapped[str] = mapped_column(String(5), default="18:00")
    on_vacation: Mapped[bool] = mapped_column(Boolean, default=False)
    vacation_note: Mapped[str] = mapped_column(String(120), default="")
    is_working_now: Mapped[bool] = mapped_column(Boolean, default=True)
    photo: Mapped[str] = mapped_column(String(200), default="")

    salon = relationship("Salon", back_populates="masters")


class MasterWork(Base):
    __tablename__ = "master_works"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("masters.id"), index=True)
    path: Mapped[str] = mapped_column(String(200))


class ServiceTemplate(Base):
    """Global xizmat shablonlari — admin tomonidan boshqariladi."""
    __tablename__ = "service_templates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section: Mapped[str] = mapped_column(String(40))       # soch, tirnoq, makiyaj ...
    section_name: Mapped[str] = mapped_column(String(60))  # Soch, Tirnoq, Makiyaj ...
    subcategory: Mapped[str] = mapped_column(String(80))   # Kesish, Bo'yash ...
    name: Mapped[str] = mapped_column(String(150))         # Soch kesish — ayollar (qisqa)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Service(Base):
    __tablename__ = "services"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    duration: Mapped[int] = mapped_column(Integer, default=60)  # daqiqa
    price: Mapped[int] = mapped_column(Integer)
    member_discount: Mapped[int] = mapped_column(Integer, default=20)
    free_for_premium: Mapped[bool] = mapped_column(Boolean, default=False)  # ishlatilmaydi (eski bazada ustun bor)
    master_ids: Mapped[str] = mapped_column(String(100), default="")  # "1,2"
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)  # o'chirilgan, lekin eski yozilishlarda bor
    photo: Mapped[str] = mapped_column(String(200), default="")

    salon = relationship("Salon", back_populates="services")

    @property
    def master_id_list(self):
        return [int(x) for x in self.master_ids.split(",") if x.strip()]


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    client_name: Mapped[str] = mapped_column(String(80), default="")  # qo'lda yozilganlar uchun
    client_phone: Mapped[str] = mapped_column(String(20), default="")
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("masters.id"), index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"))
    day: Mapped[date] = mapped_column(Date, index=True)
    start: Mapped[time] = mapped_column(Time)
    end: Mapped[time] = mapped_column(Time)
    price: Mapped[int] = mapped_column(Integer)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    bonus_used: Mapped[int] = mapped_column(Integer, default=0)
    final_price: Mapped[int] = mapped_column(Integer)
    is_free_premium: Mapped[bool] = mapped_column(Boolean, default=False)  # faqat eski yozilishlar uchun
    source: Mapped[str] = mapped_column(String(10), default="azima")  # azima/manual
    kind: Mapped[str] = mapped_column(String(10), default="normal")  # normal/wedding
    note: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")
    # pending, confirmed, arrived, done, no_show, cancelled, rejected
    promo_id: Mapped[int | None] = mapped_column(ForeignKey("promotions.id"), nullable=True)
    group_size: Mapped[int] = mapped_column(Integer, default=1)
    deposit: Mapped[int] = mapped_column(Integer, default=0)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    client = relationship("User", foreign_keys=[client_id])
    salon = relationship("Salon")
    master = relationship("Master")
    service = relationship("Service")

    @property
    def display_name(self):
        return self.client.full_name if self.client else (self.client_name or "Mijoz")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), unique=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("masters.id"))
    rating: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    reply: Mapped[str] = mapped_column(Text, default="")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    client = relationship("User")
    booking = relationship("Booking")
    master = relationship("Master")


class Promotion(Base):
    __tablename__ = "promotions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    salon_id: Mapped[int] = mapped_column(ForeignKey("salons.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="free_slot")  # free_slot/comeback/holiday
    title: Mapped[str] = mapped_column(String(120), default="")
    master_id: Mapped[int | None] = mapped_column(ForeignKey("masters.id"), nullable=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id"), nullable=True)
    day: Mapped[date | None] = mapped_column(Date, nullable=True)
    start: Mapped[time | None] = mapped_column(Time, nullable=True)
    end: Mapped[time | None] = mapped_column(Time, nullable=True)
    pct: Mapped[int] = mapped_column(Integer, default=20)
    sent_to: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    salon = relationship("Salon")
    master = relationship("Master")
    service = relationship("Service")


class Giveaway(Base):
    """Premium a'zolar orasidagi sovg'a o'yini."""
    __tablename__ = "giveaways"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prize: Mapped[str] = mapped_column(String(60))
    draw_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open/done/cancelled
    entrants: Mapped[int] = mapped_column(Integer, default=0)
    drawn_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    places: Mapped[int] = mapped_column(Integer, default=1)  # nechta odam yutadi
    draw_time: Mapped[str] = mapped_column(String(5), default="12:00")
    message: Mapped[str] = mapped_column(String(500), default="")  # hammaga boradigan xabar
    photo: Mapped[str] = mapped_column(String(200), default="")
    warned: Mapped[bool] = mapped_column(Boolean, default=False)  # qatnashchi yo'qligi adminga aytilgan

    winners = relationship("User", secondary="giveaway_winners", order_by="User.id")

    @property
    def draw_at(self) -> datetime:
        return datetime.combine(self.draw_on, datetime.strptime(self.draw_time, "%H:%M").time())


class GiveawayWinner(Base):
    __tablename__ = "giveaway_winners"
    giveaway_id: Mapped[int] = mapped_column(ForeignKey("giveaways.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    brand: Mapped[str] = mapped_column(String(60), default="")
    category: Mapped[str] = mapped_column(String(40), default="Yuz parvarishi")
    price: Mapped[int] = mapped_column(Integer)
    member_price: Mapped[int] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, default=0)
    skin_types: Mapped[str] = mapped_column(String(80), default="Hammasi")
    usage: Mapped[str] = mapped_column(String(120), default="")
    expiry: Mapped[str] = mapped_column(String(40), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str] = mapped_column(String(200), default="")
    certificate: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending/active/rejected/hidden
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    seller = relationship("User")

    @property
    def pct(self):
        return round(100 - self.member_price * 100 / self.price) if self.price else 0


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    delivery: Mapped[str] = mapped_column(String(10), default="home")  # home/pickup
    address: Mapped[str] = mapped_column(String(200), default="")
    pickup_salon_id: Mapped[int | None] = mapped_column(ForeignKey("salons.id"), nullable=True)
    method: Mapped[str] = mapped_column(String(10), default="click")
    subtotal: Mapped[int] = mapped_column(Integer)
    member_saving: Mapped[int] = mapped_column(Integer, default=0)
    bonus_used: Mapped[int] = mapped_column(Integer, default=0)
    delivery_fee: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer)
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="new")  # new/accepted/shipping/delivered/cancelled
    fee: Mapped[int | None] = mapped_column(Integer, nullable=True)  # platforma komissiyasi, yetkazilgan paytda qotadi
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # yetkazilgan vaqt
    refund: Mapped[str] = mapped_column(String(10), default="")  # "" / due / done — karta puli qaytarilishi
    cancel_reason: Mapped[str] = mapped_column(String(200), default="")  # sotuvchi yozgan, mijoz ko'radi
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    client = relationship("User", foreign_keys=[client_id])
    seller = relationship("User", foreign_keys=[seller_id])
    items = relationship("OrderItem", back_populates="order")
    pickup_salon = relationship("Salon")

    @property
    def state_name(self):
        pickup = self.delivery == "pickup"
        return {"new": "Yangi", "accepted": "Tasdiqlandi", "shipping": "Olib ketishga tayyor" if pickup else "Yo'lda",
                "delivered": "Olib ketildi" if pickup else "Yetkazildi", "cancelled": "Bekor qilindi"}.get(self.status, self.status)


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    qty: Mapped[int] = mapped_column(Integer, default=1)
    price: Mapped[int] = mapped_column(Integer)

    order = relationship("Order", back_populates="items")
    product = relationship("Product")


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # subscription/order/question/deposit/shop_fee
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(String(200), default="")
    amount: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(10), default="click")
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending/processing/paid/failed/refunded
    error: Mapped[str] = mapped_column(String(200), default="")
    meta: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    user = relationship("User")


class PaymentTx(Base):
    """Click/Payme tranzaksiyasi. state: 1 ochiq, 2 bajarilgan, -1 bekor, -2 qaytarilgan (Payme qoidasi)."""
    __tablename__ = "payment_txs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    provider: Mapped[str] = mapped_column(String(10))
    tid: Mapped[str] = mapped_column(String(64), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    state: Mapped[int] = mapped_column(Integer, default=1)
    reason: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider_time: Mapped[int] = mapped_column(BigInteger, default=0)
    create_time: Mapped[int] = mapped_column(BigInteger, default=0)
    perform_time: Mapped[int] = mapped_column(BigInteger, default=0)
    cancel_time: Mapped[int] = mapped_column(BigInteger, default=0)


class BonusTx(Base):
    __tablename__ = "bonus_txs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    from_client: Mapped[bool] = mapped_column(Boolean, default=True)
    text: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str] = mapped_column(String(200), default="")
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    paid_extra: Mapped[bool] = mapped_column(Boolean, default=False)
    author_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # javobni kim yozgan (admin yoki kosmetolog)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    product = relationship("Product")


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # discount/review/service/other
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    salon_id: Mapped[int | None] = mapped_column(ForeignKey("salons.id"), nullable=True)
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("bookings.id"), nullable=True)
    review_id: Mapped[int | None] = mapped_column(ForeignKey("reviews.id"), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="open")  # open/progress/closed
    resolution: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    author = relationship("User")
    salon = relationship("Salon")
    booking = relationship("Booking")
    review = relationship("Review")


class Broadcast(Base):
    """Admin e'loni: ko'pchilikka bir yo'la yuborilgan xabar."""
    __tablename__ = "broadcasts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(100), default="")
    text: Mapped[str] = mapped_column(Text)
    image: Mapped[str] = mapped_column(String(200), default="")
    audience: Mapped[str] = mapped_column(String(20), default="")  # bo'sh: eski, sarlavhasiz ommaviy xabar
    recipients: Mapped[int] = mapped_column(Integer, default=0)
    with_tg: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(100), default="")
    text: Mapped[str] = mapped_column(String(1000))
    image: Mapped[str] = mapped_column(String(200), default="")
    broadcast_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # admin e'loni
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class AdminMessage(Base):
    """Admin va foydalanuvchi yozishmasi: admin saytdan, foydalanuvchi botdan yozadi."""
    __tablename__ = "admin_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    from_user: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[bool] = mapped_column(Boolean, default=False)  # foydalanuvchi xabarini admin ko'rdimi
    tg_status: Mapped[str] = mapped_column(String(10), default="")  # "", wait, sent, fail
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class SmsCode(Base):
    """Eski ro'yxatdan qolgan, endi yozilmaydi; hisob o'chirilganda tozalash uchun turibdi."""
    __tablename__ = "sms_codes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    code: Mapped[str] = mapped_column(String(6))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class AppRelease(Base):
    """Admin yuklagan ilova versiyasi; o'rnatilgan ilovalar shunga yangilanadi."""
    __tablename__ = "app_releases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)  # android, windows
    code: Mapped[int] = mapped_column(Integer)
    version: Mapped[str] = mapped_column(String(20))
    file: Mapped[str] = mapped_column(String(100))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Signup(Base):
    """Eski ro'yxatdan (Telegramda tasdiqlash) qolgan, endi yozilmaydi; hisob o'chirilganda tozalash uchun turibdi."""
    __tablename__ = "signups"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)  # bot havolasi va brauzer sessiyasini bog'laydi
    phone: Mapped[str] = mapped_column(String(20), index=True)
    data: Mapped[str] = mapped_column(Text, default="")  # forma (JSON), hisob ochilgach o'chiriladi
    tg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)  # havolani ochgan Telegram hisobi
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)  # ochilgan hisob
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class ProductImage(Base):
    __tablename__ = "product_images"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    path: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)

    product = relationship("Product", backref="images_list")
