"""Visitor notes: validation and an in-memory rate limit.

Stored fields are the message, timestamp, language, an optional coarse page
tag, and — only when the request has a logged-in session — that account's
email copied from the user record. IP addresses are used for the rate limit
in process memory and are never written down. An address sent in the request
body is never stored.
"""

from __future__ import annotations

import secrets
from typing import Any

import credits as billing
from slips import VisitorLimiter

MAX_LEN = 500
PAGE_TAGS = frozenset({"home", "reading", "pricing", "faq"})
# A few notes per IP in a short window; hits vanish on restart.
BY_IP = VisitorLimiter(limit=3, window=600)


def new_id() -> str:
    return "fb_" + secrets.token_urlsafe(8)


def honeypot_filled(body: dict[str, Any]) -> bool:
    # "website"/"company"/"url" catch naive bots. The public form uses
    # moon_hp instead — browsers often autofill a field named website.
    for key in ("moon_hp", "website", "company", "url"):
        if str(body.get(key) or "").strip():
            return True
    return False


def normalize(body: dict[str, Any]) -> dict[str, str]:
    message = str(body.get("message") or "").strip()
    if not message:
        lang = _lang(body)
        raise billing.PaymentError(
            "Please write a short message first." if lang == "en" else "พิมพ์ข้อความก่อนส่งนะ",
            400,
            "empty",
        )
    if len(message) > MAX_LEN:
        message = message[:MAX_LEN]
    page = str(body.get("page") or "").strip().lower()
    if page not in PAGE_TAGS:
        page = "home"
    return {"message": message, "lang": _lang(body), "page": page}


def _lang(body: dict[str, Any]) -> str:
    return "en" if str(body.get("lang") or "").lower().startswith("en") else "th"


def account_email(user: dict[str, Any] | None) -> str | None:
    """The email already stored on this account. Never a value from the request body."""
    if not user:
        return None
    for raw in (user.get("email"), user.get("username")):
        text = str(raw or "").strip().lower()
        if text and "@" in text and " " not in text and len(text) <= 200:
            return text
    return None


def public_item(item: dict[str, Any]) -> dict[str, Any]:
    """Fields the owner should see. No IP, no account id, no client-supplied address.

    senderEmail is null for a note with no logged-in account email (anonymous
    notes, and notes saved before this field existed).
    """
    email = str(item.get("senderEmail") or "").strip()
    return {
        "id": item["id"],
        "message": item["message"],
        "lang": item.get("lang") or "th",
        "page": item.get("page") or "home",
        "createdAt": item.get("createdAt"),
        "senderEmail": email or None,
    }
