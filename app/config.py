import logging, os, secrets

# .env faylini o'qish (agar bo'lsa) — qo'shimcha kutubxonasiz
_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
if os.path.exists(_env):
    with open(_env, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())


def _secret(name: str, nbytes: int) -> str:
    """Maxfiy qiymat kodda saqlanmaydi: .env da bo'lmasa, har ishga tushishda tasodifiy yaratiladi."""
    v = os.getenv(name, "").strip()
    if v and v not in ("dev-secret-kaliti-o'zgartiring", "bu-yerga-uzun-tasodifiy-satr-yozing"):
        return v
    logging.getLogger("azima").warning("%s .env da berilmagan — vaqtinchalik tasodifiy qiymat ishlatiladi", name)
    return secrets.token_urlsafe(nbytes)


class Settings:
    SECRET_KEY = _secret("SECRET_KEY", 32)
    # SMS: "test" — kod ekranda va konsolda ko'rinadi. Haqiqiy provayder ulansa "live".
    SMS_MODE = os.getenv("SMS_MODE", "test")
    TEST_SMS_CODE = os.getenv("TEST_SMS_CODE", "1111")
    # To'lov: "test" — Click/Payme sahifasi imitatsiya qilinadi.
    PAYMENT_MODE = os.getenv("PAYMENT_MODE", "test")
    CLICK_SERVICE_ID = os.getenv("CLICK_SERVICE_ID", "")
    CLICK_MERCHANT_ID = os.getenv("CLICK_MERCHANT_ID", "")
    CLICK_SECRET_KEY = os.getenv("CLICK_SECRET_KEY", "")
    PAYME_MERCHANT_ID = os.getenv("PAYME_MERCHANT_ID", "")
    PAYME_KEY = os.getenv("PAYME_KEY", "")
    # Card Pay: kartaga to'g'ridan-to'g'ri o'tkazma (Click/Payme ishlamay qolganda ham)
    CARDPAY_API_KEY = os.getenv("CARDPAY_API_KEY", "").strip()
    CARDPAY_URL = os.getenv("CARDPAY_URL", "").strip() or "https://cardpay.cyberrs.uz"
    SMS_TOKEN = os.getenv("SMS_TOKEN", "")
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_BOT_NAME = os.getenv("TELEGRAM_BOT_NAME", "azimasalon_bot")
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = _secret("ADMIN_PASSWORD", 12)
    ADMIN_PASSWORD_SET = bool(os.getenv("ADMIN_PASSWORD", "").strip())
    PUBLIC_URL = os.getenv("PUBLIC_URL", "https://azima.uz/")
    # Faqat dasturchi kompyuterida: birinchi mijoz/salon/do'kon hisobiga ma'lum login-parol qo'yadi
    DEMO_LOGINS = os.getenv("DEMO_LOGINS", "0") == "1"
    TRIAL_DAYS = 7
    SITE_NAME = "Azima"


settings = Settings()
