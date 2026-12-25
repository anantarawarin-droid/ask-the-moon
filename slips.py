"""Automatic payment-slip verification through SlipOK (https://slipok.com).

Enabled only when SLIPOK_BRANCH_ID and SLIPOK_API_KEY are set. The key is
sent as a header and never logged. Slip images are forwarded to SlipOK and
not stored; only a short summary is kept on the order.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

SLIPOK_URL = "https://api.slipok.com/api/line/apikey/"
# SlipOK sits behind Cloudflare, which rejects the default "Python-urllib" agent (403 / error 1010).
USER_AGENT = "AskTheMoon/1.0 (+https://ask-the-moon.onrender.com)"
TIMEOUT_SECONDS = 20
MAX_BYTES = 4 * 1024 * 1024
MAX_ATTEMPTS_PER_ORDER = 5
VISITOR_WINDOW_SECONDS = 600
MAX_UPLOADS_PER_VISITOR_WINDOW = 8

EXTENSIONS = {"image/jpeg": "slip.jpg", "image/png": "slip.png", "image/webp": "slip.webp"}


_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00a0"), None)


def _clean(raw: str) -> str:
    """Trim whitespace, invisible characters, and wrapping quotes/brackets that come with copy-paste."""
    text = (raw or "").translate(_INVISIBLE).strip()
    while len(text) >= 2 and text[0] + text[-1] in ('""', "''", "``", "<>", "[]", "{}", "()"):
        text = text[1:-1].strip()
    return text


def normalize_branch(raw: str) -> str:
    """SlipOK's branch ID is a number (the URL's ``id`` must be an integer; anything else gets
    HTTP 422 code 1000 "กรุณาใส่ข้อมูลให้ถูกต้อง" before the slip is even looked at).
    Accept copy-paste variants such as " 12345 ", "'12345'", "12 345", "Branch ID: 12345",
    or a pasted API URL ending in /12345, as long as there is exactly one number in them."""
    text = _clean(raw)
    if text.isdigit() and text.isascii():
        return text
    compact = re.sub(r"[\s,_-]", "", text)
    if compact.isdigit() and compact.isascii():
        return compact
    runs = re.findall(r"[0-9]+", text)
    if len(runs) == 1:
        return runs[0]
    if "/" in text and runs and re.search(r"/([0-9]+)/?$", text):
        return re.search(r"/([0-9]+)/?$", text).group(1)
    return text


def describe_branch(raw: str) -> str:
    """Shape of the SLIPOK_BRANCH_ID value for logs, without the value itself."""
    text = raw or ""
    kinds = []
    if any(c.isdigit() for c in text):
        kinds.append("digits")
    if any(c.isalpha() for c in text):
        kinds.append("letters")
    if any(c.isspace() for c in text):
        kinds.append("spaces")
    if any(not (c.isalnum() or c.isspace()) for c in text):
        kinds.append("symbols")
    odd = []
    for i, c in enumerate(text):
        if not c.isalnum():
            where = "start" if i == 0 else "end" if i == len(text) - 1 else "middle"
            odd.append(f"{unicodedata.name(c, f'U+{ord(c):04X}')} at {where}")
    extra = f"; non-alphanumeric: {', '.join(odd[:4])}" if odd else ""
    return f"{len(text)} chars ({', '.join(kinds) or 'empty'}){extra}"


def describe_key(raw: str) -> str:
    """Shape of SLIPOK_API_KEY for logs (length, prefix check, character kinds), never the key."""
    text = raw or ""
    clean = _clean(text)
    notes = [describe_branch(text)]
    if clean != text:
        notes.append(f"{len(clean)} after trimming")
    notes.append("starts with SLIPOK" if clean.upper().startswith("SLIPOK") else "does not start with SLIPOK")
    return "; ".join(notes)


def config_problem() -> str | None:
    """A short, secret-free note when the SlipOK settings can't work, else None."""
    raw = os.environ.get("SLIPOK_BRANCH_ID", "")
    if not raw.strip() or not os.environ.get("SLIPOK_API_KEY", "").strip():
        return None
    branch = normalize_branch(raw)
    if not branch.isdigit():
        return (f"SLIPOK_BRANCH_ID is not a number ({describe_branch(raw)}); SlipOK answers HTTP 422 code 1000 "
                "to every slip. Put only the numeric branch ID from SlipOK (LINE @slipok > API) there.")
    return None


