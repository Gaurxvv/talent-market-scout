"""Fetch and broaden nodes (Phase 1 stub using search_jobs; full tool-calling in Phase 2)."""

from __future__ import annotations

from scout.state import ScoutState
from scout.tools.adzuna import search_jobs


def fetch_postings(state: ScoutState) -> dict:
    """Fetch postings from Adzuna using the SearchPlan."""
    plan = state["search_plan"]
    assert plan is not None, "search_plan must be set before fetch_postings"

    res = search_jobs.invoke(
        {
            "what": plan.title_variants[0],
            "where": plan.location,
            "country": plan.country_code,
            "page": 1,
            "max_days_old": plan.max_days_old,
            "results_per_page": 50,
        }
    )

    postings = res.get("postings") or []
    notes = [f"Fetched {len(postings)} postings (Adzuna total={res.get('count', 0)})"]
    if res.get("error"):
        notes.append(f"Fetch error: {res['error']}")

    return {
        "raw_postings": postings,
        "relevant_postings": postings,
        "run_notes": notes,
    }


def broaden_search(state: ScoutState) -> dict:
    """Increment retry_count and broaden the search plan for another fetch pass."""
    retry_count = state.get("retry_count", 0) + 1
    plan = state["search_plan"]
    if plan is not None:
        updated_plan = plan.model_copy(update={"max_days_old": 60})
    else:
        updated_plan = None
    return {
        "retry_count": retry_count,
        "search_plan": updated_plan,
        "run_notes": [f"Broaden search attempt {retry_count}: extended max_days_old to 60"],
    }
