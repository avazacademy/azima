"""Android va Windows ilovalarining versiyalari: faylni tekshirish va hozirgi versiyani tanlash.

Eng yangi versiya tarqatiladi: repodagi app/static/ilova/ yoki admin yuklagani (uploads/ilova/), qaysi biri yangi bo'lsa.
"""
import hashlib, io, os, re, struct, uuid, zipfile
from datetime import datetime
from functools import lru_cache
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models as m
from .services import UPLOAD_DIR

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = {"android": ("azima.apk", "application/vnd.android.package-archive"), "windows": ("Azima.exe", "application/vnd.microsoft.portable-executable")}
STORE = os.path.join(UPLOAD_DIR, "ilova")
MAX_SIZE = 48 * 1024 * 1024  # nginx cheklovi 50 MB
SIG_MAGIC, SIG_LEN = b"AZIMASIG", 384
# windows/Updater.cs dagi bilan bir xil ochiq kalit; maxfiysi faqat dasturni yig'adigan kompyuterda
with open(os.path.join(HERE, "static", "ilova", "windows-kalit.txt"), encoding="ascii") as _f:
    WIN_KEY = int(_f.read().strip(), 16)


class BadFile(ValueError):
    pass


def _strings(b: bytes) -> list[str]:
    count, _, flags, start = struct.unpack_from("<4I", b, 8)
    out = []
    for i in range(count):
        p = start + struct.unpack_from("<I", b, 28 + 4 * i)[0]
        if flags & 0x100:  # UTF-8: belgilar soni, baytlar soni
            p += 2 if b[p] & 0x80 else 1
            n = b[p]
            p += 1
            if n & 0x80:
                n, p = (n & 0x7F) << 8 | b[p], p + 1
            out.append(b[p:p + n].decode("utf-8", "replace"))
        else:
            n, = struct.unpack_from("<H", b, p)
            out.append(b[p + 2:p + 2 + 2 * n].decode("utf-16-le", "replace"))
    return out


def _manifest(b: bytes) -> dict:
    """AndroidManifest.xml (ikkilik) dagi <manifest> atributlari."""
    p, names = 8, []
    while p < len(b):
        kind, head, size = struct.unpack_from("<HHI", b, p)
        if kind == 1:
            names = _strings(b[p:p + size])
        elif kind == 0x102:
            start, step, count = struct.unpack_from("<3H", b, p + head + 8)
            out = {}
            for i in range(count):
                _, name, raw, _, _, dtype, val = struct.unpack_from("<IIIHBBI", b, p + head + start + step * i)
                out[names[name]] = names[val] if dtype == 3 else val
            return out
        p += size
    return {}


def _apk_cert(b: bytes) -> bytes:
    """APK imzolagan sertifikat (v2/v3 imzo bloki)."""
    eocd = b.rfind(b"PK\x05\x06")
    cd, = struct.unpack_from("<I", b, eocd + 16)
    if b[cd - 16:cd] != b"APK Sig Block 42":
        raise BadFile("APK imzolanmagan. Uni android/yig.sh bilan yig'ing")
    size, = struct.unpack_from("<Q", b, cd - 24)
    p, end, blocks = cd - size, cd - 24, {}
    while p < end:
        n, ident = struct.unpack_from("<QI", b, p)
        blocks[ident] = b[p + 12:p + 8 + n]
        p += 8 + n
    v = blocks.get(0x7109871A) or blocks.get(0xF05368C0) or b""
    p = 12  # imzolovchilar → imzolovchi → imzolangan ma'lumot
    p += 4 + struct.unpack_from("<I", v, p)[0]  # xeshlar
    n, = struct.unpack_from("<I", v, p + 4)  # sertifikatlar → birinchisi
    return v[p + 8:p + 8 + n]