def config() -> tuple[str, str] | None:
    raw_branch = os.environ.get("SLIPOK_BRANCH_ID", "")
    raw_key = os.environ.get("SLIPOK_API_KEY", "")
    branch, key = normalize_branch(raw_branch), _clean(raw_key)
    if not branch or not key:
        return None
    # The two values swapped by mistake: the key is the number, the branch isn't.
    if not branch.isdigit() and normalize_branch(raw_key).isdigit() and normalize_branch(raw_key) == _clean(raw_key):
        branch, key = _clean(raw_key), _clean(raw_branch)
    return branch, key


def enabled() -> bool:
    return config() is not None


def sniff_image(data: bytes) -> str | None:
    """Return the MIME type from the file's magic bytes, or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


# ---------------------------------------------------------------------------
# Rate limiting (in memory; resets on restart, the per-order cap is stored)
# ---------------------------------------------------------------------------
class VisitorLimiter:
    def __init__(self, limit: int = MAX_UPLOADS_PER_VISITOR_WINDOW, window: int = VISITOR_WINDOW_SECONDS):
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            if len(self._hits) > 5000:  # keep memory bounded
                for k in list(self._hits)[:1000]:
                    self._hits.pop(k, None)
            return True


LIMITER = VisitorLimiter()


# ---------------------------------------------------------------------------
# SlipOK call
# ---------------------------------------------------------------------------
def _multipart(fields: dict[str, str], file_bytes: bytes | None, filename: str, mime: str) -> tuple[bytes, str]:
    boundary = "----moon" + secrets.token_hex(12)
    out = bytearray()
    for name, value in fields.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n").encode()
    if file_bytes is not None:
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n").encode()
        out += file_bytes + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


_QR_OK = re.compile(r"^[\x20-\x7e]{10,512}$")


def clean_qr(raw: Any) -> str | None:
    """QR text the browser read from the slip (printable ASCII only), or None."""
    text = urllib.parse.unquote(str(raw or "")).strip()
    return text if _QR_OK.match(text) else None


def slipok_request(image: bytes, mime: str, amount: int | None = None, qr: str | None = None,
                   log: bool = True, qr_form: bool = False) -> tuple[int, dict[str, Any]]:
    """One HTTP call to SlipOK. Returns (status, json). Raises on network errors/timeouts.

    With ``qr`` the QR text is sent as ``data`` (SlipOK's own field for it) instead of the image,
    as JSON or (``qr_form``) as a form field. ``amount`` is only sent when given: we compare the
    amount ourselves, and SlipOK's examples leave it out.
    """
    cfg = config()
    if cfg is None:
        raise RuntimeError("SlipOK is not configured")
    branch, key = cfg
    fields: dict[str, Any] = {}
    if amount is not None:
        fields["amount"] = amount
    if log:
        fields["log"] = True
    if qr and not qr_form:
        body = json.dumps({"data": qr, **fields}).encode()
        ctype = "application/json"
    else:
        form = {k: ("true" if v is True else str(v)) for k, v in fields.items()}
        if qr:
            body, ctype = _multipart({"data": qr, **form}, None, "", "")
        else:
            body, ctype = _multipart(form, image, EXTENSIONS[mime], mime)
    req = urllib.request.Request(
        SLIPOK_URL + urllib.request.quote(branch, safe=""),
        data=body,
        method="POST",
        headers={"x-authorization": key, "Content-Type": ctype, "Accept": "application/json",
                 "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        payload = {}
    return status, payload if isinstance(payload, dict) else {}


SETUP_PROBLEMS = {
    1001: "branch ID not found (check SLIPOK_BRANCH_ID)",
    1002: "API key rejected (check SLIPOK_API_KEY)",
    1003: "SlipOK package expired — renew it in SlipOK",
    1004: "SlipOK quota used up — top up / renew the package",
}
# Not the customer's fault, or nothing was really checked: these uploads don't use up an attempt.
UNCOUNTED_CODES = {"1000", "1000-422", "1005", "1006", "1007", "1008", "1009", "1010", "1001", "1002", "1003", "1004",
                   "timeout", "network", "URLError", "OSError", "ConnectionError", "RemoteDisconnected"}
# SlipOK could not find a usable slip in the uploaded picture.
UNREADABLE_CODES = {1000, 1005, 1006, 1007, 1008}


def _code(payload: dict[str, Any]) -> int | None:
    try:
        return int(payload.get("code"))
    except (TypeError, ValueError):
        return None


# SlipOK answers 1000 ("put in correct data") when it rejects the request itself.
REQUEST_REJECTED = 1000


def _rejected_fields(payload: dict[str, Any]) -> str:
    """Which request fields SlipOK's validator refused, e.g. "id in params" (names only, never values)."""
    errors = payload.get("errors")
    if not isinstance(errors, list):
        return ""
    parts = []
    for err in errors[:5]:
        if isinstance(err, dict):
            parts.append(f"{str(err.get('param') or '?')[:20]} in {str(err.get('location') or '?')[:20]}")
    return ", ".join(parts)


def _log_attempt(label: str, result: dict[str, Any]) -> None:
    """Diagnostics only: HTTP status and SlipOK code/message. Never the key, branch, or slip data."""
    p = result.get("payload") or {}
    bad = _rejected_fields(p)
    print(f"SlipOK try {label}: HTTP {result.get('status')} code {p.get('code')} "
          f"msg {str(p.get('message') or '')[:80]!r}" + (f" rejected {bad}" if bad else "")
          + (f" error {result['error']}" if result.get("error") else ""),
          flush=True)


def check_slip(image: bytes, mime: str, amount: int, qr: str | None = None) -> dict[str, Any]:
    """Send the image to SlipOK; if SlipOK can't read it but the browser already
    read the slip's QR code, ask again with that QR text. Never raises.

    The amount is checked locally (``classify``), so it is not sent.
    Returns {"status", "payload", "retried", "error", "via"}.
    """
    result = _check_once(image, mime, None)
    result["via"] = "image"
    _log_attempt("image", result)
    first = _code(result.get("payload") or {})
    if "id in params" in _rejected_fields(result.get("payload") or {}):
        return result  # the branch ID in the URL is wrong; asking with the QR text fails the same
    if qr and result.get("status") is not None and first in (1000, 1006, 1007):
        again = _check_once(image, mime, None, qr)
        _log_attempt("qr", again)
        if again.get("status") is not None:
            again["via"] = "qr"
            again["firstCode"] = first
            return again
    return result


def _check_once(image: bytes, mime: str, amount: int | None, qr: str | None = None, **kw: Any) -> dict[str, Any]:
    """One SlipOK check with one retry on timeouts, network errors, and 5xx."""
    result: dict[str, Any] = {"status": None, "payload": {}, "retried": False, "error": None}
    for attempt in (1, 2):
        try:
            status, payload = slipok_request(image, mime, amount, qr, **kw)
            result.update(status=status, payload=payload, error=None)
            if status >= 500 and attempt == 1:
                result["retried"] = True
                time.sleep(1.0)
                continue
            return result
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            result["error"] = "timeout" if isinstance(reason, TimeoutError) or isinstance(exc, TimeoutError) else type(exc).__name__
            if attempt == 1:
                result["retried"] = True
                time.sleep(1.0)
                continue
            return result
    return result


# ---------------------------------------------------------------------------
# Interpreting the answer
# ---------------------------------------------------------------------------
@dataclass
class Outcome:
    kind: str  # "success" | "failed" | "review"
    code: str
    note: str  # short admin-facing note (no secrets)
    th: str
    en: str
    summary: dict[str, Any] = field(default_factory=dict)
    trans_ref: str | None = None


def summarize(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    sender = data.get("sender") or {}
    receiver = data.get("receiver") or {}
    keep = {
        "transRef": data.get("transRef"),
        "amount": data.get("amount"),
        "transDate": data.get("transDate"),
        "transTime": data.get("transTime"),
        "sendingBank": data.get("sendingBank"),
        "receivingBank": data.get("receivingBank"),
        "sender": (sender.get("displayName") or sender.get("name")) if isinstance(sender, dict) else None,
        "receiver": (receiver.get("displayName") or receiver.get("name")) if isinstance(receiver, dict) else None,
    }
    return {k: (str(v)[:60] if v is not None else None) for k, v in keep.items() if v not in (None, "")}


def _amount_matches(value: Any, price: int) -> bool:
    try:
        return abs(float(value) - float(price)) < 0.005
    except (TypeError, ValueError):
        return False


MSG = {
    "success": ("ตรวจสลิปผ่านแล้ว! เติมคำถามให้เรียบร้อย ✨", "Slip verified! Your questions have been added ✨"),
    "amount": ("ยอดในสลิปไม่ตรงกับคำสั่งซื้อ กรุณาโอนให้ตรงยอด หรืออัปโหลดสลิปที่ถูกต้อง",
               "The slip amount doesn't match this order. Please pay the exact amount or upload the right slip."),
    "receiver": ("บัญชีผู้รับในสลิปไม่ใช่บัญชีของถามจันทร์ กรุณาตรวจสอบการโอนอีกครั้ง",
                 "This slip was paid to a different account. Please check your transfer."),
    "duplicate": ("สลิปนี้เคยใช้ไปแล้ว ไม่สามารถใช้ซ้ำได้", "This slip has already been used and can't be used again."),
    "not_slip": ("ระบบอ่านสลิปจากรูปนี้ไม่ได้ กรุณาอัปโหลดรูปสลิปเต็มใบจากแอปธนาคาร (บันทึกรูปสลิปหรือแคปหน้าจอ) "
                 "ให้เห็น QR มุมสลิปชัด ๆ ไม่ครอป ไม่ถ่ายจากจออื่น · ครั้งนี้ไม่นับจำนวนครั้ง",
                 "We couldn't read a slip in this picture. Please upload the full slip from your banking app "
                 "(saved slip image or a screenshot) with its QR code clearly visible, not cropped or photographed "
                 "from another screen. This try doesn't count."),
    "review": ("กำลังตรวจสอบเพิ่มเติม คำถามจะเข้าอัตโนมัติเมื่อผ่าน",
               "We're checking this further. Questions are added automatically once it passes."),
    "manual": ("ได้รับสลิปแล้ว แอดมินกำลังตรวจยอดให้ คำถามจะเข้าเร็ว ๆ นี้ ไม่ต้องอัปโหลดซ้ำนะคะ",
               "Slip received. The admin is checking it and your questions will be added shortly. No need to upload again."),
    "delay": ("ธนาคารนี้ต้องรอสักครู่ก่อนตรวจสลิปได้ ลองอัปโหลดอีกครั้งในอีกไม่กี่นาที หรือรอแอดมินตรวจให้",
              "This bank needs a few minutes before slips can be checked. Try again in a few minutes, or wait for the admin to check it."),
}


def classify(check: dict[str, Any], price: int, prior_review: bool = False) -> Outcome:
    status = check.get("status")
    payload = check.get("payload") or {}
    data = payload.get("data")
    summary = summarize(data)

    if status is None:
        err = check.get("error") or "network"
        return Outcome("review", err, f"SlipOK unreachable ({err}); check manually", *MSG["review"])

    if status == 200 and payload.get("success") and isinstance(data, dict) and data.get("success") is not False:
        ref = str(data.get("transRef") or "").strip()
        if not ref:
            return Outcome("review", "no_ref", "SlipOK OK but no transRef; check manually", *MSG["review"], summary=summary)
        if not _amount_matches(data.get("amount"), price):
            return Outcome("failed", "amount_local", f"slip amount {data.get('amount')} ≠ order {price}",
                           *MSG["amount"], summary=summary, trans_ref=ref)
        return Outcome("success", "ok", "verified by SlipOK", *MSG["success"], summary=summary, trans_ref=ref)

    code = payload.get("code")
    try:
        code_i = int(code)
    except (TypeError, ValueError):
        code_i = None

    if code_i == 1013:
        return Outcome("failed", "1013", "SlipOK 1013 wrong amount", *MSG["amount"], summary=summary)
    if code_i == 1014:
        return Outcome("failed", "1014", "SlipOK 1014 wrong receiver", *MSG["receiver"], summary=summary)
    if code_i == 1012:
        if (check.get("retried") or prior_review) and _amount_matches(summary.get("amount"), price):
            # Likely our own earlier call that SlipOK already logged (a timed-out
            # first try, or an earlier "check manually" upload): let the admin decide.
            return Outcome("review", "1012", "SlipOK 1012 repeated slip; amount matches — confirm it isn't reused",
                           *MSG["review"], summary=summary, trans_ref=None)
        return Outcome("failed", "1012", "SlipOK 1012 repeated slip", *MSG["duplicate"], summary=summary)
    if code_i == REQUEST_REJECTED and status == 422:
        # SlipOK's request validator refused the call before looking at the slip. Reproduced against
        # api.slipok.com: this exact answer (with errors=[{param: "id", location: "params"}]) comes
        # back whenever the branch ID in the URL is not a whole number, i.e. SLIPOK_BRANCH_ID is wrong.
        # Not the customer's fault: don't make them re-upload; the admin checks the money.
        msg = str(payload.get("message") or "")[:80]
        bad = _rejected_fields(payload)
        if not bad or "id in params" in bad:
            why = ("SLIPOK_BRANCH_ID on Render is not SlipOK's numeric branch ID"
                   + (f" ({config_problem()})" if config_problem() else ""))
        else:
            why = f"SlipOK refused field(s): {bad}"
        print(f"SlipOK setup problem: HTTP 422 code 1000 ({msg}); {why}", file=sys.stderr, flush=True)
        return Outcome("review", "1000-422", f"SlipOK setup problem: HTTP 422 code 1000 ({msg}); {why}. "
                       "Check the money in the bank app and approve by hand until it's fixed",
                       *MSG["manual"], summary=summary)
    if code_i in UNREADABLE_CODES:
        msg = str(payload.get("message") or "")[:80]
        return Outcome("failed", str(code_i), f"SlipOK {code_i} no readable slip/QR in the picture ({msg}); "
                       "customer asked to re-upload", *MSG["not_slip"], summary=summary)
    if code_i == 1010:
        delay = (data or {}).get("delay") if isinstance(data, dict) else None
        return Outcome("review", "1010", f"SlipOK 1010 bank delay{f' ({delay} min)' if delay else ''}; retry or check manually",
                       *MSG["delay"], summary=summary)
    if code_i in (1009, 1011):
        return Outcome("review", str(code_i), f"SlipOK {code_i} bank data not available yet; check manually",
                       *MSG["review"], summary=summary)
    if code_i in SETUP_PROBLEMS:
        print(f"SlipOK setup problem: code {code_i} ({SETUP_PROBLEMS[code_i]})", file=sys.stderr, flush=True)
        return Outcome("review", str(code_i), f"SlipOK {code_i}: {SETUP_PROBLEMS[code_i]}; check manually",
                       *MSG["manual"], summary=summary)
    return Outcome("review", str(code_i or status), f"SlipOK HTTP {status} code {code_i}; check manually",
                   *MSG["review"], summary=summary)
