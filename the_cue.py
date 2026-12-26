"""The Cue (ไพ่ออราเคิล 30 ใบ): a free, pre-written 30-card oracle.

One draw reveals one card and its approved Thai meaning, verbatim. There is no
AI call and no credit charge. The server draws with OS randomness, and each
person may draw at most DAILY_LIMIT cards per Bangkok day (UTC+7).
"""

from __future__ import annotations

import secrets

DAILY_LIMIT = 3
IMAGE_VERSION = "1"

# (number, English cue as approved, Thai meaning verbatim)
CARDS: list[tuple[int, str, str]] = [
    (1, "Not Yet", "ยังไม่ใช่ตอนนี้ จังหวะยังไม่มา"),
    (2, "Wait", "ตั้งสติ คำนวณ เเละรออย่างรอบคอบ"),
    (3, "Pause", "พักสิ่งที่คิดเเล้วมองในมุมที่ห่างออกมา"),
    (4, "Later", "ค่อยนำเรื่องนี้มาคิดหลังจากนี้ ตอนนี้ทำใจให้สบายก่อน"),
    (5, "Hold On", "อย่าพึ่งตัดสินใจเเต่อย่าถึงกับล้มเลิกความตั้งใจ พักไว้จนกว่าจะคิดอย่างถี่ถ้วน"),
    (6, "Soon", "ใกล้ถึงเเล้ว อะไรที่ถามมา ใช่ มันใกล้ถึงเเล้ว"),
    (7, "Slow Down", "ผ่อนผันลงหน่อย อะไรที่เกิดจากการเร่งรีบ ย่อมมีโอกาสพลาดกว่า"),
    (8, "Timing", "ขึ้นอยู่กับเวลา"),
    (9, "Stand By", "ใกล้ถึงตาคุณเเล้ว อะไรที่เตรียมไว้หลังม่าน ใกล้ได้เวลาหยิบขึ้นมาโชว์"),
    (10, "Sleep On It", "นอนซะ"),
    (11, "Ask Again", "ตั้งคำถามให้ตรงจุดกว่านี้ แล้วลองใหม่"),
    (12, "Reconsider", "ลองเช็กเงื่อนไขอีกทีว่าคุ้มจริงไหม"),
    (13, "Look Closer", "อย่ามองข้ามรายละเอียดเล็กๆน้อยๆ"),
    (14, "Trust Gut", "สัญชาตญาณคุณบอกคำตอบไปแล้ว"),
    (15, "Let Go", "สุดทางก็ต้องวาง ไม่มีอะไรนิรันดร์"),
    (16, "Reframe", "เปลี่ยนคำถามใหม่ มุมมองจะเปลี่ยนตาม"),
    (17, "Check Ego", "อยากได้จริง หรือ อยากชนะกันเเน่?"),
    (18, "Space", "หาพื้นที่ที่ใจจะสงบ คำตอบอยู่ที่นั่น"),
    (19, "Listen", "เงียบฟังเสียงข้างในมากกว่าเสียงคนอื่น"),
    (20, "Unlearn", "ทิ้งความเชื่อเก่าที่กดคุณไว้ก่อน"),
    (21, "Maybe", "ก้ำกึ่ง 50/50"),
    (22, "Go For It", "ลงมือทำ"),
    (23, "Green Light", "ไม่ว่าจะเรื่องอะไร คำตอบคือ ใช่"),
    (24, "Surprise", "มีเรื่องเหนือความคาดหมายรออยู่นะ"),
    (25, "Up To You", "คุณต้องตัดสินใจเรื่องนี้"),
    (26, "Take A Shot", "เกิดมาทั้งทีมาลองดูสักตั้ง"),
    (27, "Better Way", "มีทางอื่น"),
    (28, "Protect", "ป้องกันขอบเขตให้ดี"),
    (29, "Align", "ตรงกับจังหวะชีวิตตอนนี้พอดี"),
    (30, "New Door", "เปลี่ยนเรื่อง"),
]

BY_NUMBER = {n: {"number": n, "cue": cue, "meaningTh": meaning} for n, cue, meaning in CARDS}

LIMIT_MESSAGE_TH = "วันนี้เปิดไพ่ The Cue ครบ 3 ครั้งแล้ว พรุ่งนี้กลับมาเปิดใหม่ได้นะ"


def image_path(number: int) -> str:
    return f"/oracle/cue-{number:02d}.webp?v={IMAGE_VERSION}"


def back_path() -> str:
    return f"/oracle/card-back-cue.webp?v={IMAGE_VERSION}"


def draw() -> dict:
    """One card chosen with OS randomness."""
    n = secrets.SystemRandom().choice([c[0] for c in CARDS])
    card = BY_NUMBER[n]
    return {"number": n, "cue": card["cue"], "meaningTh": card["meaningTh"], "image": image_path(n)}


def quota_payload(used: int, day: str) -> dict:
    used = max(0, min(int(used), DAILY_LIMIT))
    return {
        "limit": DAILY_LIMIT,
        "used": used,
        "remaining": DAILY_LIMIT - used,
        "day": day,
        "back": back_path(),
    }


def unlimited_payload(day: str) -> dict:
    """Quota fields for a signed-in unlimited account: remaining stays at the daily limit."""
    payload = quota_payload(0, day)
    payload["unlimited"] = True
    return payload
