import logging, os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from .db import Base, engine
from .config import settings
from .web import LoginRequired, Forbidden, templates
from .routers import public, client, salon, seller, admin, telegram, chat, pay as pay_api
from . import cardpay, live, tg

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(_app):
    tg.start()
    live.start()
    cardpay.start()
    yield
    cardpay.stop()


app = FastAPI(title="Azima", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY, max_age=60 * 60 * 24 * 30, same_site="lax")

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(os.path.join(STATIC, "uploads"), exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

Base.metadata.create_all(engine)
from .services import add_missing_columns  # noqa: E402
add_missing_columns(engine)


from .db import SessionLocal  # noqa: E402
from . import services as _sv  # noqa: E402
with SessionLocal() as _db:
    _sv.single_master_migrate(_db)  # salonchi — bitta odam
    _sv.ensure_admin(_db)
    _sv.ensure_shops(_db)
    _sv.fill_old_fees(_db)
    _sv.ensure_free_salons(_db)
    if settings.DEMO_LOGINS:
        _sv.ensure_demo_logins(_db)

for r in (pay_api, public, client, salon, seller, admin, telegram, chat, live):
    app.include_router(r.router)


@app.exception_handler(LoginRequired)
async def _login(request: Request, exc: LoginRequired):
    if request.method == "GET" and request.url.path in ("/kosmetolog", "/app/kosmetolog"):
        c = request.query_params.get("c", "")
        request.session["next"] = request.url.path + (f"?c={c}" if c.isdigit() else "")
    return RedirectResponse("/admin" if request.url.path.startswith("/admin") else "/kirish", status_code=303)


@app.exception_handler(Forbidden)
async def _forbidden(request: Request, exc: Forbidden):
    return RedirectResponse(exc.home, status_code=303)


@app.exception_handler(404)
async def _404(request: Request, exc):
    return templates.TemplateResponse(request, "public/404.html", {"user": None, "nav": [], "tabs": [],
                                                                   "flashes": [], "unread": 0}, status_code=404)
