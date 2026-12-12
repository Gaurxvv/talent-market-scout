"""Batch extraction (Send worker), location/sample validation, and Python aggregation."""

from __future__ import annotations

import json
import re
from langchain_core.messages import HumanMessage, SystemMessage
from tenacity import retry, stop_after_attempt, wait_fixed

from scout.analytics.confidence import HIGH_MIN_POSTINGS
from scout.analytics.demand import compute_demand_stats
from scout.analytics.salary import compute_salary_stats
from scout.analytics.skills import aggregate_skills
from scout.config import get_llm, load_settings
from scout.prompts import EXTRACT_BATCH_PROMPT
from scout.schemas import BatchExtraction, MarketAnalysis, PostingExtraction
from scout.state import ScoutState

# Metro-area expansions so nearby satellite cities are recognised & documented honestly
_METRO_ALIASES: dict[str, set[str]] = {
    "delhi": {"delhi", "new delhi", "ncr", "noida", "gurugram", "gurgaon", "faridabad", "ghaziabad"},
    "bangalore": {"bangalore", "bengaluru"},
    "bengaluru": {"bangalore", "bengaluru"},
    "mumbai": {"mumbai", "navi mumbai", "thane"},
    "austin": {"austin", "round rock"},
    "london": {"london", "greater london"},
}

_BROAD_LOCATIONS = {
    "india", "united states", "usa", "us", "united kingdom", "uk", "gb",
    "texas", "california", "karnataka", "maharashtra", "canada", "australia", "germany",
}


def _location_matches(posting_loc: str, target_loc: str) -> tuple[bool, bool]:
    """Check whether posting_loc matches target_loc.

    Returns (matches, used_metro_expansion).
    """
    target_clean = target_loc.lower().strip()
    if not target_clean or target_clean in _BROAD_LOCATIONS:
        return True, False

    target_tokens = [t for t in re.findall(r"[a-z0-9]+", target_clean) if len(t) > 2]
    if not target_tokens:
        return True, False

    p_lower = (posting_loc or "").lower().strip()
    if not p_lower:
        return True, False

    # Direct token match (e.g. "austin" in "Austin, Travis County")
    if any(tok in p_lower for tok in target_tokens):
        return True, False

    # Metro alias match (e.g. "delhi" -> "noida", "gurugram")
    for tok in target_tokens:
        aliases = _METRO_ALIASES.get(tok)
        if aliases and any(alias in p_lower for alias in aliases):
            return True, True

    # Allow country-only Adzuna labels (e.g. "India", "UK") when Adzuna doesn't include city
    if p_lower in _BROAD_LOCATIONS:
        return True, False

    return False, False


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
    """Validate location & sample size, then aggregate batch extractions in pure Python."""
    raw_postings = state.get("raw_postings") or []
    pre_filtered = state.get("relevant_postings") or []
    batch_results = state.get("batch_results") or []
    req = state["request"]
    plan = state.get("search_plan")

    prefilter_excluded = max(0, len(raw_postings) - len(pre_filtered))
    postings_by_id = {str(p.get("id", "")): p for p in pre_filtered}

    relevant_extractions: list[PostingExtraction] = []
    seen_ext_ids: set[str] = set()
    llm_irrelevant_excluded = 0

    for batch in batch_results:
        for ext in batch.extractions:
            if ext.posting_id in seen_ext_ids:
                continue
            seen_ext_ids.add(ext.posting_id)
            if not ext.is_relevant:
                llm_irrelevant_excluded += 1
                continue
            relevant_extractions.append(ext)

    target_loc = plan.location if plan else req.location
    relevant_postings: list[dict] = []
    valid_extractions: list[PostingExtraction] = []
    location_excluded = 0
    used_metro = False

    for ext in relevant_extractions:
        posting = postings_by_id.get(ext.posting_id)
        if posting is None:
            continue
        loc_ok, metro_hit = _location_matches(str(posting.get("location") or ""), target_loc)
        if not loc_ok:
            location_excluded += 1
            continue
        if metro_hit:
            used_metro = True
        relevant_postings.append(posting)
        valid_extractions.append(ext)

    extractions_by_id = {ext.posting_id: ext for ext in valid_extractions}
    country_code = (plan.country_code if plan else None) or req.country_code or "in"
    max_days_old = plan.max_days_old if plan else 30

    salary_res = compute_salary_stats(
        postings=relevant_postings,
        extractions_by_id=extractions_by_id,
        country_code=country_code,
        target_currency=req.currency,
    )
    demand_res = compute_demand_stats(relevant_postings)
    top_skills = aggregate_skills(valid_extractions, top_n=10)

    validation_warnings: list[str] = []
    if len(relevant_postings) < HIGH_MIN_POSTINGS:
        validation_warnings.append(
            f"Small snapshot sample ({len(relevant_postings)} postings < {HIGH_MIN_POSTINGS}); "
            "outlook marked Inconclusive without a historical baseline."
        )
    if used_metro:
        validation_warnings.append(
            f"Location '{target_loc}' includes nearby metro-area postings (e.g. NCR/satellite cities)."
        )
    if location_excluded:
        validation_warnings.append(
            f"Excluded {location_excluded} posting(s) whose location did not match '{target_loc}'."
        )

    analysis = MarketAnalysis(
        total_fetched=len(raw_postings),
        total_after_dedupe=len(raw_postings),
        prefilter_excluded=prefilter_excluded,
        llm_irrelevant_excluded=llm_irrelevant_excluded,
        location_excluded=location_excluded,
        relevant_count=len(relevant_postings),
        relevant_posting_ids=[str(p.get("id", "")) for p in relevant_postings],
        posted_last_7d_pct=demand_res.posted_last_7d_pct,
        posted_last_14d_pct=demand_res.posted_last_14d_pct,
        posted_last_30d_pct=demand_res.posted_last_30d_pct,
        query_max_days_old=max_days_old,
        top_employers=demand_res.top_employers,
        distinct_employers=demand_res.distinct_employers,
        salary_band=salary_res.salary_band,
        outliers_dropped=salary_res.outliers_dropped,
        predicted_salaries_excluded=salary_res.predicted_excluded,
        top_skills=top_skills,
        validation_warnings=validation_warnings,
    )

    notes = [
        f"Merged analysis for {analysis.relevant_count} relevant postings "
        f"(excluded: {prefilter_excluded} title pre-filter, "
        f"{llm_irrelevant_excluded} LLM irrelevant, {location_excluded} location mismatch)."
    ]
    if salary_res.predicted_excluded:
        notes.append(
            f"Excluded {salary_res.predicted_excluded} predicted salaries (salary_is_predicted=1)."
        )
    if salary_res.outliers_dropped:
        notes.append(f"Dropped {salary_res.outliers_dropped} salary outliers (<1% or >100x median).")
    notes.extend(salary_res.assumptions)
    for w in validation_warnings:
        notes.append(f"Assumption: {w}")

    return {"analysis": analysis, "run_notes": notes}
