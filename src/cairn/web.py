import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

import cairn
from cairn.activities import router as activities_router
from cairn.assets import router as assets_router
from cairn.auth import LoginRequired
from cairn.auth import router as auth_router
from cairn.basis import router as basis_router
from cairn.complaints import router as complaints_router
from cairn.dashboard import router as dashboard_router
from cairn.db import get_engine
from cairn.imports import router as imports_router
from cairn.intake import router as intake_router
from cairn.logs import configure_logging
from cairn.oidc import router as oidc_router
from cairn.publication import router as publication_router
from cairn.regime_policy import router as regime_policy_router
from cairn.registers import router as registers_router
from cairn.settings import get_settings
from cairn.setup import router as setup_router
from cairn.users import router as users_router
from cairn.vocabularies import router as vocabularies_router

STATIC_DIR = Path(__file__).parent / "static"
GOVUK_ASSETS_DIR = STATIC_DIR / "govuk" / "assets"


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_format == "json")
    if settings.auth_mode not in ("dev", "oidc"):
        raise RuntimeError(f"Unknown AUTH_MODE: {settings.auth_mode!r}")
    if settings.auth_mode != "dev" and settings.session_secret == "dev-secret-change-me":
        raise RuntimeError("SESSION_SECRET must be set when AUTH_MODE is not 'dev'")
    if settings.auth_mode == "oidc":
        missing = [
            name
            for name, value in (
                ("OIDC_ISSUER", settings.oidc_issuer),
                ("OIDC_CLIENT_ID", settings.oidc_client_id),
                ("OIDC_CLIENT_SECRET", settings.oidc_client_secret),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(f"AUTH_MODE=oidc requires: {', '.join(missing)}")
    app = FastAPI()

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="cairn_session",
        same_site="lax",
        https_only=settings.auth_mode == "oidc",
        # The cookie is re-issued on every response, so max_age rolls with
        # activity — this is the idle timeout. The absolute lifetime is the
        # auth_at check in cairn.auth.current_user.
        max_age=settings.session_idle_seconds,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, exc: LoginRequired):
        if request.headers.get("HX-Request") == "true":
            return Response(status_code=401)
        return RedirectResponse("/login", status_code=302)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    # The IAR router below owns "/assets" for its own routes (register, detail, etc);
    # it must be included before this mount so its exact-path routes are matched first.
    # Static GOVUK asset requests (e.g. /assets/images/...) are two-plus segments deep
    # and fall through to the mount untouched.
    app.include_router(assets_router)
    app.mount("/assets", StaticFiles(directory=str(GOVUK_ASSETS_DIR)), name="govuk-assets")

    @app.get("/healthz")
    def healthz():
        # App up + DB reachable (NFRs §6). Only the exception class is logged —
        # SQLAlchemy error text can carry connection-string details.
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            logging.getLogger("cairn.health").error(
                "healthz database check failed: %s", type(exc).__name__
            )
            return JSONResponse(
                {"status": "degraded", "database": "unreachable", "version": cairn.__version__},
                status_code=503,
            )
        return {"status": "ok", "database": "ok", "version": cairn.__version__}

    app.include_router(auth_router)
    app.include_router(oidc_router)
    app.include_router(setup_router)
    app.include_router(dashboard_router)
    app.include_router(vocabularies_router)
    app.include_router(regime_policy_router)
    app.include_router(basis_router)
    app.include_router(registers_router)
    app.include_router(activities_router)
    app.include_router(imports_router)
    app.include_router(intake_router)
    app.include_router(users_router)
    app.include_router(complaints_router)
    app.include_router(publication_router)

    return app


app = create_app()
