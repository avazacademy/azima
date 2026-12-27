"""Telegram bot: Mini App ma'lumotini tekshirish, xabar yuborish va yozilish eslatmalari."""
import hashlib, hmac, json, logging, os, queue, threading, time
from datetime import datetime, timedelta
from urllib.parse import parse_qsl
import httpx
from sqlalchemy import event, select
from .config import settings
from .db import SessionLocal

log = logging.getLogger("azima.tg")
logging.getLogger("httpx").setLevel(logging.WARNING)  # INFO darajasi URL bilan birga tokenni ham yozadi

_outbox: queue.Queue = queue.Queue()


def verify(raw: str, max_age: int) -> dict | None:
    """Telegram imzosini tekshiradi (initData va requestContact javobi bir xil imzolanadi)."""
    if not settings.TELEGRAM_BOT_TOKEN or not raw:
        return None
    data = dict(parse_qsl(raw, keep_blank_values=True))
    got = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", settings.TELEGRAM_BOT_TOKEN.encode(), hashlib.sha256).digest()
    want = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want.encode(), got.encode()):
        return None
    try:
        if time.time() - int(data["auth_date"]) > max_age:
            return None
        for k in ("user", "contact"):
            if k in data:
                data[k] = json.loads(data[k])
    except (KeyError, ValueError):
        return None
    return data


def _sign(what: str) -> str:
    return hmac.new(settings.TELEGRAM_BOT_TOKEN.encode(), what.encode(), hashlib.sha256).hexdigest()


def webhook_secret() -> str:
    return _sign("azima-webhook")


def _code(kind: str, uid: int, seconds: int) -> str:
    body = f"{uid}-{int(time.time()) + seconds}"
    return f"{body}-{_sign(kind + ':' + body)[:32]}"


def _read_code(kind: str, code: str) -> int | None:
    body, _, sig = code.rpartition("-")
    if not body or not hmac.compare_digest(_sign(kind + ":" + body)[:32].encode(), sig.encode()):
        return None
    uid, exp = body.split("-")
    return int(uid) if int(exp) > time.time() else None


def admin_code(uid: int) -> str:
    """t.me/bot?start=... uchun 15 daqiqalik kod: admin xabar oladigan chatini ulaydi."""
    return _code("azima-admin", uid, 900)


def read_admin_code(code: str) -> int | None:
    return _read_code("azima-admin", code)


def link_url(u) -> str:
    """Saytdagi «Telegramni ulash» havolasi (bir kunlik). Kerak bo'lmasa bo'sh."""
    if not settings.TELEGRAM_BOT_TOKEN or u.telegram_id or u.role == "admin":
        return ""
    return f"https://t.me/{settings.TELEGRAM_BOT_NAME}?start=ula_{_code('azima-ula', u.id, 86400)}"


def read_link_code(code: str) -> int | None:
    return _read_code("azima-ula", code)


def set_webhook() -> str:
    """Serverda bir marta: bot xabarlari saytga kelsin. Kompyuterdagi nusxadan chaqirilmasin."""
    with httpx.Client(timeout=20, transport=httpx.HTTPTransport(local_address="0.0.0.0", retries=3)) as c:
        r = c.post(f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/setWebhook", json={
            "url": settings.PUBLIC_URL.rstrip("/") + "/tg/webhook", "secret_token": webhook_secret(),
            "allowed_updates": ["message"]})
    return r.text


def queue_message(db, chat_id: int, text: str, button: tuple | dict | None = None, msg_id: int | None = None, photo: str = ""):
    """Xabar faqat tranzaksiya saqlangach ketadi. button: (matn, havola) yoki tayyor reply_markup; msg_id: holati yoziladigan AdminMessage."""
    if settings.TELEGRAM_BOT_TOKEN:
        db.info.setdefault("tg", []).append((chat_id, text, button, msg_id, photo))


@event.listens_for(SessionLocal, "after_commit")
def _flush(session):
    for item in session.info.pop("tg", []):
        _outbox.put(item)


@event.listens_for(SessionLocal, "after_rollback")
def _drop(session):
    session.info.pop("tg", None)


def _markup(button: tuple | dict | None) -> dict:
    if isinstance(button, dict):
        return button
    key = {"text": button[0], "url": button[1]} if button else {"text": "AZIMA'ni ochish", "web_app": {"url": settings.PUBLIC_URL}}
    return {"inline_keyboard": [[key]]}


