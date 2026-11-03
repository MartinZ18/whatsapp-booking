import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.routing import compile_path
from fastapi.responses import JSONResponse

from app.clock import Clock, ControllableClock
from app.db import open_pool, run_migrations
from app.delivery import router as delivery_router
from app.errors import DomainError, RateLimited
from app.memory_rate_limiter import MemoryRateLimiter
from app.mercadopago import MercadoPago
from app.phone import normalize_phone
from app.routes import router, test_router
from app.settings import Settings
from app.webhooks import router as webhook_router

# (method, path) pairs reachable without the API key.
PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("POST", "/webhooks/mercadopago"),  # signature-checked instead
}

# Exact (method, route template) pairs the reduced assistant key may call. Matching is on the
# routed APIRoute template, never on the raw path: no prefixes, no HEAD/OPTIONS, no docs, no mounts.
ASSISTANT_ROUTES = {
    ("GET", "/availability"),
    ("POST", "/reservations"),
    ("POST", "/me/messages"),
    ("GET", "/me/reservations"),
    ("GET", "/me/reservations/{reservation_id}"),
    ("POST", "/me/reservations/{reservation_id}/reschedule"),
    ("POST", "/me/reservations/{reservation_id}/cancel"),
    ("POST", "/me/reservations/{reservation_id}/payment-link"),
}
# Allowed routes that act on behalf of a customer: the identity comes only from CUSTOMER_HEADER.
IDENTITY_ROUTES = {pair for pair in ASSISTANT_ROUTES if pair[1].startswith("/me/")} | {
    ("POST", "/reservations")
}
CUSTOMER_HEADER = "x-customer-phone"


_ASSISTANT_PATTERNS = [
    (method, template, compile_path(template)[0]) for method, template in sorted(ASSISTANT_ROUTES)
]


def _allowed_pair(request: Request) -> tuple[str, str] | None:
    """The allow-list entry this exact method and decoded path fully match, else None.

    Compiled from the same templates the routes use, so there is no prefix matching and nothing
    depends on FastAPI's internal route tree: docs, mounts, HEAD, OPTIONS and unknown paths never
    match.
    """
    path = request.scope["path"]
    for method, template, pattern in _ASSISTANT_PATTERNS:
        if request.method == method and pattern.match(path):
            return method, template
    return None


def restrict_assistant(request: Request) -> None:
    """Second line of defence, after routing: the matched route must itself be allowed."""
    if not getattr(request.state, "assistant_key", False):
        return
    route = request.scope.get("route")
    if (request.method, getattr(route, "path", None)) not in ASSISTANT_ROUTES:
        raise HTTPException(status_code=403, detail="forbidden_for_assistant_key")


def _forbidden() -> JSONResponse:
    return JSONResponse({"detail": "forbidden_for_assistant_key"}, status_code=403)


def _assistant_identity(request: Request) -> JSONResponse | None:
    """Set request.state.customer_phone from the fixed header, or return the error response."""
    values = request.headers.getlist(CUSTOMER_HEADER)
    if not values:
        return JSONResponse({"detail": "customer_identity_required"}, status_code=401)
    try:
        if len(values) != 1:
            raise ValueError("more than one identity header")
        request.state.customer_phone = normalize_phone(values[0])
    except ValueError:
        return JSONResponse({"detail": {"reason": "invalid_phone"}}, status_code=422)
    return None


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
    @app.exception_handler(DomainError)
    def domain_error(request: Request, exc: DomainError):
        headers = None
        if isinstance(exc, RateLimited):
            headers = {"Retry-After": str(exc.retry_after_seconds)}
        return JSONResponse({"detail": exc.detail}, status_code=exc.status, headers=headers)

    app.state.settings = settings
    app.state.mp = MercadoPago(
        settings.mp_api_base, settings.mp_access_token, settings.mp_timeout_seconds
    )
    app.state.limiter = MemoryRateLimiter()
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
                pair = _allowed_pair(request)
                if pair is None:
                    return _forbidden()
                request.state.assistant_key = True
                if pair in IDENTITY_ROUTES:
                    failure = _assistant_identity(request)
                    if failure is not None:
                        return failure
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
