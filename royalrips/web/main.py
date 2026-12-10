"""RoyalRips web application."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .. import http, logs, paths
from ..settings import get_int, load_settings
from ..storage import BooksManager, ChaptersManager
from . import auth
from .about import router as about_router
from .books_api import router as books_router
from .chapters_api import router as chapters_router
from .config import WebConfig
from .editor_api import router as editor_router
from .jobs import JobRegistry
from .logs_api import router as logs_router
from .notifications import NotificationStore
from .notifications_api import router as notifications_router
from .scheduler import SchedulerService
from .scheduler_api import router as scheduler_router
from .settings_api import router as settings_router
from .state import AppState
from .version import current_version

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
RESOURCES_DIR = BASE_DIR / "resources"

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def asset_token() -> str:
    try:
        newest = max(p.stat().st_mtime for p in STATIC_DIR.rglob("*") if p.is_file())
    except (OSError, ValueError):
        newest = 0.0
    return f"{current_version()}-{int(newest)}"


templates.env.globals["asset"] = asset_token()
templates.env.globals["version"] = current_version()


def create_app(config: WebConfig | None = None) -> FastAPI:
    config = config or WebConfig()
    paths.ensure_data_dir()
    # Logging helpers read the module-level folder; keep it in step with the
    # configured data directory (ROYALRIPS_DATA_DIR already did this at import,
    # but create_app also accepts an explicit WebConfig).
    paths.LOGS_DIR = config.logs_dir

    books = BooksManager(root=config.books_dir)
    chapters = ChaptersManager(root=config.books_dir)
    notifications = NotificationStore(config.data_dir / "notifications.json")
    jobs = JobRegistry(books, chapters, notifications)
    scheduler = SchedulerService(
        books=books,
        chapters=chapters,
        jobs=jobs,
        notifications=notifications,
        config=config,
    )
    state = AppState(
        config=config,
        books=books,
        chapters=chapters,
        notifications=notifications,
        jobs=jobs,
        scheduler=scheduler,
    )

    settings = load_settings(config.settings_file)
    http.configure(
        get_int(settings, "Window", "delay", 2000),
        max_per_minute=get_int(settings, "Window", "requests_per_minute", 0),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logs.install_excepthook()
        scheduler.start()
        logs.log_web(
            f"RoyalRips {current_version()} started; data={config.data_dir}; "
            f"books={len(books.all_books())}"
        )
        try:
            yield
        finally:
            scheduler.shutdown()

    app = FastAPI(title="RoyalRips", version=current_version(), lifespan=lifespan)
    app.state.royalrips = state
    app.state.web_config = config

    app.add_middleware(
        SessionMiddleware,
        secret_key=config.secret_key,
        session_cookie="royalrips_session",
        https_only=config.cookie_secure,
        same_site="lax",
        max_age=30 * 24 * 60 * 60,
    )

    @app.middleware("http")
    async def _no_store_html(request: Request, call_next):
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-store"
        return response

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    if RESOURCES_DIR.exists():
        app.mount("/resources", StaticFiles(directory=str(RESOURCES_DIR)), name="resources")

    app.include_router(books_router)
    app.include_router(chapters_router)
    app.include_router(editor_router)
    app.include_router(logs_router)
    app.include_router(settings_router)
    app.include_router(about_router)
    app.include_router(scheduler_router)
    app.include_router(notifications_router)

    # -- auth pages ------------------------------------------------------

    @app.get("/setup", response_class=HTMLResponse)
    async def setup_page(request: Request):
        if not config.needs_setup:
            return RedirectResponse("/books", status_code=303)
        return templates.TemplateResponse(request, "setup.html", {"error": None})

    @app.post("/setup", response_class=HTMLResponse)
    async def setup_submit(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
        confirm_password: str = Form(...),
    ):
        if not config.needs_setup:
            return RedirectResponse("/books", status_code=303)
        username = username.strip()
        if not username:
            return templates.TemplateResponse(
                request, "setup.html", {"error": "Username cannot be empty."}, status_code=400
            )
        if len(password) < 8:
            return templates.TemplateResponse(
                request,
                "setup.html",
                {"error": "Password must be at least 8 characters."},
                status_code=400,
            )
        if password != confirm_password:
            return templates.TemplateResponse(
                request, "setup.html", {"error": "Passwords do not match."}, status_code=400
            )
        config.save_auth(username, password)
        request.session["user"] = username
        logs.log_web(f"Initial login created: {username}")
        return RedirectResponse("/books", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if config.needs_setup:
            return RedirectResponse("/setup", status_code=303)
        if request.session.get("user"):
            return RedirectResponse("/books", status_code=303)
        return templates.TemplateResponse(request, "login.html", {"error": None})

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
    ):
        if config.needs_setup:
            return RedirectResponse("/setup", status_code=303)
        ip = auth.client_ip(request)
        if auth.is_locked(ip):
            return templates.TemplateResponse(
                request,
                "login.html",
                {"error": "Too many failed attempts. Try again later."},
                status_code=429,
            )
        if config.check_credentials(username, password):
            auth.clear_failures(ip)
            request.session["user"] = username
            logs.log_web(f"Login: {username}")
            return RedirectResponse("/books", status_code=303)
        auth.record_failure(ip)
        logs.log_web(f"Failed login: {username}")
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password."},
            status_code=401,
        )

    @app.post("/logout")
    async def logout(request: Request, user: str = Depends(auth.require_login)):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # -- pages -----------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def root(user: str = Depends(auth.require_login)):
        return RedirectResponse("/books", status_code=303)

    @app.get("/books", response_class=HTMLResponse)
    async def books_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "books.html", {"active": "books"})

    @app.get("/chapters", response_class=HTMLResponse)
    async def chapters_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "chapters.html", {"active": "chapters"})

    @app.get("/editor", response_class=HTMLResponse)
    async def editor_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "editor.html", {"active": "editor"})

    @app.get("/reader", response_class=HTMLResponse)
    async def reader_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "reader.html", {"active": "reader"})

    @app.get("/logs", response_class=HTMLResponse)
    async def logs_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "logs.html", {"active": "logs"})

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "settings.html", {"active": "settings"})

    @app.get("/about", response_class=HTMLResponse)
    async def about_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "about.html", {"active": "about"})

    @app.get("/scheduler", response_class=HTMLResponse)
    async def scheduler_page(request: Request, user: str = Depends(auth.require_login)):
        return templates.TemplateResponse(request, "scheduler.html", {"active": "scheduler"})

    @app.get("/healthz")
    async def healthz():
        return JSONResponse({"ok": True, "version": current_version()})

    return app
