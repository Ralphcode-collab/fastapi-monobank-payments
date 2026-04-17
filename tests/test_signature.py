"""ECDSA round-trip: generate a key, sign a body, verify via MonobankClient.

This proves the cryptography wiring works without hitting the live Monobank API.
"""

from __future__ import annotations

import asyncio
import base64
import os

os.environ.setdefault("MONOBANK_TOKEN", "test_token_xxxxxxxxxx")
os.environ.setdefault("MONOBANK_WEBHOOK_URL", "https://example.com/wh")
os.environ.setdefault("MONOBANK_REDIRECT_URL", "https://example.com/r")
os.environ.setdefault("DATABASE_URL", "postgresql://t:t@localhost/t")

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.monobank import MonobankClient


def _generate_keypair() -> tuple[bytes, ec.EllipticCurvePrivateKey]:
    sk = ec.generate_private_key(ec.SECP256R1())
    pem = sk.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return pem, sk


def _sign(sk: ec.EllipticCurvePrivateKey, body: bytes) -> str:
    raw = sk.sign(body, ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(raw).decode()


def test_signature_roundtrip_valid():
    pem, sk = _generate_keypair()
    body = b'{"invoiceId":"test","status":"success","amount":19900,"ccy":980}'
    x_sign = _sign(sk, body)

    client = MonobankClient(token="test")
    client._pubkey_pem = pem
    client._pubkey_fetched_at = 1e18  # never expire during this test

    assert asyncio.run(client.verify_signature(body=body, x_sign_b64=x_sign)) is True


def test_signature_rejects_tampered_body():
    pem, sk = _generate_keypair()
    body = b'{"invoiceId":"test","status":"success","amount":19900,"ccy":980}'
    tampered = body.replace(b"19900", b"99999")
    x_sign = _sign(sk, body)

    client = MonobankClient(token="test")
    client._pubkey_pem = pem
    client._pubkey_fetched_at = 1e18

    assert asyncio.run(client.verify_signature(body=tampered, x_sign_b64=x_sign)) is False


def test_signature_rejects_empty():
    pem, _ = _generate_keypair()
    client = MonobankClient(token="test")
    client._pubkey_pem = pem
    client._pubkey_fetched_at = 1e18

    body = b'{"invoiceId":"test"}'
    assert asyncio.run(client.verify_signature(body=body, x_sign_b64="")) is False
    assert asyncio.run(client.verify_signature(body=body, x_sign_b64="!!!not-base64!!!")) is False
