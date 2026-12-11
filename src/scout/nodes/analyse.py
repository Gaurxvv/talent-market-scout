"""Batch extraction (Send worker) and pure-Python aggregation nodes."""

from __future__ import annotations

import json
from langchain_core.messages import HumanMessage, SystemMessage
from tenacity import retry, stop_after_attempt, wait_fixed

from scout.analytics.demand import compute_demand_stats
from scout.analytics.salary import compute_salary_stats
from scout.analytics.skills import aggregate_skills
from scout.config import get_llm, load_settings
from scout.prompts import EXTRACT_BATCH_PROMPT
from scout.schemas import BatchExtraction, MarketAnalysis, PostingExtraction
from scout.state import ScoutState


@retry(stop=stop_after_attempt(2), wait=wait_fixed(0.2), reraise=True)
def _invoke_batch_extraction(model_override: str | None, payload: str) -> BatchExtraction:
    """Invoke structured batch extraction with up to 2 attempts."""
    llm = get_llm(model_override=model_override).with_structured_output(BatchExtraction)
    return llm.invoke(
        [SystemMessage(content=EXTRACT_BATCH_PROMPT), HumanMessage(content=payload)]
    )


def analyse_batch(state: dict) -> dict:
    """Extract structured skills, relevance, and explicit salary per posting in one batch."""
    postings: list[dict] = state.get("postings") or []
    batch_id: int = state.get("batch_id", 0)
    role: str = state.get("role", "")

    if not postings:
        return {"batch_results": [BatchExtraction(batch_id=batch_id, extractions=[])]}

    compact_postings = [
        {
            "posting_id": str(p.get("id", "")),
            "title": p.get("title", ""),
            "company": p.get("company", ""),
            "location": p.get("location", ""),
            "description": p.get("description", ""),
            "salary_min": p.get("salary_min"),
            "salary_max": p.get("salary_max"),
            "salary_is_predicted": p.get("salary_is_predicted", "0"),
        }
        for p in postings
    ]
    payload = json.dumps({"target_role": role, "postings": compact_postings})

    try:
        result = _invoke_batch_extraction(None, payload)
        result.batch_id = batch_id
        return {"batch_results": [result]}
    except Exception as primary_exc:
        fallback_model = None
        try:
            fallback_model = load_settings().fallback_llm_model
        except Exception:
            fallback_model = None

        if fallback_model:
            try:
                result = _invoke_batch_extraction(fallback_model, payload)
                result.batch_id = batch_id
                return {
                    "batch_results": [result],
                    "run_notes": [
                        f"Batch {batch_id} primary LLM failed ({primary_exc}); "
                        f"succeeded with fallback model '{fallback_model}'."
                    ],
                }
            except Exception as fb_exc:
                return {
                    "batch_results": [BatchExtraction(batch_id=batch_id, extractions=[])],
                    "run_notes": [
                        f"Batch {batch_id} skipped: primary ({primary_exc}) and "
                        f"fallback ({fb_exc}) failed."
                    ],
                }

        return {
            "batch_results": [BatchExtraction(batch_id=batch_id, extractions=[])],
            "run_notes": [f"Batch {batch_id} skipped after extraction failure: {primary_exc}"],
        }


def merge_analysis(state: ScoutState) -> dict:
    """Aggregate all batch extractions into MarketAnalysis using pure Python."""
    raw_postings = state.get("raw_postings") or []
    pre_filtered = state.get("relevant_postings") or []
    batch_results = state.get("batch_results") or []
    req = state["request"]

    postings_by_id = {str(p.get("id", "")): p for p in pre_filtered}

    relevant_extractions: list[PostingExtraction] = []
    seen_ext_ids: set[str] = set()
    for batch in batch_results:
        for ext in batch.extractions:
            if not ext.is_relevant:
                continue
            if ext.posting_id in seen_ext_ids:
                continue
            seen_ext_ids.add(ext.posting_id)
            relevant_extractions.append(ext)

    relevant_postings = [
        postings_by_id[ext.posting_id]
        for ext in relevant_extractions
        if ext.posting_id in postings_by_id
    ]
    extractions_by_id = {ext.posting_id: ext for ext in relevant_extractions}

    country_code = (
        (state.get("search_plan").country_code if state.get("search_plan") else None)
        or req.country_code
        or "in"
    )

    salary_res = compute_salary_stats(
        postings=relevant_postings,
        extractions_by_id=extractions_by_id,
        country_code=country_code,
        target_currency=req.currency,
    )
    demand_res = compute_demand_stats(relevant_postings)
    top_skills = aggregate_skills(relevant_extractions, top_n=10)

    analysis = MarketAnalysis(
        total_fetched=len(raw_postings),
        total_after_dedupe=len(raw_postings),
        relevant_count=len(relevant_postings),
        relevant_posting_ids=[str(p.get("id", "")) for p in relevant_postings],
        posted_last_7d_pct=demand_res.posted_last_7d_pct,
        posted_last_14d_pct=demand_res.posted_last_14d_pct,
        posted_last_30d_pct=demand_res.posted_last_30d_pct,
        top_employers=demand_res.top_employers,
        distinct_employers=demand_res.distinct_employers,
        salary_band=salary_res.salary_band,
        outliers_dropped=salary_res.outliers_dropped,
        predicted_salaries_excluded=salary_res.predicted_excluded,
        top_skills=top_skills,
    )

    notes = [f"Merged analysis for {analysis.relevant_count} relevant postings."]
    if salary_res.predicted_excluded:
        notes.append(
            f"Excluded {salary_res.predicted_excluded} predicted salaries (salary_is_predicted=1)."
        )
    if salary_res.outliers_dropped:
        notes.append(f"Dropped {salary_res.outliers_dropped} salary outliers (<1% or >100x median).")
    notes.extend(salary_res.assumptions)

    return {"analysis": analysis, "run_notes": notes}
