"""Phase 5 tests verifying CP12 (edge cases) and CP13 (zero-postings brief)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from scout.cli import initial_state
from scout.graph import compile_graph
from scout.nodes.brief import allowed_numbers_from_analysis, extract_numbers, render_markdown
from scout.schemas import ClarityCheck, MarketBrief
from scout.state import HiringRequest, SearchPlan
from scout.tools.adzuna import search_jobs


def _clear_llm(role: str = "Data Analyst", location: str = "Nowhere", country_code: str = "us"):
    class _FakeLLM:
        def with_structured_output(self, schema):
            if schema is ClarityCheck:
                return SimpleNamespace(
                    invoke=lambda _m: ClarityCheck(is_clear=True, questions=[], reasons=["clear"])
                )
            if schema is SearchPlan:
                return SimpleNamespace(
                    invoke=lambda _m: SearchPlan(
                        title_variants=[role], location=location, country_code=country_code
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
                        "args": {"what": role, "where": location, "country": country_code, "page": 1},
                    }
                ]
            )

    return _FakeLLM()


def test_cp13_zero_postings_produces_minimal_low_confidence_brief():
    llm = _clear_llm()
    with (
        patch("scout.nodes.clarify.get_llm", return_value=llm),
        patch("scout.nodes.plan.get_llm", return_value=llm),
        patch("scout.nodes.fetch.get_llm", return_value=llm),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value={"count": 0, "results": []}),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"

        graph = compile_graph()
        result = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Nowhere", country_code="us")),
            {"configurable": {"thread_id": "cp13-zero"}},
        )

    brief: MarketBrief = result["brief"]
    assert isinstance(brief, MarketBrief)
    assert "Insufficient data" in brief.summary
    assert "Insufficient evidence" in brief.hiring_outlook.reason
    assert brief.recommendations.salary_band is None
    assert brief.recommendations.top_skills == []
    assert all(ins.confidence == "Low" for ins in brief.insights)
    assert all(ins.supporting_postings == 0 for ins in brief.insights)

    md = render_markdown(brief, role="Data Analyst", location="Nowhere")
    untraceable = extract_numbers(md) - allowed_numbers_from_analysis(
        result["analysis"], brief.run_notes
    )
    assert untraceable == set()


def test_cp12_adzuna_429_and_timeout_degrade_gracefully():
    """HTTP 429 and timeouts retry and then return structured error without crashing."""
    resp_429 = MagicMock()
    resp_429.status_code = 429

    client_mock = MagicMock()
    client_mock.__enter__.return_value = client_mock
    client_mock.get.return_value = resp_429

    with (
        patch("scout.tools.adzuna.httpx.Client", return_value=client_mock),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
        patch("time.sleep", return_value=None),
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        res_429 = search_jobs.invoke(
            {"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1}
        )

    assert res_429["postings"] == []
    assert "429" in res_429["error"]

    client_timeout = MagicMock()
    client_timeout.__enter__.return_value = client_timeout
    client_timeout.get.side_effect = httpx.TimeoutException("Request timed out")

    with (
        patch("scout.tools.adzuna.httpx.Client", return_value=client_timeout),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
        patch("time.sleep", return_value=None),
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        res_timeout = search_jobs.invoke(
            {"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1}
        )

    assert res_timeout["postings"] == []
    assert "Adzuna request failed" in res_timeout["error"]


def test_cp12_unsupported_country_records_error_and_continues():
    res = search_jobs.invoke(
        {"what": "Data Analyst", "where": "Mars", "country": "zz", "page": 1}
    )
    assert res["postings"] == []
    assert "Unsupported Adzuna country code 'zz'" in res["error"]

    llm = _clear_llm(role="Data Analyst", location="Mars", country_code="zz")
    with (
        patch("scout.nodes.clarify.get_llm", return_value=llm),
        patch("scout.nodes.plan.get_llm", return_value=llm),
        patch("scout.nodes.fetch.get_llm", return_value=llm),
    ):
        graph = compile_graph()
        result = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Mars", country_code="zz")),
            {"configurable": {"thread_id": "cp12-unsupported-country"}},
        )

    brief: MarketBrief = result["brief"]
    assert any("Unsupported" in f or "zz" in f for f in brief.run_notes.failures)


def test_cp12_no_salary_data_sets_zero_disclosure_and_no_band():
    from scout.analytics.salary import compute_salary_stats

    postings = [
        {"id": str(i), "salary_min": None, "salary_max": None, "salary_is_predicted": "0"}
        for i in range(12)
    ]
    res = compute_salary_stats(postings, {}, country_code="in")
    assert res.salary_band.disclosure_rate == 0.0
    assert res.salary_band.n_with_salary == 0
    assert res.salary_band.median is None
