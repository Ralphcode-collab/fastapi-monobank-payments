"""Webhook payload parsing and idempotent confirmation.

Status values per Monobank docs:
    created, processing, hold, success, failure, reversed, expired
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from .db import get_payment_by_invoice, update_payment_status

log = logging.getLogger(__name__)


class WebhookPayload(BaseModel):
    invoice_id: str = Field(alias="invoiceId")
    status: str
    amount: int = 0
    ccy: int = 980
    reference: str | None = Field(default=None, alias="reference")

    model_config = {"populate_by_name": True, "extra": "ignore"}


def parse_webhook(body_json: dict[str, Any]) -> WebhookPayload:
    return WebhookPayload.model_validate(body_json)


def handle_webhook(payload: WebhookPayload) -> dict[str, Any]:
    """Update DB based on webhook status. Returns a small dict useful for
    further dispatch (e.g. notify the user that their order is paid)."""
    existing = get_payment_by_invoice(payload.invoice_id)
    if existing is None:
        log.warning("Webhook for unknown invoice %s — possible replay or wrong env",
                    payload.invoice_id)
        return {"recognised": False, "fulfil": False, "reference": None}

    if payload.status == "success" and payload.amount < existing.expected_amount_kop:
        log.error(
            "Underpayment detected: invoice=%s expected=%d got=%d",
            payload.invoice_id, existing.expected_amount_kop, payload.amount,
        )
        update_payment_status(
            payload.invoice_id, status="failure", paid_amount_kop=payload.amount
        )
        return {"recognised": True, "fulfil": False, "reference": existing.reference}

    first_time_success = update_payment_status(
        payload.invoice_id,
        status=payload.status,
        paid_amount_kop=payload.amount if payload.status == "success" else None,
    )
    return {
        "recognised": True,
        "fulfil": first_time_success,
        "reference": existing.reference,
    }
