"""Ticket scoring. Pure functions so they are easy to test."""
from __future__ import annotations

from typing import Any

DEFAULTS: dict[str, Any] = {
    "base_points": {1: 10, 2: 20, 3: 40},
    "severity_multiplier": {"low": 1.0, "medium": 1.25, "high": 1.5, "critical": 2.0},
    "par_bonus": 0.20,
    "hint_penalty": 0.15,
    "max_hint_penalty": 0.45,
    "floor": 0.25,
}


def _cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    out.update(cfg or {})
    out["base_points"] = {int(k): v for k, v in out["base_points"].items()}
    return out


def ticket_points(difficulty: int, severity: str, cfg: dict[str, Any] | None = None) -> float:
    """Base points by difficulty times the severity multiplier: what the ticket is worth."""
    c = _cfg(cfg)
    return c["base_points"][int(difficulty)] * c["severity_multiplier"][severity]


def score(
    *,
    difficulty: int,
    severity: str,
    elapsed_seconds: float,
    par_seconds: int,
    hints_revealed: int,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score a resolved ticket. Returns the total and its breakdown."""
    c = _cfg(cfg)
    pts = ticket_points(difficulty, severity, c)
    under_par = elapsed_seconds <= par_seconds
    bonus = pts * c["par_bonus"] if under_par else 0.0
    penalty_rate = min(c["hint_penalty"] * hints_revealed, c["max_hint_penalty"])
    penalty = pts * penalty_rate
    floor = pts * c["floor"]
    total = max(pts + bonus - penalty, floor)
    return {
        "points": round(total),
        "ticket_points": round(pts, 2),
        "par_bonus": round(bonus, 2),
        "hint_penalty": round(penalty, 2),
        "under_par": under_par,
        "floor_applied": pts + bonus - penalty < floor,
    }
