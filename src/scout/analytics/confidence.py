"""Confidence tag thresholds and hiring outlook heuristic."""

from __future__ import annotations

from typing import Literal

# Documented confidence thresholds (see DECISIONS.md)
HIGH_MIN_POSTINGS = 30
MEDIUM_MIN_POSTINGS = 10
HIGH_CONSISTENCY_SHARE = 0.30
HIGH_SALARY_MIN_COUNT = 15


def assign_confidence(
    supporting_postings: int,
    consistency_share: float | None = None,
    is_salary: bool = False,
) -> Literal["High", "Medium", "Low"]:
    """Assign High / Medium / Low confidence using deterministic thresholds."""
    if supporting_postings < MEDIUM_MIN_POSTINGS:
        return "Low"

    if supporting_postings < HIGH_MIN_POSTINGS:
        return "Medium"

    if is_salary and supporting_postings < HIGH_SALARY_MIN_COUNT:
        return "Medium"

    if consistency_share is not None and consistency_share < HIGH_CONSISTENCY_SHARE:
        return "Medium"

    return "High"


def compute_hiring_outlook_rating(
    relevant_count: int,
    distinct_employers: int,
    posted_last_14d_pct: float,
    top_skill_share: float,
) -> Literal["Favourable", "Competitive", "Hard to fill"]:
    """Deterministic proxy heuristic for hiring difficulty (demand-side only)."""
    if relevant_count == 0:
        return "Hard to fill"

    if relevant_count >= 30 and distinct_employers >= 10 and posted_last_14d_pct >= 40.0:
        return "Competitive"

    if relevant_count < 10 or top_skill_share >= 0.70:
        return "Hard to fill"

    return "Favourable"
