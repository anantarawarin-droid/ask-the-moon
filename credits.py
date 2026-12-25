"""Pricing, question credits, PromptPay orders, and storage for ถามจันทร์.

Everything about money lives here so app.py stays focused on readings.
Standard library only.

The storage is a small JSON file guarded by a lock and written atomically.
To move to a real database later, implement the same methods as JsonStore
(get_balance, reserve_credit, refund_credit, create_order, ...) and pass
that object to CreditService.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit

import daily as moon_daily
import the_cue

# ---------------------------------------------------------------------------
# Pricing — the single source of truth. Do not change without the owner.
# (price in THB, total credits). This is the standard menu: 15 baht per
# base credit, with free bonus credits on the larger packs. No end date.
# Each order snapshots questions + bonus at creation. Approval always grants
# the stored questions, so a pending order from an older menu (for example
# 11 baht / 1 credit, 79 baht / 20 credits, 9 baht / 1 credit, or 70 baht /
# 20 credits) is credited exactly as it was created.
# BASE_PRICE is the 1-credit price. Bonus = total credits − price / 15.
# ---------------------------------------------------------------------------
BASE_PRICE = 15
MAX_AMOUNT = 215
PACKAGE_TABLE: tuple[tuple[int, int], ...] = (
    (15, 1),
    (30, 2),
    (45, 3),
    (60, 4),
    (75, 5),
    (90, 8),
    (105, 10),
    (120, 12),
    (135, 15),
    (150, 20),
    (215, 30),
)
BEST_VALUE_PRICE = 150  # 20 credits stays the featured pack: one 12-card deep reading
# Google accounts live in moon_users with username_key "google:<sub>" (':' can't appear in a username).
GOOGLE_KEY_PREFIX = "google:"


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def build_packages(table: tuple[tuple[int, int], ...] | None = None) -> list[dict[str, Any]]:
    """Build the menu. Base credits are price // 15, the same 15-baht unit.

    A price that is not a multiple of 15 still uses that unit (215 is 14 + 16).
    bonus is total credits minus that base. The column is stored on each order
    so an older order can still be approved from the credits it stored.
    """
    packages = []
    for price, questions in (PACKAGE_TABLE if table is None else table):
        if isinstance(price, bool) or not isinstance(price, int) or price < 1 or price > MAX_AMOUNT:
            raise ValueError(f"Invalid package price {price}")
        if isinstance(questions, bool) or not isinstance(questions, int) or questions < 1:
            raise ValueError(f"Invalid package size {questions}")
        base = price // BASE_PRICE
        bonus = questions - base
        if bonus < 0:
            raise ValueError(f"Package {price} has fewer credits than its base")
        avg = Decimal(price) / Decimal(questions)
        reference = questions * BASE_PRICE
        savings = reference - price
        savings_percent = 0
        if savings > 0 and reference > 0:
            savings_percent = int(
                ((Decimal(savings) / Decimal(reference)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        packages.append(
            {
                "price": price,
                "questions": questions,
                "baseQuestions": base,
                "bonus": bonus,
                "perQuestion": _money(avg),
                "worth": reference,
                "savings": max(0, savings),
                "savingsPercent": savings_percent,
                "bestValue": price == BEST_VALUE_PRICE,
            }
        )
    return packages


def current_packages() -> list[dict[str, Any]]:
    """The permanent package menu."""
    return build_packages()


def packages_by_price() -> dict[int, dict[str, Any]]:
    return {p["price"]: p for p in current_packages()}


def package_for_amount(amount: Any) -> dict[str, Any]:
    """Return the package for an exact THB amount, or raise ValueError.

    Small amounts are valid: the 1-credit pack is 15 baht. Amounts that are
    not on the current menu (including old prices such as 9, 11, 19, 22, 29,
    32, 49, 70, and 79) are rejected for new orders. Approving an order never
    calls this; it uses the credits stored on that order. A slip is matched
    against that same stored price, not against today's menu.
    """
    by_price = packages_by_price()
    if isinstance(amount, bool):
        raise ValueError("Invalid package amount.")
    if isinstance(amount, str) and re.fullmatch(r"\d{1,4}", amount.strip()):
        amount = int(amount.strip())
    if isinstance(amount, float) and amount.is_integer():
        amount = int(amount)
    if not isinstance(amount, int) or amount not in by_price:
        raise ValueError("Invalid package amount.")
    return by_price[amount]


# ---------------------------------------------------------------------------
# PromptPay (EMVCo merchant-presented QR, Thai BOT spec)
# ---------------------------------------------------------------------------
PROMPTPAY_AID = "A000000677010111"


def crc16_ccitt(data: str) -> str:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF), uppercase hex."""
    crc = 0xFFFF
    for byte in data.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def normalize_promptpay_id(raw: str | None) -> tuple[str, str] | None:
    """Return (sub-tag, formatted target) or None if the id is not usable."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits.startswith("0"):  # mobile phone
        return "01", ("0066" + digits[1:]).rjust(13, "0")
    if len(digits) == 13:  # national id / tax id
        return "02", digits
    if len(digits) == 15:  # e-wallet id
        return "03", digits
    return None


def promptpay_payload(promptpay_id: str, amount: int | float | None = None) -> str:
    target = normalize_promptpay_id(promptpay_id)
    if target is None:
        raise ValueError("PROMPTPAY_ID must be a 10-digit phone, 13-digit ID, or 15-digit e-wallet.")
    sub_tag, value = target
    merchant = _tlv("00", PROMPTPAY_AID) + _tlv(sub_tag, value)
    parts = [
        _tlv("00", "01"),
        _tlv("01", "12" if amount else "11"),
        _tlv("29", merchant),
        _tlv("58", "TH"),
        _tlv("53", "764"),
    ]
    if amount:
        # Any positive amount, including a 15-baht pack. Zero omits the amount (static QR).
        parts.append(_tlv("54", f"{Decimal(str(amount)).quantize(Decimal('0.01'))}"))
    body = "".join(parts) + "6304"
    return body + crc16_ccitt(body)


def promptpay_id_from_env() -> str | None:
    raw = os.environ.get("PROMPTPAY_ID", "").strip()
    return raw if normalize_promptpay_id(raw) else None


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
VISITOR_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
ORDER_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_PENDING_PER_VISITOR = 5
MAX_PENDING_TOTAL = 2000
OPEN_STATUSES = ("pending", "expired", "rejected")  # unpaid rejected (and leftover expired) can still take a late slip / admin approval
REJECT_RETAIN_DAYS = 3  # unpaid rejected orders are hard-deleted after this many days



def order_expire_minutes() -> int:
    """Pending orders with no slip upload expire after this many minutes (env ORDER_EXPIRE_MINUTES, default 30; 0 = off)."""
    try:
        return max(0, int(os.environ.get("ORDER_EXPIRE_MINUTES", "30").strip() or 30))
    except ValueError:
        return 30


def order_is_open(order: dict[str, Any]) -> bool:
    """True when a late slip or admin approval is still allowed.

    Unpaid rejected orders stay open until they are purged. Revoked orders are
    also stored as rejected but must stay closed so credits are not granted twice.
    """
    return order.get("status") in OPEN_STATUSES and not order.get("revokedAt")


def order_has_slip(order: dict[str, Any]) -> bool:
    """True if the customer actually submitted a slip (or a transRef was stored)."""
    return (
        int(order.get("slipAttempts") or 0) > 0
        or bool(order.get("slipStatus"))
        or bool(order.get("slipTransRef"))
        or bool(order.get("slipNote"))
        or bool(order.get("slipSummary"))
        or bool(order.get("omiseChargeId"))
    )


# The 12-card deep reading costs this many question credits (a normal reading costs 1).
# Owner decision: 20. The 150-baht pack is 20 credits, exactly one deep reading.
# The 215-baht pack is 30 credits and is not the featured pack.
DEEP_READING_COST = 20
# The 10-card Celtic Cross costs this many question credits (owner decision: 15).
CELTIC_COST = 15

# Reading jobs: a charged reading runs as a short-lived job so a finished answer is never lost.
# The database keeps only billing metadata (id, who, cost, state, deadline), never the reading itself.
RESERVE_RUN_SECONDS = 240       # a reading still unfinished after this is refunded (covers a process restart)
PICKUP_SECONDS = 20 * 60        # a finished reading waits this long to be picked up, else it is refunded
JOB_ROW_KEEP_SECONDS = 2 * 86400  # delivered/refunded billing rows are deleted after this
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
OPEN_JOB_STATES = ("reserved", "charged")


class PaymentError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "error"):
        super().__init__(message)
        self.status = status
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_review_url(raw: Any) -> str:
    """A public http(s) link to a post. The page itself is checked by the admin, not fetched here."""
    if not isinstance(raw, str):
        raise PaymentError("วางลิงก์โพสต์ที่เป็น http หรือ https · Please paste an http or https link.", 400, "bad_url")
    url = raw.strip()
    if not url or len(url) > 500 or any(ch in url for ch in "\r\n\t "):
        raise PaymentError("ลิงก์นี้ใช้ไม่ได้ · That link doesn't look right.", 400, "bad_url")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("http", "https") or not host or ".." in host:
        raise PaymentError("ใช้ลิงก์ http หรือ https ที่เปิดสาธารณะ · Please use a public http or https link.", 400, "bad_url")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise PaymentError("ใช้ลิงก์ที่เปิดสาธารณะ · Please use a public link.", 400, "bad_url")
    return url


def new_review_id() -> str:
    return "rv_" + secrets.token_hex(8)


REVIEW_REWARD = 3


def _public_review(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row["id"], "url": row["url"], "status": row["status"], "createdAt": row.get("createdAt")}


def _checkin_dates(raw: Any) -> set[date]:
    days: set[date] = set()
    for item in raw or []:
        try:
            days.add(moon_daily.as_date(item))
        except (TypeError, ValueError):
            continue
    return days


def _resolve_draw(draws: dict[str, Any], identity: str, visitor_id: str | None, today: date,
                  create: bool, draw_fn) -> tuple[str | None, bool, bool]:
    """Return (card id, reversed, created). Mirrors today's card onto the visitor id when logged in."""
    day = today.isoformat()
    row = draws.get(identity)
    card_id = None
    rev = False
    created = False
    if isinstance(row, dict) and row.get("day") == day and row.get("cardId"):
        card_id, rev = row["cardId"], bool(row.get("reversed"))
    elif visitor_id and visitor_id != identity:
        other = draws.get(visitor_id)
        if isinstance(other, dict) and other.get("day") == day and other.get("cardId"):
            card_id, rev = other["cardId"], bool(other.get("reversed"))
            draws[identity] = {"day": day, "cardId": card_id, "reversed": rev,
                               "drawnAt": other.get("drawnAt") or _now()}
    if card_id is None and create:
        card_id, rev = draw_fn()
        rev = bool(rev)
        draws[identity] = {"day": day, "cardId": card_id, "reversed": rev, "drawnAt": _now()}
        created = True
    if card_id is not None and visitor_id and visitor_id != identity:
        current = draws.get(identity) or {}
        draws[visitor_id] = {"day": day, "cardId": card_id, "reversed": bool(rev),
                             "drawnAt": current.get("drawnAt") or _now()}
    return card_id, bool(rev), created


def valid_visitor_id(visitor_id: Any) -> bool:
    return isinstance(visitor_id, str) and bool(VISITOR_RE.match(visitor_id))


def _cue_used_from(rows: list[dict[str, Any]], today: date) -> int:
    """Draws used today: the highest count among the identity keys (0 when none is from today)."""
    best = 0
    for row in rows:
        if row and str(row.get("day", ""))[:10] == today.isoformat():
            best = max(best, int(row.get("used", 0)))
    return best


class JsonStore:
    """Tiny JSON-file store. One process, many threads."""

    def __init__(self, data_dir: str | os.PathLike[str]):
        self.dir = Path(data_dir)
        self.path = self.dir / "credits.json"
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            data = {}
        data.setdefault("visitors", {})
        data.setdefault("orders", {})
        data.setdefault("users", {})
        data.setdefault("sessions", {})
        data.setdefault("feedback", {})
        data.setdefault("reservations", {})
        data.setdefault("dailyDraws", {})
        data.setdefault("checkins", {})
        data.setdefault("streakGrants", {})
        data.setdefault("reviews", {})
        data.setdefault("siamseePending", {})
        return data

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".credits-", suffix=".json", dir=self.dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @contextmanager
    def transaction(self) -> Iterator[dict[str, Any]]:
        """Hold the lock, yield the data, save on success, roll back on error."""
        with self._lock:
            snapshot = json.loads(json.dumps(self._data))
            try:
                yield self._data
                self._save()
            except BaseException:
                self._data = snapshot
                raise

    @contextmanager
    def read(self) -> Iterator[dict[str, Any]]:
        with self._lock:
            yield self._data


def _wallet_id(data: dict[str, Any], visitor_id: str) -> str:
    """Where a visitor's credits live now (an anonymous id merged into an account)."""
    v = data["visitors"].get(visitor_id) or {}
    return v.get("mergedInto") or visitor_id


