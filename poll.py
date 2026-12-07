"""A short anonymous poll. Not reading history.

Stored fields are only the chosen option, a timestamp, and the SHA-256 of a
random cookie. No IP, account, question, or reading is written down.
The poll hides itself entirely once POLL_CLOSES_AT has passed.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any

# 2026-12-10 16:00 Asia/Bangkok == 2026-12-10 09:00 UTC.
# One close time for the whole poll. Override with POLL_CLOSES_AT (ISO-8601).
POLL_CLOSES_AT = "2026-12-10T09:00:00+00:00"

COOKIE_NAME = "moon_voter"
COOKIE_MAX_AGE = 30 * 24 * 3600
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

QUESTION = {
    "th": "อยากให้ถามจันทร์บันทึกประวัติการดูดวงไหม?",
    "en": "Should we save reading history?",
}
OPTIONS = (
    {"id": "yes", "th": "อยากให้บันทึก", "en": "Save it"},
    {"id": "no", "th": "ไม่ต้องบันทึก", "en": "Don't save"},
)
THANKS = {"th": "ขอบคุณค่ะ", "en": "Thank you"}
OPTION_IDS = frozenset(item["id"] for item in OPTIONS)


def closes_at() -> datetime:
    """The single close instant. Invalid POLL_CLOSES_AT falls back to the constant."""
    raw = (os.environ.get("POLL_CLOSES_AT") or "").strip() or POLL_CLOSES_AT
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.fromisoformat(POLL_CLOSES_AT)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_open(now: datetime | None = None) -> bool:
    """Open until the close instant, then shut. Equal to the close time is closed."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current < closes_at()


def new_voter_token() -> str:
    return secrets.token_urlsafe(24)


def voter_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def valid_hash(value: str) -> bool:
    return isinstance(value, str) and bool(HASH_RE.fullmatch(value))


def read_voter_cookie(header: str | None) -> str | None:
    for part in (header or "").split(";"):
        name, _, value = part.strip().partition("=")
        value = value.strip().strip('"')
        if name == COOKIE_NAME and TOKEN_RE.fullmatch(value):
            return value
    return None


def voter_cookie(token: str, *, secure: bool) -> str:
    """HttpOnly so script cannot read the id. Secure except on localhost (plain HTTP)."""
    flags = "HttpOnly; Secure; SameSite=Lax" if secure else "HttpOnly; SameSite=Lax"
    return f"{COOKIE_NAME}={token}; Path=/; Max-Age={COOKIE_MAX_AGE}; {flags}"


def cookie_secure_for_host(host: str) -> bool:
    return (host or "").split(":")[0].strip().lower() not in LOCAL_HOSTS


def percents(counts: dict[str, int]) -> dict[str, int]:
    """Integer percents that sum to 100. Zeros stay 0 when nobody has voted."""
    ids = [item["id"] for item in OPTIONS]
    cleaned = {key: max(0, int(counts.get(key, 0))) for key in ids}
    total = sum(cleaned.values())
    if total <= 0:
        return {key: 0 for key in ids}
    raw = {key: cleaned[key] * 100 / total for key in ids}
    base = {key: int(raw[key]) for key in ids}
    left = 100 - sum(base.values())
    order = sorted(ids, key=lambda key: (raw[key] - base[key], cleaned[key]), reverse=True)
    for i in range(left):
        base[order[i]] += 1
    return base


def results_payload(counts: dict[str, int] | None) -> dict[str, Any]:
    cleaned = {item["id"]: max(0, int((counts or {}).get(item["id"], 0))) for item in OPTIONS}
    pct = percents(cleaned)
    return {
        "total": sum(cleaned.values()),
        "options": [
            {
                "id": item["id"],
                "count": cleaned[item["id"]],
                "percent": pct[item["id"]],
                "label": {"th": item["th"], "en": item["en"]},
            }
            for item in OPTIONS
        ],
    }


def public_payload(choice: str | None, counts: dict[str, int] | None) -> dict[str, Any]:
    """Customer view. After closing, only `open: false` — no question and no 'closed' copy."""
    if not is_open():
        return {"ok": True, "open": False}
    voted = choice in OPTION_IDS
    out: dict[str, Any] = {
        "ok": True,
        "open": True,
        "question": QUESTION,
        "options": [{"id": item["id"], "label": {"th": item["th"], "en": item["en"]}} for item in OPTIONS],
        "thanks": THANKS,
        "voted": voted,
    }
    if voted:
        out["choice"] = choice
        out["results"] = results_payload(counts)
    return out


def vote_payload(created: bool, option: str, counts: dict[str, int]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ok": created,
        "open": True,
        "voted": True,
        "choice": option,
        "thanks": THANKS,
        "results": results_payload(counts),
    }
    if not created:
        body["code"] = "already_voted"
    return body


def admin_payload(counts: dict[str, int]) -> dict[str, Any]:
    return {
        "ok": True,
        "open": is_open(),
        "closesAt": closes_at().isoformat(timespec="seconds"),
        "question": QUESTION,
        "results": results_payload(counts),
    }
