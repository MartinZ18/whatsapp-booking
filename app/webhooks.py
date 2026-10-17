import logging
import time

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app import payments
from app.mercadopago import is_payment_id, verify_signature
from app.payment_gateway import PaymentProviderError
from app.payment_store import PaymentStore

log = logging.getLogger("app.webhooks")
router = APIRouter()


def _process(app, payment_id: str) -> str:
    payment = app.state.mp.get_payment(payment_id)  # never trust the notification body
    with app.state.pool.connection() as conn:
        return payments.apply(PaymentStore(conn), app.state.settings, app.state.clock.now(), payment)


@router.post("/webhooks/mercadopago")
async def mercadopago_webhook(request: Request):
    settings = request.app.state.settings
    query = request.query_params
    # The one id the signature covers is the one that gets fetched: no `id` fallback.
    data_id = query.get("data.id")

    if settings.mp_webhook_secret:
        valid = verify_signature(
            settings.mp_webhook_secret,
            request.headers.get("x-signature"),
            request.headers.get("x-request-id"),
            data_id,
            tolerance_seconds=settings.mp_webhook_tolerance_seconds,
            now=time.time(),
        )
        if not valid:
            return JSONResponse({"detail": "invalid_signature"}, status_code=401)
    elif settings.app_env == "test":
        log.warning("MP_WEBHOOK_SECRET is not set: accepting an unsigned webhook (APP_ENV=test)")
    else:  # unreachable through Settings; kept so a bypass can never come from here
        return JSONResponse({"detail": "webhook_secret_missing"}, status_code=503)

    topic = query.get("type") or query.get("topic")
    if topic is None:
        try:
            body = await request.json()
            topic = body.get("type") or body.get("topic") if isinstance(body, dict) else None
        except ValueError:
            topic = None
    if topic != "payment" or not data_id:
        return {"status": "ignored"}
    if not is_payment_id(data_id):
        return JSONResponse({"detail": "invalid_payment_id"}, status_code=400)

    try:
        outcome = await run_in_threadpool(_process, request.app, data_id)
    except PaymentProviderError:
        log.exception("MercadoPago lookup failed for payment %s", data_id)
        return JSONResponse({"detail": "payment_provider_unavailable"}, status_code=503)
    except Exception:
        log.exception("webhook processing failed for payment %s", data_id)
        return JSONResponse({"detail": "processing_failed"}, status_code=500)
    return {"status": outcome}
