"""Typed graph state and request/plan models for Talent Market Scout."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict
from pydantic import BaseModel

from scout.schemas import BatchExtraction, MarketAnalysis, MarketBrief


def add_unique_by_id(existing: list[dict], new_items: list[dict]) -> list[dict]:
    """Reducer that merges posting lists while deduplicating by Adzuna posting id."""
    seen: set[str] = {str(item.get("id")) for item in existing if item.get("id") is not None}
    merged = list(existing)
    for item in new_items:
        item_id = str(item.get("id")) if item.get("id") is not None else None
        if item_id is not None and item_id in seen:
            continue
        if item_id is not None:
            seen.add(item_id)
        merged.append(item)
    return merged


class HiringRequest(BaseModel):
    """Normalised user hiring request passed through the graph."""

    role: str  # target job title or role description
    location: str  # target city, state/region, or country
    seniority: str | None = None  # optional seniority level (e.g. "Senior", "Junior")
    work_mode: Literal["remote", "onsite", "hybrid", "any"] = "any"  # work arrangement filter
    currency: str | None = None  # target reporting currency, e.g. "INR"
    country_code: str | None = None  # 2-letter Adzuna country code, e.g. "in", "us", "gb"


class SearchPlan(BaseModel):
    """Structured Adzuna search strategy generated from the clarified request."""

    title_variants: list[str]  # 2-4 search title variants, e.g. ["data analyst", "business analyst"]
    location: str  # location string passed to Adzuna `where`
    country_code: str  # validated 2-letter Adzuna country code
    max_days_old: int = 30  # recency window in days (widened on retry)
    target_postings: int = 100  # desired posting volume before stopping pagination
    page_cap: int = 5  # hard cap on pages per variant to protect API rate limits


class ScoutState(TypedDict):
    """Shared LangGraph state; every field has a single clear responsibility."""

    request: HiringRequest  # validated and normalised hiring request
    needs_clarification: bool  # flag set by check_clarity to drive route_after_clarity
    clarifying_questions: list[str]  # 1-3 targeted questions shown during interrupt
    answers: dict[str, str]  # mapping of question -> user's answer from resume
    clarify_rounds: int  # number of clarification rounds completed (capped at 2)
    search_plan: SearchPlan | None  # structured query plan produced by plan_search
    require_plan_approval: bool  # optional flag enabling the second HITL pause on SearchPlan
    raw_postings: Annotated[list[dict], add_unique_by_id]  # deduplicated Adzuna postings
    relevant_postings: list[dict]  # postings remaining after code-level relevance filter
    retry_count: int  # number of broaden_search attempts executed (max 2)
    batch_results: Annotated[list[BatchExtraction], operator.add]  # fan-in from Send workers
    analysis: MarketAnalysis | None  # pure-Python aggregated market statistics
    brief: MarketBrief | None  # final structured market brief
    run_notes: Annotated[list[str], operator.add]  # append-only audit log of assumptions/failures
