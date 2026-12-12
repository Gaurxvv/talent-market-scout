"""Fetch, deduplication, relevance pre-filter, and broadening nodes."""

from __future__ import annotations

import re
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from scout.config import get_llm
from scout.prompts import FETCH_TOOL_CALL_PROMPT
from scout.state import HiringRequest, ScoutState, SearchPlan
from scout.tools.adzuna import search_jobs

_STOPWORDS = {
    "a", "an", "and", "or", "the", "of", "in", "for", "to", "with", "at", "on",
    "sr", "senior", "jr", "junior", "lead", "principal", "staff", "i", "ii", "iii",
}

_COUNTRY_BROAD_LOCATION: dict[str, str] = {
    "in": "India",
    "us": "United States",
    "gb": "United Kingdom",
    "ca": "Canada",
    "au": "Australia",
    "de": "Germany",
    "sg": "Singapore",
}


def _norm_text(value: str | None) -> str:
    """Lowercase and collapse whitespace for secondary deduplication."""
    if not value:
        return ""
    return " ".join(value.lower().split())


def _tokenize_title(title: str) -> set[str]:
    """Extract meaningful lowercase tokens from a job title."""
    tokens = set(re.findall(r"[a-z0-9]+", title.lower()))
    meaningful = tokens - _STOPWORDS
    return meaningful if meaningful else tokens


def dedupe_postings(postings: list[dict]) -> tuple[list[dict], int]:
    """Deduplicate postings by Adzuna id and normalised (title, company, location).

    Returns (unique_postings, n_removed_duplicates).
    """
    seen_ids: set[str] = set()
    seen_tuples: set[tuple[str, str, str]] = set()
    unique: list[dict] = []
    removed = 0

    for item in postings:
        item_id = str(item.get("id")) if item.get("id") is not None else ""
        sig = (
            _norm_text(item.get("title")),
            _norm_text(item.get("company")),
            _norm_text(item.get("location")),
        )

        if (item_id and item_id in seen_ids) or (any(sig) and sig in seen_tuples):
            removed += 1
            continue

        if item_id:
            seen_ids.add(item_id)
        if any(sig):
            seen_tuples.add(sig)
        unique.append(item)

    return unique, removed


def filter_relevant_postings(postings: list[dict], title_variants: list[str]) -> list[dict]:
    """Cheap code-level relevance filter using token overlap with title_variants."""
    if not title_variants:
        return list(postings)

    variant_tokens = [_tokenize_title(v) for v in title_variants if v.strip()]
    variant_lowers = [v.lower().strip() for v in title_variants if v.strip()]

    relevant: list[dict] = []
    for posting in postings:
        title = str(posting.get("title") or "")
        title_lower = title.lower()
        if any(v in title_lower for v in variant_lowers):
            relevant.append(posting)
            continue

        p_tokens = _tokenize_title(title)
        if any(p_tokens & vt for vt in variant_tokens):
            relevant.append(posting)

    return relevant


def _widen_location(location: str, country_code: str) -> str:
    """Widen a city-level location to a state/region or country."""
    if "," in location:
        # e.g. "Austin, TX" -> "TX" or country fallback
        parts = [p.strip() for p in location.split(",") if p.strip()]
        if len(parts) >= 2:
            return parts[-1]
    return _COUNTRY_BROAD_LOCATION.get(country_code.lower(), location)


def _broaden_variants(variants: list[str], role: str) -> list[str]:
    """Add broader title variants by stripping seniority/modifiers from the role."""
    tokens = [t for t in role.split() if t.lower() not in _STOPWORDS]
    candidates = list(variants)
    if tokens:
        base = " ".join(tokens)
        if base not in candidates:
            candidates.append(base)
        if len(tokens) > 1 and tokens[-1] not in candidates:
            candidates.append(tokens[-1])
    return candidates[:6]


