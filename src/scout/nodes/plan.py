"""Search planning node (Phase 1 stub; full LLM planning in Phase 2)."""

from __future__ import annotations

from scout.state import ScoutState, SearchPlan


def plan_search(state: ScoutState) -> dict:
    """Create a SearchPlan from the clarified HiringRequest (Phase 1 baseline)."""
    req = state["request"]
    country_code = req.country_code or "in"
    plan = SearchPlan(
        title_variants=[req.role],
        location=req.location,
        country_code=country_code,
        max_days_old=30,
        target_postings=100,
        page_cap=5,
    )
    return {
        "search_plan": plan,
        "run_notes": [f"Planned search: variants={plan.title_variants}, country={plan.country_code}"],
    }
