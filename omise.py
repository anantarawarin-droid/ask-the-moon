"""Omise / Opn Payments PromptPay charges.

Enabled only when OMISE_SECRET_KEY is set. The secret key is sent as HTTP
Basic auth and never logged. Webhook payloads are not trusted: every
charge.complete event is re-fetched from the Omise API before questions
are granted.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

OMISE_API = "https://api.omise.co"
USER_AGENT = "AskTheMoon/1.0 (+https://foolmoon.lol)"
TIMEOUT_SECONDS = 20
CHARGE_ID = re.compile(r"^chrg(_test)?_[0-9a-z]+$")


class OmiseError(Exception):
    def __init__(self, message: str, status: int = 502, code: str = "omise_error"):
        super().__init__(message)
        self.status = status
        self.code = code


def secret_key() -> str | None:
    raw = (os.environ.get("OMISE_SECRET_KEY") or "").strip()
    return raw or None


def enabled() -> bool:
    return secret_key() is not None


def valid_charge_id(charge_id: str | None) -> bool:
    return bool(charge_id) and bool(CHARGE_ID.fullmatch(str(charge_id)))


def _headers(key: str) -> dict[str, str]:
    token = base64.b64encode(f"{key}:".encode("ascii")).decode("ascii")
    return {
        "Authorization": f"Basic {token}",
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }


def omise_request(method: str, path: str, form: dict[str, str] | None = None) -> dict[str, Any]:
    """Call the Omise API. Tests patch this function."""
    key = secret_key()
    if not key:
        raise OmiseError("Omise is not configured.", 503, "omise_disabled")
    url = OMISE_API + path
    data = None
    headers = _headers(key)
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            raw = resp.read()
            payload = json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp else b""
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        message = str(payload.get("message") or payload.get("code") or f"Omise HTTP {exc.code}")
        raise OmiseError(message, 502, "omise_http") from exc
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        raise OmiseError("Could not reach Omise. Please try again.", 502, "omise_network") from exc
    if not isinstance(payload, dict):
        raise OmiseError("Omise returned an unexpected response.", 502, "omise_bad_response")
    if payload.get("object") == "error":
        raise OmiseError(str(payload.get("message") or "Omise rejected the request."), 502, "omise_rejected")
    return payload


def qr_image_url(charge: dict[str, Any]) -> str | None:
    source = charge.get("source") if isinstance(charge.get("source"), dict) else {}
    code = source.get("scannable_code") if isinstance(source.get("scannable_code"), dict) else {}
    image = code.get("image") if isinstance(code.get("image"), dict) else {}
    uri = image.get("download_uri")
    return str(uri) if uri else None


def create_promptpay_charge(amount_thb: int, order_code: str) -> dict[str, Any]:
    """Create a PromptPay charge for an exact THB package price.

    Amount is sent in satang. The order code is stored in metadata so the
    webhook can find the matching order after the charge is verified.
    """
    if isinstance(amount_thb, bool) or not isinstance(amount_thb, int) or amount_thb < 1:
        raise OmiseError("Invalid package amount.", 400, "bad_amount")
    charge = omise_request(
        "POST",
        "/charges",
        {
            "amount": str(amount_thb * 100),
            "currency": "thb",
            "source[type]": "promptpay",
            "description": f"Ask the Moon question package {order_code}",
            "metadata[order_code]": order_code,
        },
    )
    charge_id = str(charge.get("id") or "")
    if not valid_charge_id(charge_id):
        raise OmiseError("Omise did not return a charge id.", 502, "omise_bad_response")
    qr = qr_image_url(charge)
    if not qr:
        raise OmiseError("Omise did not return a PromptPay QR.", 502, "omise_no_qr")
    return charge


def retrieve_charge(charge_id: str) -> dict[str, Any]:
    if not valid_charge_id(charge_id):
        raise OmiseError("Invalid charge id.", 400, "bad_charge")
    charge = omise_request("GET", f"/charges/{urllib.parse.quote(charge_id, safe='')}")
    if str(charge.get("id") or "") != charge_id:
        raise OmiseError("Omise charge id mismatch.", 502, "omise_mismatch")
    return charge


def charge_order_code(charge: dict[str, Any]) -> str:
    meta = charge.get("metadata") if isinstance(charge.get("metadata"), dict) else {}
    return str(meta.get("order_code") or "").strip().upper()


def charge_is_paid(charge: dict[str, Any]) -> bool:
    status = str(charge.get("status") or "")
    paid = charge.get("paid")
    return status == "successful" and paid is True


def charge_amount_thb(charge: dict[str, Any]) -> int | None:
    amount = charge.get("amount")
    currency = str(charge.get("currency") or "").lower()
    if currency != "thb" or isinstance(amount, bool) or not isinstance(amount, int):
        return None
    if amount % 100:
        return None
    return amount // 100
