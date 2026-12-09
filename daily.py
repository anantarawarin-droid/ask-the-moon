"""Daily card and the 7-day check-in streak.

The message for each card is static: the card's own meaning, plus one short
action written for that card, in Thai and English, upright and reversed.
A live model call would sound a little fresher, but this draw is free and
anyone can open it once a day, so the bill would grow with every visitor and
a slow or failed request would leave the page waiting. Static copy is instant,
costs nothing, and the same card still says the same thing if they come back
later the same Bangkok day. Paid readings are unchanged and still use the model.

The streak is separate: a signed-in account is checked in once per Bangkok
day when today's card is opened. Seven consecutive days add exactly one
credit, the cost of one normal reading, and the grant is recorded so it
cannot be given twice.
"""

from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

import tarot
from slips import VisitorLimiter

# Thailand has been UTC+7 year-round for decades. A fixed offset stays correct
# even when the host has no timezone database.
BANGKOK = timezone(timedelta(hours=7))
GOAL = 7
REWARD = 1

# New draws per IP. Returning to a card already drawn does not need this,
# but a repeat tap is cheap and 60 in 10 minutes is far above real use.
DRAW_LIMIT = VisitorLimiter(limit=60, window=600)


def bangkok_today(now: datetime | None = None) -> date:
    """The calendar date in Asia/Bangkok. Naive datetimes are treated as UTC."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(BANGKOK).date()


def as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


# The free daily card is one of the 22 Major Arcana, always upright.
# Paid readings still use the full deck and tarot.REVERSED_CHANCE.
_MAJORS = [c for c in tarot.DECK if c["arcana"] == "major"]


def draw_one() -> tuple[str, bool]:
    """One Major Arcana card, always upright, chosen with OS randomness.

    A card already stored for today is not redrawn, so an older minor or
    reversed daily card stays as it was.
    """
    rng = secrets.SystemRandom()
    return rng.choice(_MAJORS)["id"], False


def streak_length(days: set[date], today: date) -> int:
    """Consecutive days ending today, or ending yesterday if today is still open.

    A gap before yesterday ends the streak. Today not checked in yet does not
    break a streak that includes yesterday.
    """
    if today in days:
        cursor = today
    elif (today - timedelta(days=1)) in days:
        cursor = today - timedelta(days=1)
    else:
        return 0
    count = 0
    while cursor in days:
        count += 1
        cursor -= timedelta(days=1)
    return count


def filled_dots(streak: int, goal: int = GOAL) -> int:
    """How many of the 7 dots to fill. A finished round shows all 7, not 0."""
    if streak <= 0:
        return 0
    rem = streak % goal
    return goal if rem == 0 else rem


def grant_due(days: set[date], today: date, goal: int = GOAL) -> bool:
    """True only when today itself completes a round of `goal` days."""
    if today not in days:
        return False
    streak = streak_length(days, today)
    return streak > 0 and streak % goal == 0


def streak_payload(days: set[date], today: date, *, signed_in: bool, granted_today: bool) -> dict:
    if not signed_in:
        return {
            "signedIn": False,
            "checkedInToday": False,
            "streak": 0,
            "filled": 0,
            "goal": GOAL,
            "grantedToday": False,
            "reward": REWARD,
        }
    streak = streak_length(days, today)
    return {
        "signedIn": True,
        "checkedInToday": today in days,
        "streak": streak,
        "filled": filled_dots(streak),
        "goal": GOAL,
        "grantedToday": bool(granted_today),
        "reward": REWARD,
    }


def _cap(text: str) -> str:
    text = (text or "").strip()
    return text[:1].upper() + text[1:] if text else text


def message_pair(card_id: str, reversed_: bool) -> dict[str, str]:
    """Short daily message in both languages. Raises KeyError if a card is missing."""
    from daily_copy import ADVICE

    card = tarot.BY_ID[card_id]
    en_up, en_rev, th_up, th_rev = ADVICE[card_id]
    if reversed_:
        return {
            "en": f"{_cap(card['revEn'])}. {en_rev}",
            "th": f"วันนี้ไพ่ชี้ไปที่{card['revTh']} {th_rev}",
        }
    return {
        "en": f"{_cap(card['upEn'])}. {en_up}",
        "th": f"วันนี้ไพ่ชี้ไปที่{card['upTh']} {th_up}",
    }


def public_result(today: date, card_id: str | None, reversed_: bool, streak: dict,
                  granted: bool, balance: dict | None) -> dict:
    out = {
        "drawn": card_id is not None,
        "day": today.isoformat(),
        "card": None,
        "message": None,
        "streak": streak,
        "granted": bool(granted),
    }
    if card_id is not None:
        if card_id not in tarot.BY_ID:
            raise ValueError("Unknown card.")
        out["card"] = tarot.card_from_choice(card_id, bool(reversed_))
        out["message"] = message_pair(card_id, bool(reversed_))
    if balance is not None:
        out["balance"] = balance
    return out


def new_grant_id() -> str:
    return "sg_" + secrets.token_hex(8)
