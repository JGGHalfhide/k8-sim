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


def play_weights(history: dict[str, dict[str, Any]], pool_ids: Iterable[str],
                 q: dict[str, Any] | None = None) -> dict[str, float]:
    """Draw weight per scenario from your play history.

    `history[id]` = {"plays": n, "struggled": bool}, where struggled means the latest play was
    forfeited or needed hints. With `prefer_unseen`, each play beyond the least-played scenarios
    multiplies the odds by `seen_penalty` (0.03: about 30 times less likely), so you work through the
    whole pool before anything repeats much. `replay_struggled` multiplies the odds of a
    scenario you struggled with last time (1 = off)."""
    q = q or {}
    ids = list(pool_ids)
    plays = {i: int((history.get(i) or {}).get("plays", 0)) for i in ids}
    floor = min(plays.values(), default=0)
    penalty = float(q.get("seen_penalty", 0.03)) if q.get("prefer_unseen", True) else 1.0
    boost = float(q.get("replay_struggled", 2.0))
    out = {}
    for i in ids:
        w = penalty ** (plays[i] - floor)
        if (history.get(i) or {}).get("struggled"):
            w *= boost
        out[i] = w
    return out


def _weighted_sample(cands: list[Scenario], size: int, weights: dict[str, float],
                     rng: random.Random) -> list[Scenario]:
    """Weighted sampling without replacement (Efraimidis–Spirakis keys)."""
    keyed = [(rng.random() ** (1.0 / max(weights.get(s.id, 1.0), 1e-12)), s) for s in cands]
    keyed.sort(key=lambda x: x[0], reverse=True)
    return [s for _, s in keyed[:size]]


def generate_shift(
    pool: Iterable[Scenario],
    size: int,
    recent_ids: set[str],
    q: dict[str, Any] | None = None,
    rng: random.Random | None = None,
    attempts: int = 2000,
    weights: dict[str, float] | None = None,
) -> list[Scenario]:
    """Return `size` scenarios ordered by severity (most severe first), then randomly.

    Scenarios in `recent_ids` (the last N shifts) are avoided; if that leaves too few to
    satisfy the rules, recent ones are allowed back in rather than failing. With `weights`
    (see `play_weights`) the draw favours heavier scenarios; if the rules can't be met that way,
    it falls back to an unweighted draw."""
    q = q or {}
    rng = rng or random.Random()
    size = max(int(q.get("min_size", 5)), min(int(q.get("max_size", 10)), int(size)))
    pool = list(pool)
    fresh = [s for s in pool if s.id not in recent_ids]

    passes = [(fresh, weights), (pool, weights)] if weights else []
    passes += [(fresh, None), (pool, None)]
    for candidates, w in passes:
        if len(candidates) < size:
            continue
        for _ in range(attempts):
            pick = _weighted_sample(candidates, size, w, rng) if w else rng.sample(candidates, size)
            if _ok(pick, size, q):
                rng.shuffle(pick)
                pick.sort(key=lambda s: SEVERITY_RANK[s.severity])  # stable: random within severity
                return pick
    raise QueueError(
        f"cannot build a shift of {size} from {len(pool)} scenarios under the queue rules"
    )