_photo_ids: dict[str, str] = {}  # rasm Telegramga bir marta yuklanadi, keyin shu kod bilan yuboriladi


def _post(client: httpx.Client, chat_id: int, text: str, button, photo: str):
    api = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/"
    if not photo:
        return client.post(api + "sendMessage", json={"chat_id": chat_id, "text": text[:4000], "reply_markup": _markup(button)})
    data = {"chat_id": chat_id, "caption": text[:1000], "reply_markup": json.dumps(_markup(button))}
    if photo in _photo_ids:
        return client.post(api + "sendPhoto", data={**data, "photo": _photo_ids[photo]})
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), photo.lstrip("/")), "rb") as f:
        r = client.post(api + "sendPhoto", data=data, files={"photo": (os.path.basename(photo), f)}, timeout=60)
    if r.status_code == 200:
        _photo_ids[photo] = r.json()["result"]["photo"][-1]["file_id"]
    return r


def _send(client: httpx.Client, chat_id: int, text: str, button: tuple | dict | None = None, photo: str = "") -> bool:
    for attempt in range(4):
        try:
            r = _post(client, chat_id, text, button, photo)
        except OSError as e:  # rasm fayli yo'q
            log.warning("Xabar rasmi ochilmadi: %s", type(e).__name__)
            photo = ""
            continue
        except httpx.HTTPError as e:
            log.warning("Telegram ulanmadi (%s), %s-urinish", type(e).__name__, attempt + 1)
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            return True
        if r.status_code == 429:
            time.sleep(r.json().get("parameters", {}).get("retry_after", 3))
        elif r.status_code >= 500:
            time.sleep(2 * (attempt + 1))
        elif photo and r.status_code in (400, 413):  # rasm yaramasa matnning o'zi ketsin
            log.warning("Telegram rasmni qabul qilmadi: %s", r.text[:200])
            _photo_ids.pop(photo, None)
            photo = ""
        else:  # 403 — foydalanuvchi botni to'xtatgan
            log.warning("Telegram xabarni qabul qilmadi: %s", r.status_code)
            return False
    log.error("Telegram xabari yuborilmadi")
    return False


def _mark(msg_id: int, ok: bool):
    from . import live, models as m, services as sv
    with SessionLocal() as db:
        msg = db.get(m.AdminMessage, msg_id)
        if msg:
            msg.tg_status = "sent" if ok else "fail"
            live.poke(db, *sv.admin_ids(db))
            db.commit()


def _sender():
    with httpx.Client(timeout=15, transport=httpx.HTTPTransport(local_address="0.0.0.0")) as client:
        while True:
            chat_id, text, button, msg_id, photo = _outbox.get()
            try:
                ok = _send(client, chat_id, text, button, photo)
                if msg_id:
                    _mark(msg_id, ok)
            except Exception as e:
                log.error("Telegram yuborishda xato: %s", type(e).__name__)
            time.sleep(0.05)  # Telegram cheklovi: soniyasiga ~30 ta xabar


def send_reminders(db, now: datetime) -> int:
    """Tasdiqlangan yozilishdan 2 soat oldin mijozga eslatma."""
    from . import models as m, services as sv
    until, n = now + timedelta(hours=2), 0
    rows = db.scalars(select(m.Booking).where(
        m.Booking.status == "confirmed", m.Booking.reminded == False, m.Booking.client_id.is_not(None),  # noqa: E712
        m.Booking.day.in_([now.date(), until.date()]), m.Booking.created_at < now - timedelta(minutes=30))).all()
    for b in rows:
        if now < datetime.combine(b.day, b.start) <= until:
            b.reminded = True
            if b.client.notify_reminders:
                sv.notify(db, b.client_id, f"Eslatma: {sv.dayname(b.day)} soat {sv.hm(b.start)} da "
                                           f"{b.salon.name} salonida yozilishingiz bor — {b.service.name}")
                n += 1
    db.commit()
    return n


def _reminder_loop():
    from . import services
    while True:
        try:
            with SessionLocal() as db:
                send_reminders(db, datetime.now())
                services.charge_monthly(db)
        except Exception:
            log.exception("Eslatmalarda xato")
        try:
            with SessionLocal() as db:
                services.run_giveaways(db)
        except Exception:
            log.exception("Sovg'a o'yinida xato")
        time.sleep(120)


def start():
    if settings.TELEGRAM_BOT_TOKEN:
        threading.Thread(target=_sender, daemon=True).start()
        threading.Thread(target=_reminder_loop, daemon=True).start()
