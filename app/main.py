from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from .config import settings
from .db import init_db, insert_payment
from .monobank import MonobankClient, MonobankError
from .webhooks import handle_webhook, parse_webhook

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("monobank-pay")

monobank = MonobankClient()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    log.info("DB initialised, Monobank client ready")
    yield
    await monobank.aclose()


app = FastAPI(title="fastapi-monobank-payments", lifespan=lifespan)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


class CreateInvoiceRequest(BaseModel):
    reference: str = Field(..., min_length=1, max_length=128)
    amount_uah: int = Field(..., ge=1, le=500_000)
    destination: str = Field(default="Order payment", max_length=160)
    redirect_url: str | None = None


class CreateInvoiceResponse(BaseModel):
    invoice_id: str
    invoice_url: str
    amount_kop: int


@app.post("/invoice", response_model=CreateInvoiceResponse)
async def create_invoice(payload: CreateInvoiceRequest) -> CreateInvoiceResponse:
    amount_kop = payload.amount_uah * 100
    try:
        created = await monobank.create_invoice(
            amount_kop=amount_kop,
            reference=payload.reference,
            destination=payload.destination,
            redirect_url=payload.redirect_url,
        )
    except MonobankError as exc:
        log.warning("Monobank rejected invoice for %s: %s", payload.reference, exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    insert_payment(
        reference=payload.reference,
        invoice_id=created.invoice_id,
        expected_amount_kop=amount_kop,
    )
    log.info("Invoice created: ref=%s invoice=%s", payload.reference, created.invoice_id)
    return CreateInvoiceResponse(
        invoice_id=created.invoice_id,
        invoice_url=created.invoice_url,
        amount_kop=amount_kop,
    )


@app.post("/webhook/monobank")
async def webhook(request: Request) -> dict[str, bool]:
    body = await request.body()
    sig = request.headers.get("X-Sign", "")
    if not await monobank.verify_signature(body=body, x_sign_b64=sig):
        log.warning("Invalid webhook signature, body_sha256=%s",
                    monobank.hash_body(body))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid signature")

    payload = parse_webhook(await request.json())
    result = handle_webhook(payload)

    if result["fulfil"]:
        log.info("Payment confirmed for reference=%s", result["reference"])
        # TODO: dispatch to your fulfilment pipeline (deliver goods, send email, etc.)

    return {"ok": True}
