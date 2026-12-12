"""Phase 7 (CP19) tests for approve_plan interrupt, InMemoryStore currency memory, and app.py."""

from __future__ import annotations

import py_compile
from types import SimpleNamespace
from unittest.mock import patch

from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from scout.cli import initial_state
from scout.graph import compile_graph
from scout.schemas import BatchExtraction, ClarityCheck, PostingExtraction
from scout.state import HiringRequest, SearchPlan


def _fake_llm():
    class _LLM:
        def with_structured_output(self, schema):
            if schema is ClarityCheck:
                return SimpleNamespace(
                    invoke=lambda _m: ClarityCheck(is_clear=True, questions=[], reasons=["clear"])
                )
            if schema is SearchPlan:
                return SimpleNamespace(
                    invoke=lambda _m: SearchPlan(
                        title_variants=["Data Analyst"], location="Bangalore", country_code="in"
                    )
                )
            if schema is BatchExtraction:
                return SimpleNamespace(
                    invoke=lambda _m: BatchExtraction(
                        batch_id=0,
                        extractions=[
                            PostingExtraction(posting_id=str(i), is_relevant=True, skills=["SQL"])
                            for i in range(16)
                        ],
                    )
                )
            return SimpleNamespace(invoke=lambda _m: None)

        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            return SimpleNamespace(
                tool_calls=[
                    {
                        "id": "c1",
                        "name": "search_jobs",
                        "args": {"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1},
                    }
                ]
            )

    return _LLM()


def test_cp19_approve_plan_second_interrupt_and_edit():
    llm = _fake_llm()
    mock_results = {
        "count": 16,
        "results": [
            {
                "id": str(i),
                "title": "Data Analyst",
                "company": {"display_name": f"Comp {i}"},
                "location": {"display_name": "Bangalore"},
                "description": "SQL",
                "created": "2026-12-01T00:00:00Z",
            }
            for i in range(16)
        ],
    }

    with (
        patch("scout.nodes.clarify.get_llm", return_value=llm),
        patch("scout.nodes.plan.get_llm", return_value=llm),
        patch("scout.nodes.fetch.get_llm", return_value=llm),
        patch("scout.nodes.analyse.get_llm", return_value=llm),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value=mock_results),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        mock_settings.return_value.fallback_llm_model = None

        graph = compile_graph()
        cfg = {"configurable": {"thread_id": "cp19-plan-approval"}}
        first = graph.invoke(
            initial_state(
                HiringRequest(role="Data Analyst", location="Bangalore"),
                require_plan_approval=True,
            ),
            cfg,
        )
        assert "__interrupt__" in first
        payload = first["__interrupt__"][0].value
        assert payload["type"] == "plan_approval"

        resumed = graph.invoke(
            Command(resume={"title_variants": "Data Analyst, BI Analyst", "max_days_old": 45}),
            cfg,
        )
        assert "__interrupt__" not in resumed
        assert resumed["search_plan"].title_variants == ["Data Analyst", "BI Analyst"]
        assert resumed["search_plan"].max_days_old == 45
        assert any("Plan approved/updated" in n for n in resumed["run_notes"])


def test_cp19_in_memory_store_persists_preferred_currency():
    llm = _fake_llm()
    mock_results = {"count": 0, "results": []}
    store = InMemoryStore()

    with (
        patch("scout.nodes.clarify.get_llm", return_value=llm),
        patch("scout.nodes.plan.get_llm", return_value=llm),
        patch("scout.nodes.fetch.get_llm", return_value=llm),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value=mock_results),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"

        graph = compile_graph(store=store)
        # Run 1 sets currency="USD"
        r1 = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Bangalore", currency="USD")),
            {"configurable": {"thread_id": "mem-1", "user_id": "alice"}},
        )
        assert r1["request"].currency == "USD"

        # Run 2 omits currency on a new thread_id -> loaded from InMemoryStore
        r2 = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Bangalore")),
            {"configurable": {"thread_id": "mem-2", "user_id": "alice"}},
        )
        assert r2["request"].currency == "USD"
        assert any("Loaded preferred currency 'USD'" in n for n in r2["run_notes"])


def test_cp19_streamlit_app_compiles():
    py_compile.compile("app.py", doraise=True)
