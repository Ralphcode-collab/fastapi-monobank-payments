"""Mocked invoice creation flow — no live Monobank required."""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault("MONOBANK_TOKEN", "test_token_xxxxxxxxxx")
os.environ.setdefault("MONOBANK_WEBHOOK_URL", "https://example.com/wh")
os.environ.setdefault("MONOBANK_REDIRECT_URL", "https://example.com/r")
os.environ.setdefault("DATABASE_URL", "postgresql://t:t@localhost/t")

import httpx
import pytest
import respx

from app.monobank import MonobankClient, MonobankError


@respx.mock
def test_create_invoice_success():
    respx.post("https://api.monobank.ua/api/merchant/invoice/create").mock(
        return_value=httpx.Response(
            200,
            json={
                "invoiceId": "p_abc123",
                "pageUrl": "https://pay.monobank.ua/p_abc123",
            },
        )
    )

    client = MonobankClient(token="test")
    invoice = asyncio.run(
        client.create_invoice(
            amount_kop=19900,
            reference="order_42",
            destination="Test order",
        )
    )
    assert invoice.invoice_id == "p_abc123"
    assert "pay.monobank.ua" in invoice.invoice_url


@respx.mock
def test_create_invoice_propagates_api_error():
    respx.post("https://api.monobank.ua/api/merchant/invoice/create").mock(
        return_value=httpx.Response(403, text='{"errCode":"FORBIDDEN"}')
    )
    client = MonobankClient(token="test")
    with pytest.raises(MonobankError):
        asyncio.run(
            client.create_invoice(
                amount_kop=19900, reference="x", destination="y"
            )
        )


def test_create_invoice_validates_amount():
    client = MonobankClient(token="test")
    with pytest.raises(ValueError):
        asyncio.run(client.create_invoice(amount_kop=0, reference="x", destination="y"))