class CreditService:
    def __init__(self, store: JsonStore):
        self.store = store

    # -- visitors ---------------------------------------------------------
    @staticmethod
    def _visitor(data: dict[str, Any], visitor_id: str) -> dict[str, Any]:
        v = data["visitors"].get(visitor_id)
        if v is None:
            v = {"credits": 0, "freeUsed": False, "createdAt": _now()}
            data["visitors"][visitor_id] = v
        return v

    def balance(self, visitor_id: str) -> dict[str, Any]:
        with self.store.read() as data:
            v = data["visitors"].get(visitor_id) or {"credits": 0, "freeUsed": False}
            return {"credits": int(v["credits"]), "freeAvailable": not v["freeUsed"]}

    def reserve_reading(self, visitor_id: str, cost: int = 1) -> str:
        """Atomically take `cost` credits (or, for a normal 1-credit question, the one free preview).
        Returns 'paid' or 'free'. A reading that costs more than 1 never uses the free preview and never
        takes a partial charge: with fewer than `cost` credits nothing changes and 402 is raised."""
        cost = int(cost)
        with self.store.transaction() as data:
            v = self._visitor(data, visitor_id)
            if v["credits"] >= cost:
                v["credits"] -= cost
                return "paid"
            if cost == 1 and not v["freeUsed"]:
                v["freeUsed"] = True
                return "free"
            if cost > 1:
                raise PaymentError(f"This reading needs {cost} question credits.", status=402,
                                   code="not_enough_credits")
            raise PaymentError("No question credits left.", status=402, code="no_credits")

    # -- siamsee: 1 credit = 2 draws; the unused 2nd draw is kept server-side ------
    def siamsee_state(self, owner: str) -> dict[str, Any]:
        with self.store.read() as data:
            wallet = _wallet_id(data, owner)
            v = data["visitors"].get(wallet) or {"credits": 0}
            return {"credits": int(v["credits"]), "pendingDraw": wallet in data["siamseePending"]}

    def siamsee_take_draw(self, owner: str) -> dict[str, Any]:
        """Use the pending 2nd draw if there is one; otherwise take exactly 1 credit and
        grant the 2nd draw. Raises 402 (nothing changes) when there is no credit."""
        with self.store.transaction() as data:
            wallet = _wallet_id(data, owner)
            v = self._visitor(data, wallet)
            pending = data["siamseePending"]
            if wallet in pending:
                del pending[wallet]
                return {"charged": False, "credits": int(v["credits"]), "pendingDraw": False}
            if int(v["credits"]) < 1:
                raise PaymentError("No question credits left.", status=402, code="no_credits")
            v["credits"] = int(v["credits"]) - 1
            pending[wallet] = _now()
            return {"charged": True, "credits": int(v["credits"]), "pendingDraw": True}

    def release_reading(self, visitor_id: str, kind: str, cost: int = 1) -> None:
        """Give back a reservation when the reading failed or was not AI-written."""
        with self.store.transaction() as data:
            v = self._visitor(data, visitor_id)
            if kind == "paid":
                v["credits"] += int(cost)
            elif kind == "free":
                v["freeUsed"] = False

    # -- reading jobs (billing metadata only; never the reading text) -------------
    def reserve_job(self, job_id: str, visitor_id: str, cost: int, now: float | None = None) -> dict[str, Any]:
        """Take the credits for a reading job and record one reservation row, atomically.
        Calling again with the same job id (a retried request) never charges twice."""
        now = time.time() if now is None else now
        cost = int(cost)
        with self.store.transaction() as data:
            res = data.setdefault("reservations", {})
            row = res.get(job_id)
            if row is not None:
                if row["visitor"] != visitor_id:
                    raise PaymentError("This job id is already in use.", 409, "job_conflict")
                return {"created": False, "state": row["state"], "kind": row["kind"], "cost": row["cost"]}
            v = self._visitor(data, visitor_id)
            if v["credits"] >= cost:
                v["credits"] -= cost
                kind = "paid"
            elif cost == 1 and not v["freeUsed"]:
                v["freeUsed"] = True
                kind = "free"
            elif cost > 1:
                raise PaymentError(f"This reading needs {cost} question credits.", status=402,
                                   code="not_enough_credits")
            else:
                raise PaymentError("No question credits left.", status=402, code="no_credits")
            res[job_id] = {"visitor": visitor_id, "kind": kind, "cost": cost, "state": "reserved",
                           "deadline": now + RESERVE_RUN_SECONDS, "updatedAt": now}
            return {"created": True, "state": "reserved", "kind": kind, "cost": cost}

    def reservation(self, job_id: str) -> dict[str, Any] | None:
        with self.store.read() as data:
            row = (data.get("reservations") or {}).get(job_id)
            return dict(row, jobId=job_id) if row else None

    def advance_reservation(self, job_id: str, from_state: str, to_state: str,
                            deadline_in: float | None = None, now: float | None = None) -> bool:
        """Move a reservation from one state to the next. Only one caller can win; no credit change."""
        now = time.time() if now is None else now
        with self.store.transaction() as data:
            row = (data.get("reservations") or {}).get(job_id)
            if row is None or row["state"] != from_state:
                return False
            row["state"] = to_state
            row["updatedAt"] = now
            if deadline_in is not None:
                row["deadline"] = now + deadline_in
            return True

    def _refund_row(self, data: dict[str, Any], job_id: str, from_states: tuple[str, ...], now: float) -> bool:
        row = (data.get("reservations") or {}).get(job_id)
        if row is None or row["state"] not in from_states:
            return False
        row["state"] = "refunded"
        row["updatedAt"] = now
        v = self._visitor(data, row["visitor"])
        if row["kind"] == "paid":
            v["credits"] += int(row["cost"])
        elif row["kind"] == "free":
            v["freeUsed"] = False
        return True

    def refund_reservation(self, job_id: str, from_states: tuple[str, ...] = OPEN_JOB_STATES,
                           now: float | None = None) -> bool:
        """Give the credits back once. Returns True only for the call that actually refunded."""
        now = time.time() if now is None else now
        with self.store.transaction() as data:
            return self._refund_row(data, job_id, from_states, now)

    def refund_due_reservations(self, now: float | None = None) -> list[str]:
        """Refund every unfinished or never-picked-up reading whose deadline has passed."""
        now = time.time() if now is None else now
        done: list[str] = []
        with self.store.transaction() as data:
            for job_id, row in list((data.get("reservations") or {}).items()):
                if row["state"] in OPEN_JOB_STATES and row["deadline"] <= now:
                    if self._refund_row(data, job_id, OPEN_JOB_STATES, now):
                        done.append(job_id)
        return done

    def purge_reservations(self, older_than: float = JOB_ROW_KEEP_SECONDS, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self.store.transaction() as data:
            res = data.get("reservations") or {}
            gone = [k for k, r in res.items() if r["state"] not in OPEN_JOB_STATES and r["updatedAt"] <= now - older_than]
            for k in gone:
                del res[k]
            return len(gone)

    # -- orders -----------------------------------------------------------
    def create_order(self, visitor_id: str, amount: Any) -> dict[str, Any]:
        pkg = package_for_amount(amount)
        with self.store.transaction() as data:
            pending = [o for o in data["orders"].values() if o["status"] == "pending"]
            mine = [o for o in pending if o["visitor"] == visitor_id]
            for o in mine:  # reuse an identical pending order instead of piling up
                if o["price"] == pkg["price"] and int(o["questions"]) == int(pkg["questions"]):
                    return dict(o)
            if len(mine) >= MAX_PENDING_PER_VISITOR or len(pending) >= MAX_PENDING_TOTAL:
                raise PaymentError("Too many pending orders. Please wait for approval.", 429, "too_many")
            code = self._new_code(data)
            order = {
                "code": code,
                "visitor": visitor_id,
                "price": pkg["price"],
                "questions": pkg["questions"],
                "bonus": pkg["bonus"],
                "status": "pending",
                "createdAt": _now(),
                "decidedAt": None,
            }
            data["orders"][code] = order
            return dict(order)

    @staticmethod
    def _new_code(data: dict[str, Any]) -> str:
        while True:
            code = "M" + "".join(secrets.choice(ORDER_ALPHABET) for _ in range(5))
            if code not in data["orders"]:
                return code

    def expire_stale_orders(self, minutes: int | None = None) -> tuple[int, list[dict[str, Any]]]:
        """Hard-delete stale unpaid orders that never got a slip. Leftover expired rows
        with no slip are deleted too. If a stale/expired row has a slip or transRef, it
        is moved to rejected (not deleted) so the admin can still review it. Never
        touches credits, approved orders, or revoked orders."""
        minutes = order_expire_minutes() if minutes is None else minutes
        cutoff = None
        if minutes > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        deleted = 0
        kept: list[dict[str, Any]] = []
        with self.store.transaction() as data:
            for code in list(data["orders"].keys()):
                o = data["orders"].get(code)
                if o is None or not self._stale_unpaid(o, cutoff):
                    continue
                if order_has_slip(o):
                    o["status"] = "rejected"
                    if not o.get("decidedAt"):
                        o["decidedAt"] = _now()
                    kept.append({"code": o["code"], "price": o["price"]})
                else:
                    del data["orders"][code]
                    deleted += 1
        return deleted, kept

    def purge_old_rejected(self, days: int | None = None) -> int:
        """Hard-delete unpaid rejected orders older than `days`. Never deletes approved,
        revoked, or any order that recorded a slip transRef."""
        days = REJECT_RETAIN_DAYS if days is None else days
        if days <= 0:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        with self.store.read() as data:
            doomed = [o["code"] for o in data["orders"].values() if self._purgeable_rejected(o, cutoff)]
        if not doomed:
            return 0
        n = 0
        with self.store.transaction() as data:
            for code in doomed:
                o = data["orders"].get(code)
                if o is not None and self._purgeable_rejected(o, cutoff):
                    del data["orders"][code]
                    n += 1
        return n

    @staticmethod
    def _purgeable_rejected(o: dict[str, Any], cutoff: datetime) -> bool:
        if o["status"] != "rejected" or o.get("revokedAt") or o.get("slipTransRef") or o.get("omiseChargeId"):
            return False
        raw = o.get("decidedAt")
        if not raw:
            return False
        try:
            decided = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return False
        if decided.tzinfo is None:
            decided = decided.replace(tzinfo=timezone.utc)
        return decided < cutoff

    def housekeep_orders(self) -> dict[str, Any]:
        deleted_stale, kept_rejected = self.expire_stale_orders()
        return {
            "deletedStale": deleted_stale,
            "deletedRejected": self.purge_old_rejected(),
            "keptRejected": kept_rejected,
        }

    @staticmethod
    def _stale_unpaid(o: dict[str, Any], cutoff: datetime | None) -> bool:
        """A leftover expired row, or a pending order past the unpaid window with no slip.

        Pending orders that already have a slip stay pending for admin review.
        Never approved or revoked.
        """
        if o.get("revokedAt") or o["status"] not in ("pending", "expired"):
            return False
        if o["status"] == "expired":
            return True
        if cutoff is None or order_has_slip(o):
            return False
        try:
            created = datetime.fromisoformat(o["createdAt"])
        except (TypeError, ValueError):
            return False
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created < cutoff

    def visitor_orders(self, visitor_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self.store.read() as data:
            mine = [dict(o) for o in data["orders"].values() if o["visitor"] == visitor_id]
        mine.sort(key=lambda o: o["createdAt"], reverse=True)
        return mine[:limit]

    def list_orders(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        self.housekeep_orders()
        with self.store.read() as data:
            orders = [dict(o) for o in data["orders"].values() if status in (None, o["status"])]
            for o in orders:
                v = data["visitors"].get(o["visitor"]) or {"credits": 0}
                o["visitorCredits"] = v["credits"]
            self.usernames_for(data, orders)
        orders.sort(key=lambda o: o["createdAt"], reverse=True)
        return orders[:limit]

    def approve(self, code: str) -> dict[str, Any]:
        """Approve a pending order. Credits are added exactly once."""
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            if order["status"] == "approved":
                return {"order": dict(order), "alreadyApproved": True,
                        "credits": self._visitor(data, order["visitor"])["credits"]}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            v = self._visitor(data, order["visitor"])
            v["credits"] += int(order["questions"])
            order["status"] = "approved"
            order["decidedAt"] = _now()
            return {"order": dict(order), "alreadyApproved": False, "credits": v["credits"]}

    def reject(self, code: str) -> dict[str, Any]:
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            if order["status"] == "rejected":
                return {"order": dict(order)}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be rejected.", 409, "not_pending")
            order["status"] = "rejected"
            order["decidedAt"] = _now()
            return {"order": dict(order)}

    def revoke(self, code: str) -> dict[str, Any]:
        """Undo an approval: the order becomes 'rejected' (marked revoked) and up to its
        questions are taken back from the customer's credits, never below 0."""
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            if order.get("revokedAt"):
                return {"order": dict(order), "alreadyRevoked": True, "removed": 0,
                        "credits": self._visitor(data, _wallet_id(data, order["visitor"]))["credits"]}
            if order["status"] != "approved":
                raise PaymentError("Only approved orders can be revoked.", 409, "not_approved")
            v = self._visitor(data, _wallet_id(data, order["visitor"]))
            removed = min(int(order["questions"]), max(0, int(v["credits"])))
            v["credits"] -= removed
            order.update(status="rejected", revokedAt=_now(), revokedCredits=removed)
            return {"order": dict(order), "alreadyRevoked": False, "removed": removed, "credits": v["credits"]}


    # -- accounts ---------------------------------------------------------------
    def create_user(self, user_id: str, username: str, password_record: str) -> dict[str, Any]:
        key = username.lower()
        with self.store.transaction() as data:
            if any(u["usernameKey"] == key for u in data["users"].values()):
                raise PaymentError("That username is taken.", 409, "username_taken")
            user = {"id": user_id, "username": username, "usernameKey": key,
                    "password": password_record, "createdAt": _now()}
            data["users"][user_id] = user
            self._visitor(data, user_id)
            return {"id": user_id, "username": username}

    def find_user(self, username: str) -> dict[str, Any] | None:
        key = username.strip().lower()
        with self.store.read() as data:
            for u in data["users"].values():
                if u["usernameKey"] == key:
                    return dict(u)
        return None

    def set_password(self, user_id: str, password_record: str) -> None:
        with self.store.transaction() as data:
            data["users"][user_id]["password"] = password_record
            data["users"][user_id]["passwordChangedAt"] = _now()

    def set_birth(self, user_id: str, birth_date: str | None, birth_time: str | None) -> None:
        with self.store.transaction() as data:
            u = data["users"].get(user_id)
            if u is not None:
                u["birthDate"], u["birthTime"] = birth_date, birth_time

    def create_session(self, user_id: str, token_hash: str, expires_at: datetime) -> None:
        with self.store.transaction() as data:
            now = datetime.now(timezone.utc).isoformat()
            for k in [k for k, v in data["sessions"].items() if v["expiresAt"] < now]:
                del data["sessions"][k]
            data["sessions"][token_hash] = {"userId": user_id, "createdAt": _now(),
                                            "expiresAt": expires_at.astimezone(timezone.utc).isoformat()}

    def session_user(self, token_hash: str) -> dict[str, Any] | None:
        with self.store.read() as data:
            sess = data["sessions"].get(token_hash)
            if not sess or sess["expiresAt"] <= datetime.now(timezone.utc).isoformat():
                return None
            u = data["users"].get(sess["userId"])
            return ({"id": u["id"], "username": u["username"], "email": u.get("email"),
                     "birthDate": u.get("birthDate"), "birthTime": u.get("birthTime")} if u else None)

    def delete_session(self, token_hash: str) -> None:
        with self.store.transaction() as data:
            data["sessions"].pop(token_hash, None)

    def delete_user_sessions(self, user_id: str) -> None:
        with self.store.transaction() as data:
            for k in [k for k, v in data["sessions"].items() if v["userId"] == user_id]:
                del data["sessions"][k]

    def merge_visitor(self, visitor_id: str, account_id: str) -> dict[str, Any]:
        """Move an anonymous visitor's credits, free-question use, and pending orders
        into the account. Safe to call any number of times."""
        with self.store.transaction() as data:
            wallet = self._visitor(data, account_id)
            moved, orders = 0, 0
            v = self._visitor(data, visitor_id) if visitor_id and visitor_id != account_id else None
            if v is not None:
                moved = int(v["credits"])
                wallet["credits"] += moved
                v["credits"] = 0
                # The free question belongs to the account (one per account); the
                # anonymous id's old free-question state no longer matters.
                v["freeUsed"] = True
                v["mergedInto"] = account_id
            for o in data["orders"].values():
                if visitor_id and o["visitor"] == visitor_id and o["status"] == "pending":
                    o["visitor"] = account_id
                    orders += 1
            return {"movedCredits": moved, "movedOrders": orders}

    def upsert_google_user(self, sub: str, email: str, new_id: str) -> dict[str, Any]:
        """Find the account for this Google `sub` (creating it on first login); keep the email fresh."""
        key = GOOGLE_KEY_PREFIX + sub
        with self.store.transaction() as data:
            for u in data["users"].values():
                if u["usernameKey"] == key:
                    if u.get("email") != email:
                        u["email"] = u["username"] = email
                    return {"id": u["id"], "username": email, "created": False}
            data["users"][new_id] = {"id": new_id, "username": email, "usernameKey": key, "email": email,
                                     "password": "!google", "createdAt": _now()}
            self._visitor(data, new_id)
            return {"id": new_id, "username": email, "created": True}

    def list_users(self) -> list[dict[str, Any]]:
        today = moon_daily.bangkok_today()
        with self.store.read() as data:
            grant_totals: dict[str, int] = {}
            for g in (data.get("streakGrants") or {}).values():
                grant_totals[g["userId"]] = grant_totals.get(g["userId"], 0) + int(g["credits"])
            out = []
            for u in data["users"].values():
                v = data["visitors"].get(u["id"], {})
                days = _checkin_dates((data.get("checkins") or {}).get(u["id"]) or [])
                out.append({"username": u["username"], "email": u.get("email"),
                            "kind": "google" if u["usernameKey"].startswith(GOOGLE_KEY_PREFIX) else "password",
                            "credits": int(v.get("credits", 0)), "freeUsed": bool(v.get("freeUsed", False)),
                            "createdAt": u.get("createdAt"),
                            "streak": moon_daily.streak_length(days, today),
                            "streakCredits": grant_totals.get(u["id"], 0)})
        return sorted(out, key=lambda x: x["createdAt"] or "", reverse=True)

    def daily_card(self, identity: str, user_id: str | None = None, visitor_id: str | None = None,
                   today: date | None = None, create: bool = False, draw_fn=None) -> dict[str, Any]:
        """Today's card for this identity. Draws once per Bangkok day.

        When user_id is set, opening a card that exists for today also checks
        the account in. Every 7th cumulative check-in day adds one credit exactly once.
        """
        if not isinstance(identity, str) or not identity:
            raise ValueError("Missing visitor id.")
        today = today or moon_daily.bangkok_today()
        draw_fn = draw_fn or moon_daily.draw_one
        with self.store.transaction() as data:
            data.setdefault("dailyDraws", {})
            data.setdefault("checkins", {})
            data.setdefault("streakGrants", {})
            card_id, rev, _created = _resolve_draw(
                data["dailyDraws"], identity, visitor_id, today, create, draw_fn)
            days, granted, granted_today = self._check_in_and_maybe_grant(data, user_id, today, card_id is not None)
            balance = None
            if user_id:
                wallet = self._visitor(data, user_id)
                balance = {"credits": int(wallet["credits"]), "freeAvailable": not wallet["freeUsed"]}
            streak = moon_daily.streak_payload(days, today, signed_in=bool(user_id), granted_today=granted_today)
            return moon_daily.public_result(today, card_id, bool(rev), streak, granted, balance)

    def _check_in_and_maybe_grant(self, data: dict[str, Any], user_id: str | None, today: date,
                                  have_card: bool) -> tuple[set[date], bool, bool]:
        if not user_id:
            return set(), False, False
        days = _checkin_dates(data["checkins"].get(user_id) or [])
        if have_card:
            days.add(today)
            data["checkins"][user_id] = sorted(d.isoformat() for d in days)
        granted = False
        key = f"{user_id}|{today.isoformat()}"
        grants_already = sum(
            1 for g in (data.get("streakGrants") or {}).values() if g.get("userId") == user_id
        )
        if (have_card and moon_daily.grant_due(days, today, grants_already=grants_already)
                and key not in data["streakGrants"]):
            data["streakGrants"][key] = {
                "id": moon_daily.new_grant_id(),
                "userId": user_id,
                "day": today.isoformat(),
                "credits": moon_daily.REWARD,
                "createdAt": _now(),
            }
            wallet = self._visitor(data, user_id)
            wallet["credits"] = int(wallet["credits"]) + moon_daily.REWARD
            granted = True
        granted_today = key in data["streakGrants"]
        return days, granted, granted_today

    def list_streak_grants(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.store.read() as data:
            grants = [dict(g) for g in (data.get("streakGrants") or {}).values()]
            users = data.get("users") or {}
        grants.sort(key=lambda g: g.get("createdAt") or "", reverse=True)
        out = []
        for g in grants[:limit]:
            u = users.get(g.get("userId")) or {}
            out.append({
                "id": g.get("id"),
                "username": u.get("username"),
                "email": u.get("email"),
                "day": g.get("day"),
                "credits": int(g.get("credits") or 0),
                "createdAt": g.get("createdAt"),
            })
        return out

    def note_reading_completed(self, visitor_id: str) -> None:
        """Remember that this account finished a reading. Does not change credits."""
        if not visitor_id:
            return
        with self.store.transaction() as data:
            self._visitor(data, visitor_id)["hasRead"] = True

    def has_completed_reading(self, visitor_id: str) -> bool:
        with self.store.read() as data:
            v = data["visitors"].get(visitor_id) or {}
            if v.get("hasRead") or v.get("freeUsed"):
                return True
            for row in (data.get("reservations") or {}).values():
                if row.get("visitor") == visitor_id and row.get("state") in ("charged", "delivered"):
                    return True
        return False

    def _live_review(self, data: dict[str, Any], user_id: str) -> dict[str, Any] | None:
        for row in (data.get("reviews") or {}).values():
            if row.get("userId") == user_id and row.get("status") in ("pending", "approved"):
                return row
        return None

    def review_state(self, user_id: str) -> dict[str, Any]:
        with self.store.read() as data:
            eligible = self.has_completed_reading(user_id)
            live = self._live_review(data, user_id)
        return {"eligible": eligible and live is None, "hasReading": eligible,
                "submission": _public_review(live) if live else None}

    def submit_review(self, user_id: str, url: str) -> dict[str, Any]:
        url = clean_review_url(url)
        with self.store.transaction() as data:
            data.setdefault("reviews", {})
            if not self.has_completed_reading(user_id):
                raise PaymentError(
                    "เปิดไพ่อย่างน้อย 1 ครั้งก่อนส่งรีวิว · Open at least one reading first.",
                    403, "no_reading")
            live = self._live_review(data, user_id)
            if live is not None:
                code = "already_approved" if live["status"] == "approved" else "already_pending"
                msg = ("รับเครดิตจากรีวิวไปแล้ว · This account already received the review credit."
                       if live["status"] == "approved" else
                       "ส่งรีวิวไปแล้ว รอตรวจภายใน 24 ชม. · Already submitted, waiting for review.")
                raise PaymentError(msg, 409, code)
            row = {"id": new_review_id(), "userId": user_id, "url": url, "status": "pending",
                   "createdAt": _now(), "reviewedAt": None}
            data["reviews"][row["id"]] = row
            return _public_review(row)

    def list_reviews(self, status: str | None = "pending", limit: int = 100) -> list[dict[str, Any]]:
        with self.store.read() as data:
            rows = [dict(r) for r in (data.get("reviews") or {}).values()
                    if status in (None, "", r.get("status"))]
            users = data.get("users") or {}
        rows.sort(key=lambda r: r.get("createdAt") or "", reverse=True)
        out = []
        for r in rows[:limit]:
            u = users.get(r.get("userId")) or {}
            item = _public_review(r)
            item["username"] = u.get("username")
            item["email"] = u.get("email")
            item["reviewedAt"] = r.get("reviewedAt")
            out.append(item)
        return out

    def approve_review(self, review_id: str) -> dict[str, Any]:
        """Grant exactly REVIEW_REWARD credits once. A second approve does not add another."""
        with self.store.transaction() as data:
            row = (data.get("reviews") or {}).get(review_id)
            if row is None:
                raise PaymentError("Review not found.", 404, "not_found")
            wallet = self._visitor(data, row["userId"])
            if row["status"] == "approved":
                return {"review": _public_review(row), "alreadyApproved": True, "credits": int(wallet["credits"])}
            if row["status"] != "pending":
                raise PaymentError("Only a pending review can be approved.", 409, "not_pending")
            row["status"] = "approved"
            row["reviewedAt"] = _now()
            wallet["credits"] = int(wallet["credits"]) + REVIEW_REWARD
            return {"review": _public_review(row), "alreadyApproved": False, "credits": int(wallet["credits"])}

    def reject_review(self, review_id: str) -> dict[str, Any]:
        with self.store.transaction() as data:
            row = (data.get("reviews") or {}).get(review_id)
            if row is None:
                raise PaymentError("Review not found.", 404, "not_found")
            if row["status"] == "approved":
                raise PaymentError("An approved review cannot be rejected.", 409, "already_approved")
            if row["status"] != "rejected":
                row["status"] = "rejected"
                row["reviewedAt"] = _now()
            return {"review": _public_review(row)}

    def usernames_for(self, data: dict[str, Any], orders: list[dict[str, Any]]) -> None:
        for o in orders:
            u = data["users"].get(o["visitor"])
            o["username"] = u["username"] if u else None
            o["email"] = u.get("email") if u else None

    # -- visitor notes (no IP, question, or reading) ---------------------------
    def add_feedback(self, message: str, lang: str, page: str, user_id: str | None = None) -> dict[str, Any]:
        """Save a note. When user_id comes from the session, copy that account's email."""
        import feedback as moon_feedback
        item = {
            "id": moon_feedback.new_id(),
            "message": message,
            "lang": lang,
            "page": page,
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        }
        with self.store.transaction() as data:
            if user_id:
                email = moon_feedback.account_email((data.get("users") or {}).get(user_id))
                if email:
                    item["senderEmail"] = email
            data.setdefault("feedback", {})
            data["feedback"][item["id"]] = item
        return dict(item)

    def list_feedback(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.store.read() as data:
            items = [dict(x) for x in data.get("feedback", {}).values()]
        items.sort(key=lambda x: x.get("createdAt") or "", reverse=True)
        return items[:limit]

    def delete_feedback(self, fid: str) -> dict[str, Any]:
        with self.store.transaction() as data:
            data.setdefault("feedback", {})
            item = data["feedback"].pop(str(fid), None)
            if item is None:
                raise PaymentError("Message not found.", 404, "not_found")
            return {"id": item["id"]}

    # -- slips ----------------------------------------------------------------
    def begin_slip_check(self, code: str, visitor_id: str, max_attempts: int) -> dict[str, Any]:
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None or order["visitor"] != visitor_id:
                raise PaymentError("Order not found.", 404, "not_found")
            if order["status"] == "approved":
                return dict(order)
            if not order_is_open(order):
                raise PaymentError("This order is closed. Please create a new one.", 409, "not_pending")
            if int(order.get("slipAttempts") or 0) >= max_attempts:
                raise PaymentError("Too many slip uploads for this order.", 429, "too_many_slips")
            if order["status"] in ("expired", "rejected"):  # a late slip reopens the order
                order["status"] = "pending"
                order["decidedAt"] = None
            order["slipAttempts"] = int(order.get("slipAttempts") or 0) + 1
            return dict(order)

    def release_slip_attempt(self, code: str) -> None:
        """Give back an upload attempt that wasn't the customer's fault (unreadable picture, SlipOK down)."""
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is not None:
                order["slipAttempts"] = max(0, int(order.get("slipAttempts") or 0) - 1)

    def set_slip_result(self, code: str, status: str, note: str, summary: dict[str, Any]) -> dict[str, Any]:
        with self.store.transaction() as data:
            order = data["orders"][str(code).upper()]
            if order["status"] == "pending":
                order["slipStatus"] = status
                order["slipNote"] = note[:200]
                order["slipSummary"] = summary
                order["slipCheckedAt"] = _now()
            return dict(order)

    def trans_ref_used(self, trans_ref: str, except_code: str | None = None) -> bool:
        with self.store.read() as data:
            return any(o.get("slipTransRef") == trans_ref and o["code"] != except_code for o in data["orders"].values())

    def approve_with_slip(self, code: str, trans_ref: str, summary: dict[str, Any]) -> dict[str, Any]:
        """Atomically: refuse a transRef used by another order, store it, approve once."""
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            for other in data["orders"].values():
                if other.get("slipTransRef") == trans_ref and other["code"] != order["code"]:
                    raise PaymentError("This slip was already used.", 409, "duplicate_slip")
            if order["status"] == "approved":
                if not order.get("slipTransRef"):
                    order["slipTransRef"] = trans_ref
                v = self._visitor(data, order["visitor"])
                return {"order": dict(order), "alreadyApproved": True, "credits": v["credits"]}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            v = self._visitor(data, order["visitor"])
            v["credits"] += int(order["questions"])
            order.update(status="approved", decidedAt=_now(), slipTransRef=trans_ref, slipStatus="verified",
                         slipNote="verified by SlipOK", slipSummary=summary, slipCheckedAt=_now())
            return {"order": dict(order), "alreadyApproved": False, "credits": v["credits"]}

    def attach_omise_charge(self, code: str, charge_id: str, qr_url: str) -> dict[str, Any]:
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            for other in data["orders"].values():
                if other.get("omiseChargeId") == charge_id and other["code"] != order["code"]:
                    raise PaymentError("This charge is already linked to another order.", 409, "duplicate_charge")
            order["omiseChargeId"] = charge_id
            order["omiseQrUrl"] = qr_url
            return dict(order)

    def find_order_by_omise(self, charge_id: str) -> dict[str, Any] | None:
        with self.store.read() as data:
            for order in data["orders"].values():
                if order.get("omiseChargeId") == charge_id:
                    return dict(order)
        return None

    def get_order(self, code: str) -> dict[str, Any] | None:
        with self.store.read() as data:
            order = data["orders"].get(str(code).upper())
            return dict(order) if order else None

    def approve_with_omise(self, code: str, charge_id: str) -> dict[str, Any]:
        """Atomically: refuse a charge id used by another order, store it, approve once."""
        with self.store.transaction() as data:
            order = data["orders"].get(str(code).upper())
            if order is None:
                raise PaymentError("Order not found.", 404, "not_found")
            for other in data["orders"].values():
                if other.get("omiseChargeId") == charge_id and other["code"] != order["code"]:
                    raise PaymentError("This charge was already used.", 409, "duplicate_charge")
            if order["status"] == "approved":
                if not order.get("omiseChargeId"):
                    order["omiseChargeId"] = charge_id
                v = self._visitor(data, order["visitor"])
                return {"order": dict(order), "alreadyApproved": True, "credits": v["credits"]}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            v = self._visitor(data, order["visitor"])
            v["credits"] += int(order["questions"])
            order.update(status="approved", decidedAt=_now(), omiseChargeId=charge_id)
            return {"order": dict(order), "alreadyApproved": False, "credits": v["credits"]}


    # -- The Cue: free draws, at most the_cue.DAILY_LIMIT per Bangkok day ------
    def cue_used(self, keys: list[str], today: date) -> int:
        with self.store.read() as data:
            rows = data.get("cueDraws", {})
            return _cue_used_from([(rows.get(k) or {}) for k in keys], today)

    def cue_take(self, keys: list[str], today: date, limit: int) -> int:
        """Count one draw against every key, or raise 429 when any key is at the limit.
        Returns the number used today after this draw (the highest across keys)."""
        with self.store.transaction() as data:
            rows = data.setdefault("cueDraws", {})
            used = _cue_used_from([(rows.get(k) or {}) for k in keys], today)
            if used >= limit:
                raise PaymentError(the_cue.LIMIT_MESSAGE_TH, 429, "cue_limit")
            for k in keys:
                row = rows.get(k) or {}
                prev = int(row.get("used", 0)) if str(row.get("day", "")) == today.isoformat() else 0
                rows[k] = {"day": today.isoformat(), "used": prev + 1}
            # Drop stale days so the file stays small.
            if len(rows) > 5000:
                for k in [k for k, v in rows.items() if str(v.get("day", "")) != today.isoformat()]:
                    rows.pop(k, None)
            return used + 1


def public_order(order: dict[str, Any]) -> dict[str, Any]:
    out = {k: order[k] for k in ("code", "price", "questions", "bonus", "status", "createdAt", "decidedAt")}
    out["slipStatus"] = order.get("slipStatus")
    return out


def admin_token_ok(given: str | None) -> bool | None:
    """True/False for a match; None when ADMIN_TOKEN is not configured."""
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected:
        return None
    return hmac.compare_digest((given or "").encode("utf-8"), expected.encode("utf-8"))


# Backwards-compatible name: the JSON implementation.
JsonCreditService = CreditService


# ---------------------------------------------------------------------------
# Postgres store (used when DATABASE_URL is set)
# ---------------------------------------------------------------------------
_VENDOR = Path(__file__).resolve().parent / "vendor"


def _import_pg8000():
    try:
        import pg8000.dbapi  # type: ignore
    except ImportError:
        import sys

        if str(_VENDOR) not in sys.path:
            sys.path.append(str(_VENDOR))  # pure-Python copy shipped in the repo
        import pg8000.dbapi  # type: ignore
    _allow_server_scram_iterations()
    return pg8000.dbapi


def _allow_server_scram_iterations() -> None:
    """Accept whatever SCRAM iteration count the server chose, like libpq/psql.

    scramp rejects servers that use fewer than 4096 iterations, and some
    hosted Postgres roles (e.g. on Neon) are set up with fewer, which made the
    login fail with "The value must not be < 4096". The count is the server's
    own choice for its stored verifier, so the client accepting it does not
    weaken the TLS-protected connection.
    """
    try:
        import scramp.core as scramp_core  # type: ignore
    except ImportError:
        return
    cls = getattr(scramp_core, "IterationCount", None)
    if cls is not None and getattr(cls, "MIN_ITERATION_COUNT", 1) > 1:
        cls.MIN_ITERATION_COUNT = 1


class DatabaseConfigError(Exception):
    """Raised with a message that never contains the URL or password."""


def normalize_database_url(raw: str) -> str:
    """Forgive common copy-paste wrappers, e.g. Neon's  psql 'postgresql://...'  snippet."""
    url = (raw or "").strip()
    for _ in range(3):
        before = url
        if url.upper().startswith("DATABASE_URL="):
            url = url[len("DATABASE_URL="):].strip()
        if url.lower().startswith("psql "):
            url = url[5:].strip()
        if len(url) >= 2 and url[0] == url[-1] and url[0] in "'\"":
            url = url[1:-1].strip()
        if url == before:
            break
    if not url.lower().startswith(("postgresql://", "postgres://")):
        # Still wrapped in other text (a label, a command, an env line...):
        # take the first postgres URL out of it.
        m = re.search(r"postgres(?:ql)?://[^\s'\"]+", url, flags=re.IGNORECASE)
        if m:
            NORMALIZE_NOTES.append(
                f"DATABASE_URL had {m.start()} extra characters before the URL"
                f" and {len(url) - m.end()} after it; used only the postgresql:// part."
            )
            url = m.group(0)
    return url


NORMALIZE_NOTES: list[str] = []


def describe_bad_database_url(raw: str) -> str:
    """Explain why a value is not a postgres URL without echoing it."""
    v = (raw or "").strip()
    low = v.lower()
    if not v:
        return "DATABASE_URL is empty."
    if low.startswith("jdbc:"):
        return "DATABASE_URL looks like a JDBC URL (starts with jdbc:); use the postgresql:// form."
    if low.startswith(("host=", "dbname=", "user=")):
        return "DATABASE_URL looks like a key=value connection string, not a postgresql:// URL."
    if "postgresql://" in low or "postgres://" in low:
        return "DATABASE_URL has extra text before postgresql:// (e.g. a command or label); paste only the URL."
    if "://" in v:
        return "DATABASE_URL uses a different scheme; it must start with postgresql:// or postgres://."
    return f"DATABASE_URL is not a URL (no postgresql:// prefix; value is {len(v)} characters long)."


def parse_database_url(url: str) -> dict[str, Any]:
    from urllib.parse import parse_qs, unquote, urlsplit

    raw = url
    url = normalize_database_url(url)
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise DatabaseConfigError("DATABASE_URL could not be parsed.") from exc
    if parts.scheme not in ("postgres", "postgresql"):
        raise DatabaseConfigError(describe_bad_database_url(raw))
    try:
        port = parts.port or 5432
    except ValueError as exc:
        raise DatabaseConfigError("DATABASE_URL has an invalid port.") from exc
    if not parts.hostname:
        raise DatabaseConfigError("DATABASE_URL has no host.")
    if not parts.username:
        raise DatabaseConfigError("DATABASE_URL has no user name.")
    database = unquote(parts.path.lstrip("/")) or "postgres"
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    # Render internal hostnames have no dot and do not use TLS; external hosts (Neon etc.) keep "require".
    sslmode = query.get("sslmode", "disable" if "." not in parts.hostname else "require")
    if sslmode == "prefer":
        sslmode = "require"
    if sslmode not in ("disable", "require", "verify-ca", "verify-full", "prefer"):
        raise DatabaseConfigError("DATABASE_URL has an unsupported sslmode.")
    return {
        "host": parts.hostname,
        "port": port,
        "user": unquote(parts.username),
        "password": unquote(parts.password) if parts.password is not None else None,
        "database": database,
        "sslmode": sslmode,
    }


SCHEMA = """
CREATE TABLE IF NOT EXISTS moon_visitors (
    id          TEXT PRIMARY KEY,
    credits     INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
    free_used   BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS moon_orders (
    code        TEXT PRIMARY KEY,
    visitor     TEXT NOT NULL,
    price       INTEGER NOT NULL,
    questions   INTEGER NOT NULL,
    bonus       INTEGER NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS moon_orders_status_idx ON moon_orders (status, created_at DESC);
CREATE INDEX IF NOT EXISTS moon_orders_visitor_idx ON moon_orders (visitor, created_at DESC);
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_status TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_note TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_summary TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_trans_ref TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS slip_checked_at TIMESTAMPTZ;
CREATE UNIQUE INDEX IF NOT EXISTS moon_orders_slip_ref_idx ON moon_orders (slip_trans_ref) WHERE slip_trans_ref IS NOT NULL;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS omise_charge_id TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS omise_qr_url TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS moon_orders_omise_charge_idx ON moon_orders (omise_charge_id) WHERE omise_charge_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS moon_users (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL,
    username_key TEXT NOT NULL UNIQUE,
    password     TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    password_changed_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS moon_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES moon_users (id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS moon_sessions_user_idx ON moon_sessions (user_id);
ALTER TABLE moon_visitors ADD COLUMN IF NOT EXISTS merged_into TEXT;
ALTER TABLE moon_users ADD COLUMN IF NOT EXISTS birth_date TEXT;
ALTER TABLE moon_users ADD COLUMN IF NOT EXISTS birth_time TEXT;
ALTER TABLE moon_users ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ;
ALTER TABLE moon_orders ADD COLUMN IF NOT EXISTS revoked_credits INTEGER;
ALTER TABLE moon_orders DROP CONSTRAINT IF EXISTS moon_orders_status_check;
ALTER TABLE moon_orders ADD CONSTRAINT moon_orders_status_check CHECK (status IN ('pending', 'approved', 'rejected', 'expired'));
CREATE TABLE IF NOT EXISTS moon_feedback (
    id          TEXT PRIMARY KEY,
    message     TEXT NOT NULL,
    lang        TEXT NOT NULL DEFAULT 'th',
    page        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE moon_feedback ADD COLUMN IF NOT EXISTS sender_email TEXT;
CREATE INDEX IF NOT EXISTS moon_feedback_created_idx ON moon_feedback (created_at DESC);
CREATE TABLE IF NOT EXISTS moon_reservations (
    job_id      TEXT PRIMARY KEY,
    visitor     TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('paid', 'free')),
    cost        INTEGER NOT NULL,
    state       TEXT NOT NULL CHECK (state IN ('reserved', 'charged', 'delivered', 'refunded')),
    deadline    TIMESTAMPTZ NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS moon_reservations_open_idx ON moon_reservations (state, deadline);
CREATE TABLE IF NOT EXISTS moon_daily_draws (
    identity    TEXT PRIMARY KEY,
    day         DATE NOT NULL,
    card_id     TEXT NOT NULL,
    reversed    BOOLEAN NOT NULL,
    drawn_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS moon_checkins (
    user_id     TEXT NOT NULL REFERENCES moon_users (id) ON DELETE CASCADE,
    day         DATE NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS moon_streak_grants (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES moon_users (id) ON DELETE CASCADE,
    day         DATE NOT NULL,
    credits     INTEGER NOT NULL CHECK (credits > 0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, day)
);
CREATE INDEX IF NOT EXISTS moon_streak_grants_created_idx ON moon_streak_grants (created_at DESC);
ALTER TABLE moon_visitors ADD COLUMN IF NOT EXISTS has_read BOOLEAN NOT NULL DEFAULT FALSE;
CREATE TABLE IF NOT EXISTS moon_reviews (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES moon_users (id) ON DELETE CASCADE,
    url         TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS moon_reviews_status_idx ON moon_reviews (status, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS moon_reviews_one_live
    ON moon_reviews (user_id) WHERE status IN ('pending', 'approved');
CREATE TABLE IF NOT EXISTS moon_siamsee_pending (
    owner       TEXT PRIMARY KEY,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS moon_cue_draws (
    identity    TEXT PRIMARY KEY,
    day         DATE NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0)
);
"""


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="seconds")
    return str(value)


class PostgresCreditService:
    """Same public methods and guarantees as CreditService, backed by Postgres.

    One connection guarded by a lock (the site is a single small process);
    it reconnects once if the server dropped an idle connection.
    """

    kind = "postgres"
    ORDER_COLS = ("code, visitor, price, questions, bonus, status, created_at, decided_at, "
                  "slip_attempts, slip_status, slip_note, slip_summary, slip_trans_ref, slip_checked_at, "
                  "revoked_at, revoked_credits, omise_charge_id, omise_qr_url")
    NCOLS = 18

    def __init__(self, url: str):
        self.cfg = parse_database_url(url)
        self.dbapi = _import_pg8000()
        self._lock = threading.RLock()
        self._pool_cv = threading.Condition()
        self._idle: list = []
        self._open = 0
        with self._tx() as cur:
            for stmt in [s for s in SCHEMA.split(";") if s.strip()]:
                cur.execute(stmt)

    # -- connection handling ------------------------------------------------
    def _connect(self):
        import ssl as _ssl

        cfg = self.cfg
        ssl_context = None
        if cfg["sslmode"] != "disable":
            ssl_context = _ssl.create_default_context()
        try:
            conn = self.dbapi.connect(
                host=cfg["host"], port=cfg["port"], user=cfg["user"], password=cfg["password"],
                database=cfg["database"], ssl_context=ssl_context, timeout=15,
                application_name="ask-the-moon",
            )
        except Exception as exc:  # never include the URL; pg8000 messages do not contain it
            hint = ""
            if "28P01" in str(exc):
                pw = cfg.get("password")
                if not pw:
                    hint = " Hint: the URL has no password."
                elif set(pw) <= set("*•●x") or "****" in pw:
                    hint = " Hint: the password in the URL looks masked (asterisks/dots); copy it with the password revealed."
                else:
                    hint = " Hint: the password does not match this role; reset or re-copy it in Neon."
            raise DatabaseConfigError(
                f"Could not connect to Postgres ({type(exc).__name__}: {_safe_msg(exc, cfg)}){hint}"
            ) from None
        conn.autocommit = False
        return conn

    IDLE_PING_SECONDS = 30
    POOL_MAX = 8

    def _ensure_conn(self) -> None:
        """Kept for compatibility: make sure at least one pooled connection works."""
        conn = self._checkout()
        self._checkin(conn, ok=True)

    def _checkout(self):
        """Take an idle pooled connection (pinging it if stale) or open a new one.

        Each request gets its own connection, so one slow query no longer
        blocks every other customer behind a single shared connection.
        """
        import time

        while True:
            with self._pool_cv:
                while not self._idle and self._open >= self.POOL_MAX:
                    if not self._pool_cv.wait(timeout=20):
                        raise DatabaseConfigError("Database is busy, please try again.")
                if self._idle:
                    conn, last = self._idle.pop()
                else:
                    self._open += 1
                    conn, last = None, 0.0
            if conn is None:
                try:
                    return self._connect()
                except BaseException:
                    with self._pool_cv:
                        self._open -= 1
                        self._pool_cv.notify()
                    raise
            if time.monotonic() - last <= self.IDLE_PING_SECONDS:
                return conn
            try:
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchall()
                conn.commit()
                return conn
            except Exception:
                self._discard(conn)

    def close(self) -> None:
        with self._pool_cv:
            idle, self._idle = self._idle, []
        for conn, _ in idle:
            self._discard(conn)

    def _discard(self, conn) -> None:
        try:
            conn.close()
        except Exception:
            pass
        with self._pool_cv:
            self._open -= 1
            self._pool_cv.notify()

    def _checkin(self, conn, ok: bool) -> None:
        import time

        if not ok:
            self._discard(conn)
            return
        with self._pool_cv:
            self._idle.append((conn, time.monotonic()))
            self._pool_cv.notify()

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        conn = self._checkout()
        ok = True
        try:
            cur = conn.cursor()
            yield cur
            conn.commit()
        except BaseException as exc:
            try:
                conn.rollback()
            except Exception:
                ok = False
            if isinstance(exc, (self.dbapi.InterfaceError, OSError)):
                ok = False
            raise
        finally:
            self._checkin(conn, ok)

    def _run(self, fn):
        with self._tx() as cur:
            return fn(cur)

    def _order(self, row) -> dict[str, Any]:
        (code, visitor, price, questions, bonus, status, created, decided,
         attempts, slip_status, slip_note, slip_summary, slip_ref, slip_checked, revoked_at, revoked_credits,
         omise_charge_id, omise_qr_url) = row
        try:
            summary = json.loads(slip_summary) if slip_summary else None
        except ValueError:
            summary = None
        return {"code": code, "visitor": visitor, "price": price, "questions": questions, "bonus": bonus,
                "status": status, "createdAt": _iso(created), "decidedAt": _iso(decided),
                "slipAttempts": attempts or 0, "slipStatus": slip_status, "slipNote": slip_note,
                "slipSummary": summary, "slipTransRef": slip_ref, "slipCheckedAt": _iso(slip_checked),
                "revokedAt": _iso(revoked_at), "revokedCredits": revoked_credits,
                "omiseChargeId": omise_charge_id, "omiseQrUrl": omise_qr_url}

    # -- visitors -------------------------------------------------------------
    def balance(self, visitor_id: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT credits, free_used FROM moon_visitors WHERE id = %s", (visitor_id,))
            row = cur.fetchone()
            return {"credits": int(row[0]), "freeAvailable": not row[1]} if row else {"credits": 0, "freeAvailable": True}
        return self._run(fn)

    def reserve_reading(self, visitor_id: str, cost: int = 1) -> str:
        cost = int(cost)

        def fn(cur):
            # One conditional UPDATE: all `cost` credits or none (no partial charge, race-free).
            cur.execute(
                "UPDATE moon_visitors SET credits = credits - %s WHERE id = %s AND credits >= %s RETURNING credits",
                (cost, visitor_id, cost),
            )
            if cur.fetchone():
                return "paid"
            if cost > 1:
                return "short"
            cur.execute(
                "INSERT INTO moon_visitors (id, free_used) VALUES (%s, TRUE) "
                "ON CONFLICT (id) DO UPDATE SET free_used = TRUE WHERE moon_visitors.free_used = FALSE "
                "RETURNING id",
                (visitor_id,),
            )
            if cur.fetchone():
                return "free"
            return None
        kind = self._run(fn)
        if kind == "short":
            raise PaymentError(f"This reading needs {cost} question credits.", status=402,
                               code="not_enough_credits")
        if kind is None:
            raise PaymentError("No question credits left.", status=402, code="no_credits")
        return kind

    # -- siamsee: 1 credit = 2 draws; the unused 2nd draw is kept server-side ------
    def siamsee_state(self, owner: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (owner,))
            row = cur.fetchone()
            cur.execute("SELECT 1 FROM moon_siamsee_pending WHERE owner = %s", (owner,))
            return {"credits": int(row[0]) if row else 0, "pendingDraw": cur.fetchone() is not None}
        return self._run(fn)

    def siamsee_take_draw(self, owner: str) -> dict[str, Any]:
        """Use the pending 2nd draw if there is one; otherwise take exactly 1 credit and
        grant the 2nd draw. Raises 402 (nothing changes) when there is no credit.
        A per-owner advisory lock serializes concurrent draws (double taps, several tabs),
        so one credit can never pay for more than 2 draws and the balance never goes negative."""
        def fn(cur):
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-siamsee:" + owner,))
            cur.execute("DELETE FROM moon_siamsee_pending WHERE owner = %s RETURNING owner", (owner,))
            if cur.fetchone():
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (owner,))
                row = cur.fetchone()
                return {"charged": False, "credits": int(row[0]) if row else 0, "pendingDraw": False}
            cur.execute(
                "UPDATE moon_visitors SET credits = credits - 1 WHERE id = %s AND credits >= 1 RETURNING credits",
                (owner,),
            )
            row = cur.fetchone()
            if not row:
                return None
            cur.execute("INSERT INTO moon_siamsee_pending (owner) VALUES (%s)", (owner,))
            return {"charged": True, "credits": int(row[0]), "pendingDraw": True}
        result = self._run(fn)
        if result is None:
            raise PaymentError("No question credits left.", status=402, code="no_credits")
        return result

    def release_reading(self, visitor_id: str, kind: str, cost: int = 1) -> None:
        def fn(cur):
            if kind == "paid":
                cur.execute("UPDATE moon_visitors SET credits = credits + %s WHERE id = %s", (int(cost), visitor_id))
            elif kind == "free":
                cur.execute("UPDATE moon_visitors SET free_used = FALSE WHERE id = %s", (visitor_id,))
        self._run(fn)

    # -- reading jobs (billing metadata only; never the reading text) -----------------
    def reserve_job(self, job_id: str, visitor_id: str, cost: int, now: float | None = None) -> dict[str, Any]:
        cost = int(cost)

        def fn(cur):
            # Serialize per job id so a retried request can never reserve twice.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-job:" + job_id,))
            cur.execute("SELECT visitor, kind, cost, state FROM moon_reservations WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if row:
                if row[0] != visitor_id:
                    return "conflict", None
                return "existing", {"created": False, "state": row[3], "kind": row[1], "cost": row[2]}
            cur.execute(
                "UPDATE moon_visitors SET credits = credits - %s WHERE id = %s AND credits >= %s RETURNING credits",
                (cost, visitor_id, cost),
            )
            kind = "paid" if cur.fetchone() else None
            if kind is None and cost > 1:
                return "short", None
            if kind is None:
                cur.execute(
                    "INSERT INTO moon_visitors (id, free_used) VALUES (%s, TRUE) "
                    "ON CONFLICT (id) DO UPDATE SET free_used = TRUE WHERE moon_visitors.free_used = FALSE "
                    "RETURNING id",
                    (visitor_id,),
                )
                if not cur.fetchone():
                    return "none", None
                kind = "free"
            cur.execute(
                "INSERT INTO moon_reservations (job_id, visitor, kind, cost, state, deadline) "
                "VALUES (%s, %s, %s, %s, 'reserved', now() + make_interval(secs => %s))",
                (job_id, visitor_id, kind, cost, float(RESERVE_RUN_SECONDS)),
            )
            return "ok", {"created": True, "state": "reserved", "kind": kind, "cost": cost}
        status, out = self._run(fn)
        if status == "conflict":
            raise PaymentError("This job id is already in use.", 409, "job_conflict")
        if status == "short":
            raise PaymentError(f"This reading needs {cost} question credits.", status=402,
                               code="not_enough_credits")
        if status == "none":
            raise PaymentError("No question credits left.", status=402, code="no_credits")
        return out

    def reservation(self, job_id: str) -> dict[str, Any] | None:
        def fn(cur):
            cur.execute("SELECT visitor, kind, cost, state, extract(epoch FROM deadline), "
                        "extract(epoch FROM updated_at) FROM moon_reservations WHERE job_id = %s", (job_id,))
            r = cur.fetchone()
            if not r:
                return None
            return {"jobId": job_id, "visitor": r[0], "kind": r[1], "cost": r[2], "state": r[3],
                    "deadline": float(r[4]), "updatedAt": float(r[5])}
        return self._run(fn)

    def advance_reservation(self, job_id: str, from_state: str, to_state: str,
                            deadline_in: float | None = None, now: float | None = None) -> bool:
        def fn(cur):
            if deadline_in is None:
                cur.execute("UPDATE moon_reservations SET state = %s, updated_at = now() "
                            "WHERE job_id = %s AND state = %s RETURNING job_id", (to_state, job_id, from_state))
            else:
                cur.execute("UPDATE moon_reservations SET state = %s, updated_at = now(), "
                            "deadline = now() + make_interval(secs => %s) "
                            "WHERE job_id = %s AND state = %s RETURNING job_id",
                            (to_state, float(deadline_in), job_id, from_state))
            return cur.fetchone() is not None
        return self._run(fn)

    @staticmethod
    def _refund_in_tx(cur, where_sql: str, params: tuple) -> list[str]:
        """Flip matching open reservations to refunded and return their credits, in one transaction."""
        cur.execute(
            "UPDATE moon_reservations SET state = 'refunded', updated_at = now() "
            f"WHERE state IN ('reserved', 'charged') AND {where_sql} RETURNING job_id, visitor, kind, cost",
            params,
        )
        rows = cur.fetchall()
        for _job, visitor, kind, cost in rows:
            if kind == "paid":
                cur.execute("UPDATE moon_visitors SET credits = credits + %s WHERE id = %s", (int(cost), visitor))
            elif kind == "free":
                cur.execute("UPDATE moon_visitors SET free_used = FALSE WHERE id = %s", (visitor,))
        return [r[0] for r in rows]

    def refund_reservation(self, job_id: str, from_states: tuple[str, ...] = OPEN_JOB_STATES,
                           now: float | None = None) -> bool:
        states = [s for s in from_states if s in OPEN_JOB_STATES]
        if not states:
            return False

        def fn(cur):
            marks = ", ".join(["%s"] * len(states))
            cur.execute(
                f"UPDATE moon_reservations SET state = 'refunded', updated_at = now() "
                f"WHERE job_id = %s AND state IN ({marks}) RETURNING visitor, kind, cost",
                (job_id, *states),
            )
            row = cur.fetchone()
            if not row:
                return False
            visitor, kind, cost = row
            if kind == "paid":
                cur.execute("UPDATE moon_visitors SET credits = credits + %s WHERE id = %s", (int(cost), visitor))
            elif kind == "free":
                cur.execute("UPDATE moon_visitors SET free_used = FALSE WHERE id = %s", (visitor,))
            return True
        return self._run(fn)

    def refund_due_reservations(self, now: float | None = None) -> list[str]:
        if now is None:
            return self._run(lambda cur: self._refund_in_tx(cur, "deadline <= now()", ()))
        return self._run(lambda cur: self._refund_in_tx(cur, "deadline <= to_timestamp(%s)", (float(now),)))

    def purge_reservations(self, older_than: float = JOB_ROW_KEEP_SECONDS, now: float | None = None) -> int:
        def fn(cur):
            clock = "now()" if now is None else "to_timestamp(%s)"
            params = (float(older_than),) if now is None else (float(now), float(older_than))
            cur.execute("DELETE FROM moon_reservations WHERE state IN ('delivered', 'refunded') "
                        f"AND updated_at < {clock} - make_interval(secs => %s)", params)
            return max(0, cur.rowcount or 0)
        return self._run(fn)

    # -- orders ---------------------------------------------------------------
    def create_order(self, visitor_id: str, amount: Any) -> dict[str, Any]:
        pkg = package_for_amount(amount)

        def fn(cur):
            # Serialize order creation per visitor so the reuse check is race-free.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-order:" + visitor_id,))
            cur.execute(
                f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE visitor = %s AND status = 'pending'",
                (visitor_id,),
            )
            mine = [self._order(r) for r in cur.fetchall()]
            for o in mine:
                if o["price"] == pkg["price"] and int(o["questions"]) == int(pkg["questions"]):
                    return o
            cur.execute("SELECT count(*) FROM moon_orders WHERE status = 'pending'")
            total = int(cur.fetchone()[0])
            if len(mine) >= MAX_PENDING_PER_VISITOR or total >= MAX_PENDING_TOTAL:
                raise PaymentError("Too many pending orders. Please wait for approval.", 429, "too_many")
            while True:
                code = "M" + "".join(secrets.choice(ORDER_ALPHABET) for _ in range(5))
                cur.execute(
                    "INSERT INTO moon_orders (code, visitor, price, questions, bonus, status) "
                    "VALUES (%s, %s, %s, %s, %s, 'pending') ON CONFLICT (code) DO NOTHING "
                    f"RETURNING {self.ORDER_COLS}",
                    (code, visitor_id, pkg["price"], pkg["questions"], pkg["bonus"]),
                )
                row = cur.fetchone()
                if row:
                    return self._order(row)
        return self._run(fn)

    def visitor_orders(self, visitor_id: str, limit: int = 10) -> list[dict[str, Any]]:
        def fn(cur):
            cur.execute(
                f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE visitor = %s ORDER BY created_at DESC LIMIT %s",
                (visitor_id, limit),
            )
            return [self._order(r) for r in cur.fetchall()]
        return self._run(fn)

    def expire_stale_orders(self, minutes: int | None = None) -> tuple[int, list[dict[str, Any]]]:
        """Hard-delete stale unpaid orders that never got a slip. Leftover expired rows
        with no slip are deleted too. If a stale/expired row has a slip or transRef, it
        is moved to rejected (not deleted) so the admin can still review it. Never
        touches credits, approved orders, or revoked orders."""
        minutes = order_expire_minutes() if minutes is None else minutes
        def fn(cur):
            no_slip = (
                "slip_attempts = 0 AND slip_status IS NULL "
                "AND slip_trans_ref IS NULL AND slip_note IS NULL "
                "AND slip_summary IS NULL AND omise_charge_id IS NULL"
            )
            has_slip = (
                "(slip_attempts > 0 OR slip_status IS NOT NULL "
                "OR slip_trans_ref IS NOT NULL OR slip_note IS NOT NULL "
                "OR slip_summary IS NOT NULL OR omise_charge_id IS NOT NULL)"
            )
            # Leftover expired rows with a slip are listed and moved to rejected.
            # Pending orders that already have a slip stay pending for review.
            cur.execute(
                "UPDATE moon_orders SET status = 'rejected', "
                "decided_at = COALESCE(decided_at, now()) "
                "WHERE status = 'expired' AND revoked_at IS NULL "
                f"AND {has_slip} "
                "RETURNING code, price",
            )
            kept = [{"code": r[0], "price": r[1]} for r in cur.fetchall()]
            cur.execute(
                "DELETE FROM moon_orders "
                "WHERE revoked_at IS NULL AND "
                f"{no_slip} AND ("
                "status = 'expired' OR (status = 'pending' AND %s > 0 "
                "AND created_at < now() - make_interval(mins => %s)))",
                (int(minutes), int(minutes)),
            )
            deleted = max(0, cur.rowcount or 0)
            return deleted, kept
        return self._run(fn)

    def purge_old_rejected(self, days: int | None = None) -> int:
        """Hard-delete unpaid rejected orders older than `days`. Never deletes approved,
        revoked, or any order that recorded a slip transRef."""
        days = REJECT_RETAIN_DAYS if days is None else days
        if days <= 0:
            return 0
        def fn(cur):
            cur.execute(
                "DELETE FROM moon_orders "
                "WHERE status = 'rejected' AND revoked_at IS NULL AND slip_trans_ref IS NULL "
                "AND omise_charge_id IS NULL "
                "AND decided_at IS NOT NULL AND decided_at < now() - make_interval(days => %s)",
                (int(days),),
            )
            return max(0, cur.rowcount or 0)
        return self._run(fn)

    def housekeep_orders(self) -> dict[str, Any]:
        deleted_stale, kept_rejected = self.expire_stale_orders()
        return {
            "deletedStale": deleted_stale,
            "deletedRejected": self.purge_old_rejected(),
            "keptRejected": kept_rejected,
        }

    def list_orders(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        try:
            self.housekeep_orders()
        except Exception as exc:  # expiry is housekeeping; never break the admin list
            print(f"Order expiry skipped ({type(exc).__name__})", flush=True)
        def fn(cur):
            cols = ", ".join("o." + c.strip() for c in self.ORDER_COLS.split(","))
            sql = (f"SELECT {cols}, COALESCE(v.credits, 0), u.username, u.email FROM moon_orders o "
                   "LEFT JOIN moon_visitors v ON v.id = o.visitor "
                   "LEFT JOIN moon_users u ON u.id = o.visitor ")
            params: tuple = ()
            if status:
                sql += "WHERE o.status = %s "
                params = (status,)
            sql += "ORDER BY o.created_at DESC LIMIT %s"
            cur.execute(sql, params + (limit,))
            out = []
            for r in cur.fetchall():
                o = self._order(r[: self.NCOLS])
                o["visitorCredits"] = int(r[self.NCOLS])
                o["username"] = r[self.NCOLS + 1]
                o["email"] = r[self.NCOLS + 2]
                out.append(o)
            return out
        return self._run(fn)

    def approve(self, code: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            if order["status"] == "approved":
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (order["visitor"],))
                r = cur.fetchone()
                return {"order": order, "alreadyApproved": True, "credits": int(r[0]) if r else 0}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            cur.execute(
                "INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET credits = moon_visitors.credits + EXCLUDED.credits "
                "RETURNING credits",
                (order["visitor"], int(order["questions"])),
            )
            credits_now = int(cur.fetchone()[0])
            cur.execute(
                f"UPDATE moon_orders SET status = 'approved', decided_at = now() WHERE code = %s RETURNING {self.ORDER_COLS}",
                (order["code"],),
            )
            return {"order": self._order(cur.fetchone()), "alreadyApproved": False, "credits": credits_now}
        return self._run(fn)

    def reject(self, code: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            if order["status"] == "rejected":
                return {"order": order}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be rejected.", 409, "not_pending")
            cur.execute(
                f"UPDATE moon_orders SET status = 'rejected', decided_at = now() WHERE code = %s RETURNING {self.ORDER_COLS}",
                (order["code"],),
            )
            return {"order": self._order(cur.fetchone())}
        return self._run(fn)

    def revoke(self, code: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            cur.execute("SELECT COALESCE(merged_into, id) FROM moon_visitors WHERE id = %s", (order["visitor"],))
            r = cur.fetchone()
            wallet = r[0] if r else order["visitor"]
            if order["revokedAt"]:
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (wallet,))
                r = cur.fetchone()
                return {"order": order, "alreadyRevoked": True, "removed": 0, "credits": int(r[0]) if r else 0}
            if order["status"] != "approved":
                raise PaymentError("Only approved orders can be revoked.", 409, "not_approved")
            cur.execute("SELECT credits FROM moon_visitors WHERE id = %s FOR UPDATE", (wallet,))
            r = cur.fetchone()
            have = max(0, int(r[0])) if r else 0
            removed = min(int(order["questions"]), have)
            if r:
                cur.execute("UPDATE moon_visitors SET credits = credits - %s WHERE id = %s", (removed, wallet))
            cur.execute(
                "UPDATE moon_orders SET status = 'rejected', revoked_at = now(), revoked_credits = %s "
                f"WHERE code = %s RETURNING {self.ORDER_COLS}",
                (removed, order["code"]),
            )
            return {"order": self._order(cur.fetchone()), "alreadyRevoked": False, "removed": removed,
                    "credits": have - removed}
        return self._run(fn)


    # -- accounts ---------------------------------------------------------------
    def create_user(self, user_id: str, username: str, password_record: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute(
                "INSERT INTO moon_users (id, username, username_key, password) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (username_key) DO NOTHING RETURNING id",
                (user_id, username, username.lower(), password_record),
            )
            if cur.fetchone() is None:
                raise PaymentError("That username is taken.", 409, "username_taken")
            cur.execute("INSERT INTO moon_visitors (id) VALUES (%s) ON CONFLICT (id) DO NOTHING", (user_id,))
            return {"id": user_id, "username": username}
        return self._run(fn)

    def find_user(self, username: str) -> dict[str, Any] | None:
        def fn(cur):
            cur.execute("SELECT id, username, password FROM moon_users WHERE username_key = %s",
                        (username.strip().lower(),))
            r = cur.fetchone()
            return {"id": r[0], "username": r[1], "password": r[2]} if r else None
        return self._run(fn)

    def set_password(self, user_id: str, password_record: str) -> None:
        self._run(lambda cur: cur.execute(
            "UPDATE moon_users SET password = %s, password_changed_at = now() WHERE id = %s",
            (password_record, user_id)))

    def create_session(self, user_id: str, token_hash: str, expires_at: datetime) -> None:
        def fn(cur):
            cur.execute("DELETE FROM moon_sessions WHERE expires_at < now()")
            cur.execute("INSERT INTO moon_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                        (token_hash, user_id, expires_at))
        self._run(fn)

    def session_user(self, token_hash: str) -> dict[str, Any] | None:
        def fn(cur):
            cur.execute(
                "SELECT u.id, u.username, u.email, u.birth_date, u.birth_time FROM moon_sessions s "
                "JOIN moon_users u ON u.id = s.user_id "
                "WHERE s.token_hash = %s AND s.expires_at > now()", (token_hash,))
            r = cur.fetchone()
            return {"id": r[0], "username": r[1], "email": r[2],
                    "birthDate": r[3], "birthTime": r[4]} if r else None
        return self._run(fn)

    def upsert_google_user(self, sub: str, email: str, new_id: str) -> dict[str, Any]:
        key = GOOGLE_KEY_PREFIX + sub

        def fn(cur):
            cur.execute(
                "INSERT INTO moon_users (id, username, username_key, password, email) VALUES (%s, %s, %s, '!google', %s) "
                "ON CONFLICT (username_key) DO UPDATE SET email = EXCLUDED.email, username = EXCLUDED.email "
                "RETURNING id, (xmax = 0)", (new_id, email, key, email))
            uid, created = cur.fetchone()
            cur.execute("INSERT INTO moon_visitors (id) VALUES (%s) ON CONFLICT (id) DO NOTHING", (uid,))
            return {"id": uid, "username": email, "created": bool(created)}
        return self._run(fn)

    def list_users(self) -> list[dict[str, Any]]:
        today = moon_daily.bangkok_today()

        def fn(cur):
            cur.execute("SELECT u.id, u.username, u.email, u.username_key, COALESCE(v.credits, 0), "
                        "COALESCE(v.free_used, FALSE), u.created_at FROM moon_users u "
                        "LEFT JOIN moon_visitors v ON v.id = u.id "
                        "ORDER BY u.created_at DESC LIMIT 2000")
            rows = cur.fetchall()
            cur.execute("SELECT user_id, day FROM moon_checkins")
            by_user: dict[str, set[date]] = {}
            for uid, day in cur.fetchall():
                by_user.setdefault(uid, set()).add(moon_daily.as_date(day))
            cur.execute("SELECT user_id, COALESCE(SUM(credits), 0) FROM moon_streak_grants GROUP BY user_id")
            granted = {uid: int(total) for uid, total in cur.fetchall()}
            return [{"username": r[1], "email": r[2],
                     "kind": "google" if r[3].startswith(GOOGLE_KEY_PREFIX) else "password",
                     "credits": int(r[4]), "freeUsed": bool(r[5]), "createdAt": _iso(r[6]),
                     "streak": moon_daily.streak_length(by_user.get(r[0], set()), today),
                     "streakCredits": granted.get(r[0], 0)} for r in rows]
        return self._run(fn)

    def daily_card(self, identity: str, user_id: str | None = None, visitor_id: str | None = None,
                   today: date | None = None, create: bool = False, draw_fn=None) -> dict[str, Any]:
        """Same contract as CreditService.daily_card, in one transaction."""
        if not isinstance(identity, str) or not identity:
            raise ValueError("Missing visitor id.")
        today = today or moon_daily.bangkok_today()
        draw_fn = draw_fn or moon_daily.draw_one

        def fn(cur):
            # Lock identity and account in a stable order so two devices cannot grant twice.
            for key in sorted({k for k in (identity, user_id) if k}):
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-daily:" + key,))
            card_id, rev = self._daily_row(cur, identity, today)
            if card_id is None and visitor_id and visitor_id != identity:
                other_id, other_rev = self._daily_row(cur, visitor_id, today)
                if other_id is not None:
                    card_id, rev = other_id, other_rev
                    self._save_daily(cur, identity, today, card_id, rev)
            if card_id is None and create:
                card_id, rev = draw_fn()
                rev = bool(rev)
                self._save_daily(cur, identity, today, card_id, rev)
            if card_id is not None and visitor_id and visitor_id != identity:
                self._save_daily(cur, visitor_id, today, card_id, rev)
            days: set[date] = set()
            granted = False
            granted_today = False
            balance = None
            if user_id:
                if card_id is not None:
                    cur.execute(
                        "INSERT INTO moon_checkins (user_id, day) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (user_id, today),
                    )
                cur.execute("SELECT day FROM moon_checkins WHERE user_id = %s", (user_id,))
                days = {moon_daily.as_date(r[0]) for r in cur.fetchall()}
                cur.execute("SELECT COUNT(*) FROM moon_streak_grants WHERE user_id = %s", (user_id,))
                grants_already = int(cur.fetchone()[0])
                if card_id is not None and moon_daily.grant_due(days, today, grants_already=grants_already):
                    cur.execute(
                        "INSERT INTO moon_streak_grants (id, user_id, day, credits) VALUES (%s, %s, %s, %s) "
                        "ON CONFLICT (user_id, day) DO NOTHING RETURNING id",
                        (moon_daily.new_grant_id(), user_id, today, moon_daily.REWARD),
                    )
                    if cur.fetchone():
                        cur.execute(
                            "INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                            "ON CONFLICT (id) DO UPDATE SET credits = moon_visitors.credits + EXCLUDED.credits",
                            (user_id, moon_daily.REWARD),
                        )
                        granted = True
                    granted_today = True
                else:
                    cur.execute("SELECT 1 FROM moon_streak_grants WHERE user_id = %s AND day = %s", (user_id, today))
                    granted_today = cur.fetchone() is not None
                cur.execute("SELECT credits, free_used FROM moon_visitors WHERE id = %s", (user_id,))
                row = cur.fetchone()
                balance = {"credits": int(row[0]) if row else 0,
                           "freeAvailable": (not row[1]) if row else True}
            streak = moon_daily.streak_payload(days, today, signed_in=bool(user_id), granted_today=granted_today)
            return moon_daily.public_result(today, card_id, bool(rev), streak, granted, balance)
        return self._run(fn)

    @staticmethod
    def _daily_row(cur, identity: str, today: date) -> tuple[str | None, bool]:
        cur.execute("SELECT day, card_id, reversed FROM moon_daily_draws WHERE identity = %s", (identity,))
        row = cur.fetchone()
        if row is None or moon_daily.as_date(row[0]) != today:
            return None, False
        return row[1], bool(row[2])

    @staticmethod
    def _save_daily(cur, identity: str, today: date, card_id: str, reversed_: bool) -> None:
        cur.execute(
            "INSERT INTO moon_daily_draws (identity, day, card_id, reversed) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (identity) DO UPDATE SET day = EXCLUDED.day, card_id = EXCLUDED.card_id, "
            "reversed = EXCLUDED.reversed, drawn_at = now()",
            (identity, today, card_id, bool(reversed_)),
        )

    def list_streak_grants(self, limit: int = 100) -> list[dict[str, Any]]:
        def fn(cur):
            cur.execute(
                "SELECT g.id, g.day, g.credits, g.created_at, u.username, u.email "
                "FROM moon_streak_grants g JOIN moon_users u ON u.id = g.user_id "
                "ORDER BY g.created_at DESC LIMIT %s",
                (int(limit),),
            )
            return [{"id": r[0], "day": moon_daily.as_date(r[1]).isoformat(), "credits": int(r[2]),
                     "createdAt": _iso(r[3]), "username": r[4], "email": r[5]} for r in cur.fetchall()]
        return self._run(fn)

    def note_reading_completed(self, visitor_id: str) -> None:
        if not visitor_id:
            return

        def fn(cur):
            cur.execute(
                "INSERT INTO moon_visitors (id, has_read) VALUES (%s, TRUE) "
                "ON CONFLICT (id) DO UPDATE SET has_read = TRUE",
                (visitor_id,),
            )
        self._run(fn)

    def has_completed_reading(self, visitor_id: str) -> bool:
        def fn(cur):
            cur.execute("SELECT COALESCE(has_read, FALSE), COALESCE(free_used, FALSE) "
                        "FROM moon_visitors WHERE id = %s", (visitor_id,))
            row = cur.fetchone()
            if row and (row[0] or row[1]):
                return True
            cur.execute("SELECT 1 FROM moon_reservations WHERE visitor = %s "
                        "AND state IN ('charged', 'delivered') LIMIT 1", (visitor_id,))
            return cur.fetchone() is not None
        return bool(self._run(fn))

    def _review_from_row(self, row) -> dict[str, Any]:
        return {"id": row[0], "userId": row[1], "url": row[2], "status": row[3],
                "createdAt": _iso(row[4]), "reviewedAt": _iso(row[5])}

    def review_state(self, user_id: str) -> dict[str, Any]:
        eligible = self.has_completed_reading(user_id)

        def fn(cur):
            cur.execute("SELECT id, user_id, url, status, created_at, reviewed_at FROM moon_reviews "
                        "WHERE user_id = %s AND status IN ('pending', 'approved') "
                        "ORDER BY created_at DESC LIMIT 1", (user_id,))
            return cur.fetchone()
        row = self._run(fn)
        live = self._review_from_row(row) if row else None
        return {"eligible": eligible and live is None, "hasReading": eligible,
                "submission": _public_review(live) if live else None}

    def submit_review(self, user_id: str, url: str) -> dict[str, Any]:
        url = clean_review_url(url)
        if not self.has_completed_reading(user_id):
            raise PaymentError(
                "เปิดไพ่อย่างน้อย 1 ครั้งก่อนส่งรีวิว · Open at least one reading first.",
                403, "no_reading")

        def fn(cur):
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-review:" + user_id,))
            cur.execute("SELECT id, user_id, url, status, created_at, reviewed_at FROM moon_reviews "
                        "WHERE user_id = %s AND status IN ('pending', 'approved') LIMIT 1", (user_id,))
            live = cur.fetchone()
            if live:
                return "live", self._review_from_row(live)
            rid = new_review_id()
            cur.execute(
                "INSERT INTO moon_reviews (id, user_id, url, status) VALUES (%s, %s, %s, 'pending') "
                "RETURNING id, user_id, url, status, created_at, reviewed_at",
                (rid, user_id, url),
            )
            return "new", self._review_from_row(cur.fetchone())
        kind, row = self._run(fn)
        if kind == "live":
            code = "already_approved" if row["status"] == "approved" else "already_pending"
            msg = ("รับเครดิตจากรีวิวไปแล้ว · This account already received the review credit."
                   if row["status"] == "approved" else
                   "ส่งรีวิวไปแล้ว รอตรวจภายใน 24 ชม. · Already submitted, waiting for review.")
            raise PaymentError(msg, 409, code)
        return _public_review(row)

    def list_reviews(self, status: str | None = "pending", limit: int = 100) -> list[dict[str, Any]]:
        def fn(cur):
            sql = ("SELECT r.id, r.url, r.status, r.created_at, r.reviewed_at, u.username, u.email "
                   "FROM moon_reviews r JOIN moon_users u ON u.id = r.user_id ")
            params: tuple = ()
            if status:
                sql += "WHERE r.status = %s "
                params = (status,)
            sql += "ORDER BY r.created_at DESC LIMIT %s"
            cur.execute(sql, params + (int(limit),))
            return [{"id": r[0], "url": r[1], "status": r[2], "createdAt": _iso(r[3]),
                     "reviewedAt": _iso(r[4]), "username": r[5], "email": r[6]} for r in cur.fetchall()]
        return self._run(fn)

    def approve_review(self, review_id: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT id, user_id, url, status, created_at, reviewed_at FROM moon_reviews "
                        "WHERE id = %s FOR UPDATE", (review_id,))
            got = cur.fetchone()
            if got is None:
                raise PaymentError("Review not found.", 404, "not_found")
            row = self._review_from_row(got)
            if row["status"] == "approved":
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (row["userId"],))
                bal = cur.fetchone()
                return {"review": _public_review(row), "alreadyApproved": True,
                        "credits": int(bal[0]) if bal else 0}
            if row["status"] != "pending":
                raise PaymentError("Only a pending review can be approved.", 409, "not_pending")
            cur.execute("UPDATE moon_reviews SET status = 'approved', reviewed_at = now() WHERE id = %s "
                        "RETURNING id, user_id, url, status, created_at, reviewed_at", (review_id,))
            row = self._review_from_row(cur.fetchone())
            cur.execute(
                "INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET credits = moon_visitors.credits + %s RETURNING credits",
                (row["userId"], REVIEW_REWARD, REVIEW_REWARD),
            )
            credits_now = int(cur.fetchone()[0])
            return {"review": _public_review(row), "alreadyApproved": False, "credits": credits_now}
        return self._run(fn)

    def reject_review(self, review_id: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT id, user_id, url, status, created_at, reviewed_at FROM moon_reviews "
                        "WHERE id = %s FOR UPDATE", (review_id,))
            got = cur.fetchone()
            if got is None:
                raise PaymentError("Review not found.", 404, "not_found")
            row = self._review_from_row(got)
            if row["status"] == "approved":
                raise PaymentError("An approved review cannot be rejected.", 409, "already_approved")
            if row["status"] != "rejected":
                cur.execute("UPDATE moon_reviews SET status = 'rejected', reviewed_at = now() WHERE id = %s "
                            "RETURNING id, user_id, url, status, created_at, reviewed_at", (review_id,))
                row = self._review_from_row(cur.fetchone())
            return {"review": _public_review(row)}
        return self._run(fn)

    def set_birth(self, user_id: str, birth_date: str | None, birth_time: str | None) -> None:
        self._run(lambda cur: cur.execute("UPDATE moon_users SET birth_date = %s, birth_time = %s WHERE id = %s",
                                          (birth_date, birth_time, user_id)))

    def delete_session(self, token_hash: str) -> None:
        self._run(lambda cur: cur.execute("DELETE FROM moon_sessions WHERE token_hash = %s", (token_hash,)))

    def delete_user_sessions(self, user_id: str) -> None:
        self._run(lambda cur: cur.execute("DELETE FROM moon_sessions WHERE user_id = %s", (user_id,)))

    def merge_visitor(self, visitor_id: str, account_id: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("INSERT INTO moon_visitors (id) VALUES (%s) ON CONFLICT (id) DO NOTHING", (account_id,))
            moved = 0
            if visitor_id and visitor_id != account_id:
                cur.execute("INSERT INTO moon_visitors (id) VALUES (%s) ON CONFLICT (id) DO NOTHING", (visitor_id,))
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s FOR UPDATE", (visitor_id,))
                r = cur.fetchone()
                if r is not None:
                    # the free question is per account, so the visitor's free flag isn't carried over
                    moved = int(r[0])
                    cur.execute("UPDATE moon_visitors SET credits = 0, free_used = TRUE, merged_into = %s WHERE id = %s",
                                (account_id, visitor_id))
            cur.execute("UPDATE moon_visitors SET credits = credits + %s WHERE id = %s", (moved, account_id))
            cur.execute("UPDATE moon_orders SET visitor = %s WHERE visitor = %s AND status = 'pending'",
                        (account_id, visitor_id or ""))
            return {"movedCredits": moved, "movedOrders": cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0}
        return self._run(fn)

    # -- slips ----------------------------------------------------------------
    def begin_slip_check(self, code: str, visitor_id: str, max_attempts: int) -> dict[str, Any]:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            if order["visitor"] != visitor_id:
                raise PaymentError("Order not found.", 404, "not_found")
            if order["status"] == "approved":
                return order
            if not order_is_open(order):
                raise PaymentError("This order is closed. Please create a new one.", 409, "not_pending")
            if order["slipAttempts"] >= max_attempts:
                raise PaymentError("Too many slip uploads for this order.", 429, "too_many_slips")
            cur.execute("UPDATE moon_orders SET slip_attempts = slip_attempts + 1, "
                        "status = 'pending', decided_at = CASE WHEN status IN ('expired', 'rejected') THEN NULL ELSE decided_at END "
                        f"WHERE code = %s RETURNING {self.ORDER_COLS}",
                        (order["code"],))
            return self._order(cur.fetchone())
        return self._run(fn)

    def release_slip_attempt(self, code: str) -> None:
        def fn(cur):
            cur.execute("UPDATE moon_orders SET slip_attempts = GREATEST(slip_attempts - 1, 0) WHERE code = %s",
                        (str(code).upper(),))
        self._run(fn)

    def set_slip_result(self, code: str, status: str, note: str, summary: dict[str, Any]) -> dict[str, Any]:
        def fn(cur):
            cur.execute(
                "UPDATE moon_orders SET slip_status = %s, slip_note = %s, slip_summary = %s, slip_checked_at = now() "
                f"WHERE code = %s AND status = 'pending' RETURNING {self.ORDER_COLS}",
                (status, note[:200], json.dumps(summary, ensure_ascii=False), str(code).upper()),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s", (str(code).upper(),))
                row = cur.fetchone()
            return self._order(row)
        return self._run(fn)

    def trans_ref_used(self, trans_ref: str, except_code: str | None = None) -> bool:
        def fn(cur):
            cur.execute("SELECT 1 FROM moon_orders WHERE slip_trans_ref = %s AND code <> %s",
                        (trans_ref, (except_code or "").upper()))
            return cur.fetchone() is not None
        return self._run(fn)

    def approve_with_slip(self, code: str, trans_ref: str, summary: dict[str, Any]) -> dict[str, Any]:
        def fn(cur):
            # Serialize on the transRef so two orders can't claim one slip at once.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-slip:" + trans_ref,))
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            cur.execute("SELECT 1 FROM moon_orders WHERE slip_trans_ref = %s AND code <> %s", (trans_ref, order["code"]))
            if cur.fetchone():
                raise PaymentError("This slip was already used.", 409, "duplicate_slip")
            if order["status"] == "approved":
                cur.execute("UPDATE moon_orders SET slip_trans_ref = COALESCE(slip_trans_ref, %s) WHERE code = %s",
                            (trans_ref, order["code"]))
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (order["visitor"],))
                r = cur.fetchone()
                return {"order": order, "alreadyApproved": True, "credits": int(r[0]) if r else 0}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            cur.execute(
                "INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET credits = moon_visitors.credits + EXCLUDED.credits RETURNING credits",
                (order["visitor"], int(order["questions"])),
            )
            credits_now = int(cur.fetchone()[0])
            cur.execute(
                "UPDATE moon_orders SET status = 'approved', decided_at = now(), slip_trans_ref = %s, "
                "slip_status = 'verified', slip_note = 'verified by SlipOK', slip_summary = %s, slip_checked_at = now() "
                f"WHERE code = %s RETURNING {self.ORDER_COLS}",
                (trans_ref, json.dumps(summary, ensure_ascii=False), order["code"]),
            )
            return {"order": self._order(cur.fetchone()), "alreadyApproved": False, "credits": credits_now}
        return self._run(fn)

    def attach_omise_charge(self, code: str, charge_id: str, qr_url: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-omise:" + charge_id,))
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            cur.execute("SELECT 1 FROM moon_orders WHERE omise_charge_id = %s AND code <> %s",
                        (charge_id, order["code"]))
            if cur.fetchone():
                raise PaymentError("This charge is already linked to another order.", 409, "duplicate_charge")
            cur.execute(
                f"UPDATE moon_orders SET omise_charge_id = %s, omise_qr_url = %s "
                f"WHERE code = %s RETURNING {self.ORDER_COLS}",
                (charge_id, qr_url, order["code"]),
            )
            return self._order(cur.fetchone())
        return self._run(fn)

    def find_order_by_omise(self, charge_id: str) -> dict[str, Any] | None:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE omise_charge_id = %s", (charge_id,))
            row = cur.fetchone()
            return self._order(row) if row else None
        return self._run(fn)

    def get_order(self, code: str) -> dict[str, Any] | None:
        def fn(cur):
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s", (str(code).upper(),))
            row = cur.fetchone()
            return self._order(row) if row else None
        return self._run(fn)

    def approve_with_omise(self, code: str, charge_id: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-omise:" + charge_id,))
            cur.execute(f"SELECT {self.ORDER_COLS} FROM moon_orders WHERE code = %s FOR UPDATE", (str(code).upper(),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Order not found.", 404, "not_found")
            order = self._order(row)
            cur.execute("SELECT 1 FROM moon_orders WHERE omise_charge_id = %s AND code <> %s",
                        (charge_id, order["code"]))
            if cur.fetchone():
                raise PaymentError("This charge was already used.", 409, "duplicate_charge")
            if order["status"] == "approved":
                cur.execute("UPDATE moon_orders SET omise_charge_id = COALESCE(omise_charge_id, %s) WHERE code = %s",
                            (charge_id, order["code"]))
                cur.execute("SELECT credits FROM moon_visitors WHERE id = %s", (order["visitor"],))
                r = cur.fetchone()
                return {"order": order, "alreadyApproved": True, "credits": int(r[0]) if r else 0}
            if not order_is_open(order):
                raise PaymentError("Only pending orders can be approved.", 409, "not_pending")
            cur.execute(
                "INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET credits = moon_visitors.credits + EXCLUDED.credits RETURNING credits",
                (order["visitor"], int(order["questions"])),
            )
            credits_now = int(cur.fetchone()[0])
            cur.execute(
                "UPDATE moon_orders SET status = 'approved', decided_at = now(), omise_charge_id = %s "
                f"WHERE code = %s RETURNING {self.ORDER_COLS}",
                (charge_id, order["code"]),
            )
            return {"order": self._order(cur.fetchone()), "alreadyApproved": False, "credits": credits_now}
        return self._run(fn)

    # -- visitor notes (no IP, question, or reading) ---------------------------
    def _feedback(self, row: tuple) -> dict[str, Any]:
        item = {
            "id": row[0],
            "message": row[1],
            "lang": row[2] or "th",
            "page": row[3] or "home",
            "createdAt": _iso(row[4]),
        }
        email = str(row[5] or "").strip()
        if email:
            item["senderEmail"] = email
        return item

    def add_feedback(self, message: str, lang: str, page: str, user_id: str | None = None) -> dict[str, Any]:
        """Save a note. When user_id comes from the session, copy that account's email."""
        import feedback as moon_feedback

        def fn(cur):
            fid = moon_feedback.new_id()
            email = None
            if user_id:
                cur.execute("SELECT email, username FROM moon_users WHERE id = %s", (user_id,))
                row = cur.fetchone()
                if row is not None:
                    email = moon_feedback.account_email({"email": row[0], "username": row[1]})
            cur.execute(
                "INSERT INTO moon_feedback (id, message, lang, page, sender_email) VALUES (%s, %s, %s, %s, %s) "
                "RETURNING id, message, lang, page, created_at, sender_email",
                (fid, message, lang, page, email),
            )
            return self._feedback(cur.fetchone())
        return self._run(fn)

    def list_feedback(self, limit: int = 200) -> list[dict[str, Any]]:
        def fn(cur):
            cur.execute(
                "SELECT id, message, lang, page, created_at, sender_email FROM moon_feedback "
                "ORDER BY created_at DESC LIMIT %s",
                (int(limit),),
            )
            return [self._feedback(row) for row in cur.fetchall()]
        return self._run(fn)

    def delete_feedback(self, fid: str) -> dict[str, Any]:
        def fn(cur):
            cur.execute("DELETE FROM moon_feedback WHERE id = %s RETURNING id", (str(fid),))
            row = cur.fetchone()
            if row is None:
                raise PaymentError("Message not found.", 404, "not_found")
            return {"id": row[0]}
        return self._run(fn)


    # -- The Cue: free draws, at most the_cue.DAILY_LIMIT per Bangkok day ------
    @staticmethod
    def _cue_rows(cur, keys: list[str], lock: bool) -> list[dict[str, Any]]:
        if lock:
            for k in sorted(set(keys)):
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("moon-cue:" + k,))
        cur.execute("SELECT identity, day, used FROM moon_cue_draws WHERE identity = ANY(%s)", (list(keys),))
        return [{"day": moon_daily.as_date(r[1]).isoformat(), "used": int(r[2])} for r in cur.fetchall()]

    def cue_used(self, keys: list[str], today: date) -> int:
        def fn(cur):
            return _cue_used_from(self._cue_rows(cur, keys, lock=False), today)
        return self._run(fn)

    def cue_take(self, keys: list[str], today: date, limit: int) -> int:
        def fn(cur):
            used = _cue_used_from(self._cue_rows(cur, keys, lock=True), today)
            if used >= limit:
                raise PaymentError(the_cue.LIMIT_MESSAGE_TH, 429, "cue_limit")
            for k in dict.fromkeys(keys):
                cur.execute(
                    "INSERT INTO moon_cue_draws (identity, day, used) VALUES (%s, %s, 1) "
                    "ON CONFLICT (identity) DO UPDATE SET "
                    "used = CASE WHEN moon_cue_draws.day = EXCLUDED.day THEN moon_cue_draws.used + 1 ELSE 1 END, "
                    "day = EXCLUDED.day",
                    (k, today),
                )
            return used + 1
        return self._run(fn)


def _safe_msg(exc: Exception, cfg: dict[str, Any]) -> str:
    msg = str(exc)
    for secret in (cfg.get("password"), cfg.get("user"), cfg.get("host")):
        if secret:
            msg = msg.replace(secret, "***")
    return msg[:200]


def make_service(data_dir: str) -> tuple[Any, str, str | None]:
    """Return (service, store name, problem). Uses Postgres when DATABASE_URL is set."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        try:
            svc = PostgresCreditService(url)
            return svc, "postgres", None
        except DatabaseConfigError as exc:
            problem = str(exc)
        except Exception as exc:  # e.g. SQL error while creating tables
            problem = f"Postgres setup failed ({type(exc).__name__})"
        return CreditService(JsonStore(data_dir)), "json", problem
    return CreditService(JsonStore(data_dir)), "json", None