def signed_by_us(b: bytes) -> bool:
    """Windows fayli oxiridagi RSA imzo (windows/yig.sh qo'yadi): PKCS#1 v1.5, SHA-256."""
    if b[-len(SIG_MAGIC):] != SIG_MAGIC:
        return False
    body, sig = b[:-SIG_LEN - len(SIG_MAGIC)], b[-SIG_LEN - len(SIG_MAGIC):-len(SIG_MAGIC)]
    tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(body).digest()
    want = b"\x00\x01" + b"\xff" * (SIG_LEN - len(tail) - 3) + b"\x00" + tail
    return pow(int.from_bytes(sig, "big"), 65537, WIN_KEY).to_bytes(SIG_LEN, "big") == want


def inspect(kind: str, b: bytes) -> tuple[int, str]:
    """(taqqoslanadigan raqam, versiya nomi). Fayl biznikimas yoki buzilgan bo'lsa BadFile."""
    try:
        if kind == "android":
            with zipfile.ZipFile(io.BytesIO(b)) as z:
                if z.testzip():
                    raise BadFile("Fayl buzilgan")
                info = _manifest(z.read("AndroidManifest.xml"))
            if info.get("package") != "uz.azima.app":
                raise BadFile("Bu Azima ilovasi emas")
            return int(info["versionCode"]), str(info["versionName"])
        at = b.rfind(b"\xbd\x04\xef\xfe")  # VS_FIXEDFILEINFO; oldingilari ichidagi WebView2 fayllariniki
        if b[:2] != b"MZ" or at < 0:
            raise BadFile("Bu Windows dasturi emas")
        hi, lo = struct.unpack_from("<II", b, at + 8)
        parts = [hi >> 16, hi & 0xFFFF, lo >> 16]
        return parts[0] * 1_000_000 + parts[1] * 1000 + parts[2], ".".join(map(str, parts if parts[2] else parts[:2]))
    except BadFile:
        raise
    except Exception:
        raise BadFile("Faylni o'qib bo'lmadi. To'g'ri faylni tanlaganingizni tekshiring")


def bundled(kind: str) -> str:
    return os.path.join(HERE, "static", "ilova", KINDS[kind][0])


@lru_cache(maxsize=8)
def _info(kind: str, path: str, _mtime: float) -> dict:
    with open(path, "rb") as f:
        b = f.read()
    code, version = inspect(kind, b)
    return {"code": code, "version": version, "size": len(b), "sha256": hashlib.sha256(b).hexdigest(), "path": path, "notes": ""}


def current(db: Session, kind: str) -> dict:
    path = bundled(kind)
    best = _info(kind, path, os.path.getmtime(path))
    row = db.scalar(select(m.AppRelease).where(m.AppRelease.kind == kind).order_by(m.AppRelease.code.desc()))
    if row and row.code > best["code"]:
        path = os.path.join(STORE, row.file)
        if os.path.exists(path):
            return {**_info(kind, path, os.path.getmtime(path)), "notes": row.notes}
    return best


def add(db: Session, kind: str, b: bytes, notes: str) -> m.AppRelease:
    code, version = inspect(kind, b)
    if kind == "android":
        with open(bundled("android"), "rb") as f:
            if _apk_cert(b) != _apk_cert(f.read()):
                raise BadFile("Imzo kaliti boshqa. Telefonlar bu faylni qabul qilmaydi")
    elif not signed_by_us(b):
        raise BadFile("Dastur imzolanmagan. windows/chiqish papkasidagi Azima.exe ni yuklang")
    now = current(db, kind)
    if code <= now["code"]:
        raise BadFile(f"Bu fayl versiyasi {version}, hozirgisi {now['version']}. Yangi versiya raqami kattaroq bo'lishi kerak")
    os.makedirs(STORE, exist_ok=True)
    name = f"{kind}-{version}-{uuid.uuid4().hex[:8]}{os.path.splitext(KINDS[kind][0])[1]}"
    with open(os.path.join(STORE, name), "wb") as f:
        f.write(b)
    row = m.AppRelease(kind=kind, code=code, version=version, file=name, notes=notes.strip()[:500], created_at=datetime.now())
    db.add(row)
    return row


def remove(db: Session, row: m.AppRelease):
    if re.fullmatch(r"[\w.-]+", row.file) and os.path.exists(os.path.join(STORE, row.file)):
        os.remove(os.path.join(STORE, row.file))
    db.delete(row)
