"""Shift generation: pick a randomized, constraint-satisfying queue of scenarios."""
from __future__ import annotations

import random
from typing import Any, Iterable

from .scenarios import SEVERITY_RANK, Scenario


class QueueError(ValueError):
    pass


def _ok(pick: list[Scenario], size: int, q: dict[str, Any]) -> bool:
    types = {s.type for s in pick}
    if size >= int(q.get("required_types_when_at_least", 6)):
        if not set(q.get("required_types", ["request", "troubleshoot", "security"])) <= types:
            return False
    if q.get("require_difficulty_1", True) and not any(s.difficulty == 1 for s in pick):
        return False
    if sum(1 for s in pick if s.difficulty == 3) > int(q.get("max_difficulty_3", 2)):
        return False
    return True


def generate_shift(
    pool: Iterable[Scenario],
    size: int,
    recent_ids: set[str],
    q: dict[str, Any] | None = None,
    rng: random.Random | None = None,
    attempts: int = 2000,
) -> list[Scenario]:
    """Return `size` scenarios ordered by severity (most severe first), then randomly.

    Scenarios in `recent_ids` (the last N shifts) are avoided; if that leaves too few to
    satisfy the rules, recent ones are allowed back in rather than failing."""
    q = q or {}
    rng = rng or random.Random()
    size = max(int(q.get("min_size", 5)), min(int(q.get("max_size", 10)), int(size)))
    pool = list(pool)
    fresh = [s for s in pool if s.id not in recent_ids]

    for candidates in (fresh, pool):
        if len(candidates) < size:
            continue
        for _ in range(attempts):
            pick = rng.sample(candidates, size)
            if _ok(pick, size, q):
                rng.shuffle(pick)
                pick.sort(key=lambda s: SEVERITY_RANK[s.severity])  # stable: random within severity
                return pick
    raise QueueError(
        f"cannot build a shift of {size} from {len(pool)} scenarios under the queue rules"
    )