def fetch_postings(state: ScoutState) -> dict:
    """Fetch postings via LLM tool-calling (`search_jobs`), dedupe, and pre-filter."""
    plan = state.get("search_plan")
    if plan is None:
        return {"run_notes": ["fetch_postings skipped: no search_plan available."]}

    max_calls = max(1, plan.page_cap * max(1, len(plan.title_variants)))
    notes: list[str] = []
    fetched: list[dict] = []
    calls_made = 0

    try:
        llm_with_tools = get_llm().bind_tools([search_jobs])
        messages = [
            SystemMessage(content=FETCH_TOOL_CALL_PROMPT),
            HumanMessage(
                content=(
                    f"SearchPlan: title_variants={plan.title_variants}, "
                    f"location='{plan.location}', country='{plan.country_code}', "
                    f"max_days_old={plan.max_days_old}, target_postings={plan.target_postings}, "
                    f"page_cap={plan.page_cap}. Max tool calls allowed: {max_calls}."
                )
            ),
        ]

        # Bounded tool-calling loop
        for _ in range(max_calls):
            ai_msg = llm_with_tools.invoke(messages)
            messages.append(ai_msg)
            tool_calls = getattr(ai_msg, "tool_calls", None) or []
            if not tool_calls:
                break

            for tc in tool_calls:
                if calls_made >= max_calls:
                    notes.append(f"Reached tool-call cap ({max_calls}); stopping fetch.")
                    break
                calls_made += 1
                args = dict(tc.get("args") or {})
                try:
                    result = search_jobs.invoke(args)
                except Exception as exc:
                    result = {"error": str(exc), "postings": [], "count": 0}

                if isinstance(result, dict):
                    if result.get("error"):
                        notes.append(f"search_jobs error: {result['error']}")
                    batch = result.get("postings") or []
                    fetched.extend(batch)
                    tool_summary = (
                        f"Returned {len(batch)} postings (total={result.get('count', 0)}, "
                        f"error={result.get('error')})"
                    )
                else:
                    tool_summary = "Unexpected tool response format"

                messages.append(
                    ToolMessage(content=tool_summary, tool_call_id=str(tc.get("id", calls_made)))
                )

            if calls_made >= max_calls or len(fetched) >= plan.target_postings:
                break
    except Exception as exc:
        notes.append(f"fetch_postings LLM/tool loop error: {exc}")

    combined = list(state.get("raw_postings") or []) + fetched
    unique_postings, n_removed = dedupe_postings(combined)
    relevant_postings = filter_relevant_postings(unique_postings, plan.title_variants)
    prefilter_excluded = len(unique_postings) - len(relevant_postings)

    notes.append(
        f"Fetch pass complete: calls={calls_made}, newly_fetched={len(fetched)}, "
        f"after_dedupe={len(unique_postings)} (removed {n_removed} duplicates), "
        f"relevant_prefilter={len(relevant_postings)} (excluded {prefilter_excluded} by title pre-filter)"
    )

    return {
        "raw_postings": unique_postings,
        "relevant_postings": relevant_postings,
        "run_notes": notes,
    }


def broaden_search(state: ScoutState) -> dict:
    """Broaden search in a fixed order: (1) more variants + 60d, (2) wider location + drop seniority."""
    retry_count = state.get("retry_count", 0) + 1
    plan = state.get("search_plan")
    req = state["request"]

    if plan is None:
        return {
            "retry_count": retry_count,
            "run_notes": [f"Broaden attempt {retry_count}: no search_plan to broaden."],
        }

    if retry_count == 1:
        new_variants = _broaden_variants(plan.title_variants, req.role)
        updated_plan = plan.model_copy(
            update={"title_variants": new_variants, "max_days_old": 60}
        )
        note = (
            f"Broaden attempt 1: extended max_days_old 30->60, "
            f"title_variants={new_variants}"
        )
        return {
            "retry_count": retry_count,
            "search_plan": updated_plan,
            "run_notes": [note],
        }

    # Attempt 2 (and any defensive fallback): widen location and drop seniority
    wider_loc = _widen_location(plan.location, plan.country_code)
    updated_plan = plan.model_copy(update={"location": wider_loc})
    updated_req = req.model_copy(update={"seniority": None}) if req.seniority else req
    note = (
        f"Broaden attempt {retry_count}: widened location '{plan.location}'->'{wider_loc}' "
        f"and dropped seniority filter"
    )
    return {
        "retry_count": retry_count,
        "search_plan": updated_plan,
        "request": updated_req,
        "run_notes": [note],
    }
