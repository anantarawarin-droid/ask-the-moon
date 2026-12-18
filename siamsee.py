"""โพธิ์เงิน โพธิ์ทอง — random fortune draw.

Each draw picks one of the 53 verbatim fortunes and a leaf colour (gold or
silver), both uniformly at random with secrets.SystemRandom. No credits are
touched here yet; credit handling is wired in a later step.
"""

from __future__ import annotations

import secrets

from siamsee_fortunes import FORTUNES

_rng = secrets.SystemRandom()
LEAVES = ("gold", "silver")


def draw() -> dict[str, str]:
    return {"fortune": _rng.choice(FORTUNES), "leaf": _rng.choice(LEAVES)}
