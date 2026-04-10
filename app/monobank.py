"""Async client for the Monobank Acquiring API.

Two responsibilities:
  1. Create invoices and return the hosted payment page URL.
  2. Fetch and cache the merchant public key, then verify webhook signatures.

Why ECDSA: Monobank signs every webhook body with its private key, and we
verify with the merchant public key fetched from the API. This is the only
way to trust the body — anyone can forge a POST to your /webhook URL.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import time
from dataclasses import dataclass

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from .config import settings

API_BASE = "https://api.monobank.ua"
log = logging.getLogger(__name__)


@dataclass
class CreatedInvoice:
    invoice_id: str
    invoice_url: str


class MonobankError(RuntimeError):
    pass


class MonobankClient:
    def __init__(self, token: str | None = None, *, timeout_sec: float = 15.0) -> None:
        self._token = token or settings.monobank_token
        self._http = httpx.AsyncClient(
            base_url=API_BASE,
            timeout=httpx.Timeout(timeout_sec),
            headers={"X-Token": self._token},
        )
        self._pubkey_pem: bytes | None = None
        self._pubkey_fetched_at: float = 0.0
        self._pubkey_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def create_invoice(
        self,
        *,
        amount_kop: int,
        reference: str,
        destination: str,
        webhook_url: str | None = None,
        redirect_url: str | None = None,
        validity_sec: int = 3600,
    ) -> CreatedInvoice:
        if amount_kop < 1:
            raise ValueError("amount_kop must be positive")
        body: dict[str, object] = {
            "amount": amount_kop,
            "ccy": 980,  # UAH per ISO 4217
            "merchantPaymInfo": {
                "reference": reference,
                "destination": destination,
            },
            "redirectUrl": redirect_url or settings.monobank_redirect_url,
            "webHookUrl": webhook_url or settings.monobank_webhook_url,
            "validity": validity_sec,
        }
        try:
            r = await self._http.post("/api/merchant/invoice/create", json=body)
        except httpx.HTTPError as exc:
            raise MonobankError(f"network error: {exc}") from exc
        if r.status_code != 200:
            raise MonobankError(f"create_invoice {r.status_code}: {r.text[:300]}")
        payload = r.json()
        return CreatedInvoice(
            invoice_id=payload["invoiceId"],
            invoice_url=payload["pageUrl"],
        )

    async def _fetch_pubkey(self) -> bytes:
        r = await self._http.get("/api/merchant/pubkey")
        if r.status_code != 200:
            raise MonobankError(f"pubkey fetch failed: {r.status_code}")
        pubkey_b64 = r.json()["key"]
        return base64.b64decode(pubkey_b64)

    async def _get_pubkey_pem(self) -> bytes:
        async with self._pubkey_lock:
            now = time.monotonic()
            if (
                self._pubkey_pem is not None
                and (now - self._pubkey_fetched_at) < settings.monobank_pubkey_ttl_sec
            ):
                return self._pubkey_pem
            self._pubkey_pem = await self._fetch_pubkey()
            self._pubkey_fetched_at = now
            log.info("Refreshed Monobank merchant pubkey")
            return self._pubkey_pem

    async def verify_signature(self, *, body: bytes, x_sign_b64: str) -> bool:
        """Returns True if signature is valid, False otherwise. Never raises
        on cryptographic mismatch — only on completely malformed input."""
        if not x_sign_b64:
            return False
        try:
            sig = base64.b64decode(x_sign_b64)
        except Exception:
            return False
        try:
            pem = await self._get_pubkey_pem()
            pubkey = serialization.load_pem_public_key(pem)
        except Exception as exc:
            log.exception("Failed to load Monobank pubkey: %s", exc)
            return False
        if not isinstance(pubkey, ec.EllipticCurvePublicKey):
            log.error("Pubkey is not EC: got %s", type(pubkey).__name__)
            return False
        try:
            pubkey.verify(sig, body, ec.ECDSA(hashes.SHA256()))
            return True
        except InvalidSignature:
            return False
        except Exception as exc:
            log.exception("Signature verification crashed: %s", exc)
            return False

    @staticmethod
    def hash_body(body: bytes) -> str:
        """Useful for debugging mismatched signatures — log the hash, never the body."""
        return hashlib.sha256(body).hexdigest()
