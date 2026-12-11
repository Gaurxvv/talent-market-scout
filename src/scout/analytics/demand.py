"""Demand metrics: recency shares, distinct employers, and top hiring companies."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

from scout.schemas import EmployerStat


@dataclass
class DemandStats:
    """Aggregated demand signals computed from relevant postings."""

    posted_last_7d_pct: float
    posted_last_14d_pct: float
    posted_last_30d_pct: float
    top_employers: list[EmployerStat]
    distinct_employers: int


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def compute_demand_stats(
    postings: list[dict],
    now: datetime | None = None,
) -> DemandStats:
    """Compute recency percentages and top 5 employers from relevant postings."""
    n = len(postings)
    if n == 0:
        return DemandStats(
            posted_last_7d_pct=0.0,
            posted_last_14d_pct=0.0,
            posted_last_30d_pct=0.0,
            top_employers=[],
            distinct_employers=0,
        )

    ref_now = now or datetime.now(timezone.utc)
    c7 = c14 = c30 = 0
    employers: Counter[str] = Counter()

    for p in postings:
        dt = _parse_iso_datetime(p.get("created"))
        if dt is not None:
            age_days = (ref_now - dt).total_seconds() / 86400.0
            if age_days <= 7:
                c7 += 1
            if age_days <= 14:
                c14 += 1
            if age_days <= 30:
                c30 += 1

        company = str(p.get("company") or "").strip()
        if company:
            employers[company] += 1

    top_5 = [
        EmployerStat(company=comp, count=cnt)
        for comp, cnt in employers.most_common(5)
    ]

    return DemandStats(
        posted_last_7d_pct=round((c7 / n) * 100.0, 1),
        posted_last_14d_pct=round((c14 / n) * 100.0, 1),
        posted_last_30d_pct=round((c30 / n) * 100.0, 1),
        top_employers=top_5,
        distinct_employers=len(employers),
    )
