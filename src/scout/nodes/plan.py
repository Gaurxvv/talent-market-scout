"""Search planning node: uses LLM structured output to build a SearchPlan."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt

from scout.config import SUPPORTED_ADZUNA_COUNTRIES, get_llm
from scout.prompts import PLAN_SEARCH_PROMPT
from scout.state import ScoutState, SearchPlan


def plan_search(state: ScoutState) -> dict:
    """Generate a structured SearchPlan (title variants, location, country, caps) via LLM."""
    req = state["request"]
    user_content = (
        f"HiringRequest: role='{req.role}', location='{req.location}', "
        f"seniority={req.seniority}, work_mode='{req.work_mode}', "
        f"country_code={req.country_code}"
    )

    notes: list[str] = []
    try:
        llm = get_llm().with_structured_output(SearchPlan)
        plan: SearchPlan = llm.invoke(
            [SystemMessage(content=PLAN_SEARCH_PROMPT), HumanMessage(content=user_content)]
        )
    except Exception as exc:
        # Degrade gracefully to a deterministic baseline plan if LLM fails
        notes.append(f"plan_search LLM failed ({exc}); using fallback SearchPlan.")
        plan = SearchPlan(
            title_variants=[req.role],
            location=req.location,
            country_code=(req.country_code or "in").lower(),
            max_days_old=30,
            target_postings=100,
            page_cap=5,
        )

    # Enforce hard caps and validate country_code
    country_code = (plan.country_code or req.country_code or "in").strip().lower()
    if country_code not in SUPPORTED_ADZUNA_COUNTRIES:
        notes.append(
            f"Unsupported country_code '{country_code}' in plan; falling back to 'us' or flagging."
        )

    variants = [v.strip() for v in plan.title_variants if v and v.strip()][:4]
    if not variants:
        variants = [req.role]

    bounded_plan = SearchPlan(
        title_variants=variants,
        location=plan.location.strip() or req.location,
        country_code=country_code,
        max_days_old=max(1, min(plan.max_days_old, 90)),
        target_postings=max(10, min(plan.target_postings, 250)),
        page_cap=max(1, min(plan.page_cap, 5)),
    )

    notes.append(
        f"Planned search: variants={bounded_plan.title_variants}, "
        f"location='{bounded_plan.location}', country={bounded_plan.country_code}, "
        f"max_days_old={bounded_plan.max_days_old}, page_cap={bounded_plan.page_cap}"
    )
    return {"search_plan": bounded_plan, "run_notes": notes}


def approve_plan(state: ScoutState) -> dict:
    """Optional second HITL pause allowing the user to approve or edit the SearchPlan."""
    if not state.get("require_plan_approval"):
        return {}

    plan = state.get("search_plan")
    if plan is None:
        return {}

    response = interrupt({"type": "plan_approval", "plan": plan.model_dump()})
    if isinstance(response, dict):
        variants = response.get("title_variants") or plan.title_variants
        if isinstance(variants, str):
            variants = [v.strip() for v in variants.split(",") if v.strip()]
        max_days = int(response.get("max_days_old", plan.max_days_old))
        location = str(response.get("location", plan.location)).strip() or plan.location
        updated = plan.model_copy(
            update={
                "title_variants": variants[:4],
                "max_days_old": max(1, min(max_days, 90)),
                "location": location,
            }
        )
        return {
            "search_plan": updated,
            "run_notes": [f"Plan approved/updated by user: variants={updated.title_variants}, max_days_old={updated.max_days_old}"],
        }

    return {"run_notes": ["Plan approved by user without changes."]}
