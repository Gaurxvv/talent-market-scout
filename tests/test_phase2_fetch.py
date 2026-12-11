"""Phase 2 tests verifying CP4 (tool call), CP6 (fetch/broaden loop), and CP7 (dedupe & relevance)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scout.cli import initial_state
from scout.config import MAX_RETRIES
from scout.graph import compile_graph
from scout.nodes.fetch import dedupe_postings, fetch_postings, filter_relevant_postings
from scout.schemas import ClarityCheck
from scout.state import HiringRequest, SearchPlan
from scout.tools.adzuna import search_jobs

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "adzuna_sample.json"


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_cp4_search_jobs_fixture_and_trimmed_fields():
    fixture = _load_fixture()
    with (
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value=fixture),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"

        res = search_jobs.invoke(
            {"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1}
        )
        assert res["error"] is None
        assert res["count"] == 4
        assert len(res["postings"]) == 4
        first = res["postings"][0]
        for key in ("id", "title", "company", "location", "salary_min", "salary_max", "created"):
            assert key in first


def test_cp4_fetch_postings_uses_model_tool_calls():
    fixture = _load_fixture()
    ai_tool_msg = SimpleNamespace(
        tool_calls=[
            {
                "id": "call-1",
                "name": "search_jobs",
                "args": {"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1},
            }
        ]
    )
    ai_done_msg = SimpleNamespace(tool_calls=[])

    class _FakeToolLLM:
        def __init__(self):
            self._msgs = [ai_tool_msg, ai_done_msg]

        def bind_tools(self, _tools):
            return self

        def invoke(self, _messages):
            return self._msgs.pop(0)

    state = initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"))
    state["search_plan"] = SearchPlan(
        title_variants=["Data Analyst"],
        location="Bangalore",
        country_code="in",
    )

    with (
        patch("scout.nodes.fetch.get_llm", return_value=_FakeToolLLM()),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value=fixture),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        out = fetch_postings(state)

    # 4 raw in fixture -> 2 duplicates removed -> 2 unique -> 1 irrelevant removed -> 1 relevant
    assert len(out["raw_postings"]) == 2
    assert len(out["relevant_postings"]) == 1
    assert out["relevant_postings"][0]["id"] == "1001"
    assert any("removed 2 duplicates" in n for n in out["run_notes"])


def test_cp7_dedupe_and_relevance_filter():
    postings = [
        {"id": "1", "title": "Data Analyst", "company": "Acme", "location": "Bangalore"},
        {"id": "1", "title": "Data Analyst", "company": "Acme", "location": "Bangalore"},
        {"id": "2", "title": "  data analyst ", "company": "ACME", "location": "bangalore"},
        {"id": "3", "title": "Senior Business Analyst", "company": "Beta", "location": "Bangalore"},
        {"id": "4", "title": "Truck Driver", "company": "Gamma", "location": "Bangalore"},
    ]
    unique, removed = dedupe_postings(postings)
    assert removed == 2
    assert [p["id"] for p in unique] == ["1", "3", "4"]

    relevant = filter_relevant_postings(unique, ["Data Analyst", "Business Analyst"])
    assert [p["id"] for p in relevant] == ["1", "3"]


def test_cp6_niche_query_broadens_at_most_twice():
    class _FakeStructured:
        def __init__(self, obj):
            self._obj = obj

        def invoke(self, _msgs):
            return self._obj

    class _FakeLLM:
        def with_structured_output(self, schema):
            if schema is ClarityCheck:
                return _FakeStructured(ClarityCheck(is_clear=True, questions=[], reasons=["clear"]))
            return _FakeStructured(
                SearchPlan(
                    title_variants=["Quantum Cobol Architect"],
                    location="Smalltown, TX",
                    country_code="us",
                )
            )

        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            # Each fetch pass returns 1 tool call then stops
            return SimpleNamespace(
                tool_calls=[
                    {
                        "id": "c1",
                        "name": "search_jobs",
                        "args": {
                            "what": "Quantum Cobol Architect",
                            "where": "Smalltown, TX",
                            "country": "us",
                            "page": 1,
                        },
                    }
                ]
            )

    niche_response = {
        "count": 2,
        "results": [
            {
                "id": "99",
                "title": "Quantum Cobol Architect",
                "company": {"display_name": "NicheCo"},
                "location": {"display_name": "Smalltown, TX"},
                "description": "Rare role",
                "created": "2026-12-01T00:00:00Z",
            }
        ],
    }

    with (
        patch("scout.nodes.clarify.get_llm", return_value=_FakeLLM()),
        patch("scout.nodes.plan.get_llm", return_value=_FakeLLM()),
        patch("scout.nodes.fetch.get_llm", return_value=_FakeLLM()),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value=niche_response),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"

        graph = compile_graph()
        config = {"configurable": {"thread_id": "cp6-niche"}}
        result = graph.invoke(
            initial_state(
                HiringRequest(
                    role="Quantum Cobol Architect",
                    location="Smalltown, TX",
                    seniority="Senior",
                    country_code="us",
                )
            ),
            config,
        )

    assert result["retry_count"] == MAX_RETRIES
    broaden_notes = [n for n in result["run_notes"] if "Broaden attempt" in n]
    assert len(broaden_notes) == 2
    assert "max_days_old 30->60" in broaden_notes[0]
    assert "widened location" in broaden_notes[1]
    assert result["brief"] is not None
