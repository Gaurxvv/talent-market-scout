"""CP5: Unit tests for graph conditional routing functions."""

from __future__ import annotations

from scout.config import MAX_RETRIES, MIN_POSTINGS
from scout.graph import route_after_clarity, route_after_fetch
from scout.state import HiringRequest


def _base_state(**overrides) -> dict:
    state = {
        "request": HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"),
        "needs_clarification": False,
        "clarifying_questions": [],
        "answers": {},
        "clarify_rounds": 0,
        "search_plan": None,
        "raw_postings": [],
        "relevant_postings": [],
        "retry_count": 0,
        "batch_results": [],
        "analysis": None,
        "brief": None,
        "run_notes": [],
    }
    state.update(overrides)
    return state


def test_route_after_clarity_clear():
    assert route_after_clarity(_base_state(needs_clarification=False)) == "plan_search"


def test_route_after_clarity_unclear():
    assert route_after_clarity(_base_state(needs_clarification=True)) == "ask_user"


def test_route_after_fetch_enough_postings():
    postings = [{"id": str(i)} for i in range(MIN_POSTINGS)]
    assert route_after_fetch(_base_state(relevant_postings=postings, retry_count=0)) == "prepare_batches"


def test_route_after_fetch_too_few_with_retries_left():
    postings = [{"id": str(i)} for i in range(MIN_POSTINGS - 1)]
    assert route_after_fetch(_base_state(relevant_postings=postings, retry_count=0)) == "broaden_search"
    assert route_after_fetch(_base_state(relevant_postings=postings, retry_count=1)) == "broaden_search"


def test_route_after_fetch_too_few_retries_exhausted():
    postings = [{"id": str(i)} for i in range(MIN_POSTINGS - 1)]
    assert (
        route_after_fetch(_base_state(relevant_postings=postings, retry_count=MAX_RETRIES))
        == "prepare_batches"
    )
    assert (
        route_after_fetch(_base_state(relevant_postings=postings, retry_count=MAX_RETRIES + 1))
        == "prepare_batches"
    )
