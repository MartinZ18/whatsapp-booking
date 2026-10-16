import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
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

    app = FastAPI(title="WhatsApp booking API", lifespan=lifespan)
    app.state.settings = settings
    app.state.mp = MercadoPago(
        settings.mp_api_base, settings.mp_access_token, settings.mp_timeout_seconds
    )
    app.state.clock = ControllableClock() if settings.app_env == "test" else Clock()

    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if (request.method, request.url.path) not in PUBLIC_ROUTES:
            sent = request.headers.get("x-api-key", "")
            if not secrets.compare_digest(sent.encode(), settings.api_key.encode()):
                return JSONResponse({"detail": "invalid_api_key"}, status_code=401)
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
