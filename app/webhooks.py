import logging

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app import payments
from app.mercadopago import ProviderError, verify_signature

log = logging.getLogger("app.webhooks")
router = APIRouter()


def _process(app, payment_id: str) -> str:
    payment = app.state.mp.get_payment(payment_id)  # never trust the notification body
    with app.state.pool.connection() as conn:
        return payments.apply(conn, app.state.settings, app.state.clock.now(), payment)


@router.post("/webhooks/mercadopago")
async def mercadopago_webhook(request: Request):
    settings = request.app.state.settings
    query = request.query_params
    data_id = query.get("data.id") or query.get("id")

    if settings.mp_webhook_secret:
        valid = verify_signature(
            settings.mp_webhook_secret,
            request.headers.get("x-signature"),
            request.headers.get("x-request-id"),
            query.get("data.id"),
        )
        if not valid:
            return JSONResponse({"detail": "invalid_signature"}, status_code=401)
    else:
        log.warning("MP_WEBHOOK_SECRET is not set: accepting an unsigned webhook (non-prod only)")

    topic = query.get("type") or query.get("topic")
    if topic is None:
        try:
            body = await request.json()
            topic = body.get("type") or body.get("topic") if isinstance(body, dict) else None
        except ValueError:
            topic = None
    if topic != "payment" or not data_id:
        return {"status": "ignored"}

    try:
        outcome = await run_in_threadpool(_process, request.app, data_id)
    except ProviderError:
        log.exception("MercadoPago lookup failed for payment %s", data_id)
        return JSONResponse({"detail": "payment_provider_unavailable"}, status_code=503)
    except Exception:
        log.exception("webhook processing failed for payment %s", data_id)
        return JSONResponse({"detail": "processing_failed"}, status_code=500)
    return {"status": outcome}
