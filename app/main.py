import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.routing import Match, Route
from fastapi.responses import JSONResponse

from app.clock import Clock, ControllableClock
from app.db import open_pool, run_migrations
from app.delivery import router as delivery_router
from app.mercadopago import MercadoPago
from app.routes import router, test_router
from app.settings import Settings
from app.webhooks import router as webhook_router

# (method, path) pairs reachable without the API key.
PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("POST", "/webhooks/mercadopago"),  # signature-checked instead
}

# Route templates the reduced assistant key may call. The check runs as a dependency, after the
# server has routed the request, and compares the matched route's template, never the raw path.
ASSISTANT_ROUTES = {
    ("GET", "/availability"),
    ("POST", "/reservations"),
}
ASSISTANT_PREFIX = "/customers/{phone}/"


def restrict_assistant(request: Request) -> None:
    if not getattr(request.state, "assistant_key", False):
        return
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    allowed = template is not None and (
        (request.method, template) in ASSISTANT_ROUTES or template.startswith(ASSISTANT_PREFIX)
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="forbidden_for_assistant_key")


def _is_plain_starlette_route(app: FastAPI, request: Request) -> bool:
    """True for the built-in docs routes, which carry no dependencies."""
    return any(
        type(route) is Route and route.matches(request.scope)[0] is Match.FULL
        for route in app.router.routes
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = open_pool(settings.database_url)
        try:
            run_migrations(pool, settings.migrations_dir)
            app.state.pool = pool
            yield
        finally:
            pool.close()
            app.state.mp.close()

    app = FastAPI(
        title="WhatsApp booking API", lifespan=lifespan, dependencies=[Depends(restrict_assistant)]
    )
    app.state.settings = settings
    app.state.mp = MercadoPago(
        settings.mp_api_base, settings.mp_access_token, settings.mp_timeout_seconds
    )
    app.state.clock = ControllableClock() if settings.app_env == "test" else Clock()

    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if (request.method, request.url.path) not in PUBLIC_ROUTES:
            sent = request.headers.get("x-api-key", "").encode()
            if not secrets.compare_digest(sent, settings.api_key.encode()):
                is_assistant = bool(settings.assistant_api_key) and secrets.compare_digest(
                    sent, settings.assistant_api_key.encode()
                )
                if not is_assistant:
                    return JSONResponse({"detail": "invalid_api_key"}, status_code=401)
                if _is_plain_starlette_route(app, request):
                    return JSONResponse(
                        {"detail": "forbidden_for_assistant_key"}, status_code=403
                    )
                request.state.assistant_key = True
        return await call_next(request)

    @app.get("/health")
    def health(request: Request):
        try:
            with request.app.state.pool.connection(timeout=2) as conn:
                conn.execute("select 1")
        except Exception:
            return JSONResponse({"status": "degraded", "database": "down"}, status_code=503)
        return {"status": "ok", "database": "up"}

    app.include_router(router)
    app.include_router(webhook_router)
    app.include_router(delivery_router)
    if settings.app_env == "test":
        app.include_router(test_router)
    return app
