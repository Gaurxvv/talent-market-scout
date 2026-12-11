"""CP9: Test >200 posting Send batching and single-batch failure resilience."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from scout.cli import initial_state
from scout.config import BATCH_SIZE
from scout.graph import compile_graph, prepare_batches
from scout.schemas import BatchExtraction, ClarityCheck, PostingExtraction
from scout.state import HiringRequest, SearchPlan


def test_cp9_450_postings_batched_via_send_and_merged():
    postings = [
        {
            "id": str(i),
            "title": "Data Analyst",
            "company": f"Comp {i}",
            "location": "Bangalore",
            "description": "SQL, Python",
            "salary_min": 1000000,
            "salary_max": 1200000,
            "salary_is_predicted": "0",
            "created": "2026-12-01T00:00:00Z",
        }
        for i in range(450)
    ]

    state = initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"))
    state["relevant_postings"] = postings
    sends = prepare_batches(state)
    assert len(sends) == 450 // BATCH_SIZE  # 9 batches of 50

    class _FakeBatchStructured:
        def invoke(self, messages):
            import json

            data = json.loads(messages[1].content)
            return BatchExtraction(
                batch_id=0,
                extractions=[
                    PostingExtraction(
                        posting_id=p["posting_id"],
                        is_relevant=True,
                        skills=["SQL", "Python"],
                    )
                    for p in data["postings"]
                ],
            )

    class _FakeLLM:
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
            return _FakeBatchStructured()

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

    raw_results = [
        {
            "id": p["id"],
            "title": p["title"],
            "company": {"display_name": p["company"]},
            "location": {"display_name": p["location"]},
            "description": p["description"],
            "salary_min": p["salary_min"],
            "salary_max": p["salary_max"],
            "salary_is_predicted": "0",
            "created": p["created"],
        }
        for p in postings
    ]

    with (
        patch("scout.nodes.clarify.get_llm", return_value=_FakeLLM()),
        patch("scout.nodes.plan.get_llm", return_value=_FakeLLM()),
        patch("scout.nodes.fetch.get_llm", return_value=_FakeLLM()),
        patch("scout.nodes.analyse.get_llm", return_value=_FakeLLM()),
        patch("scout.tools.adzuna._fetch_adzuna_page", return_value={"count": 450, "results": raw_results}),
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        mock_settings.return_value.fallback_llm_model = None

        graph = compile_graph()
        result = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in")),
            {"configurable": {"thread_id": "cp9-450"}},
        )

    assert result["analysis"].relevant_count == 450
    assert len(result["batch_results"]) == 9
    assert result["analysis"].top_skills[0].count == 450


def test_cp9_single_batch_failure_does_not_kill_run():
    """If one Send batch fails extraction, other batches still merge cleanly."""
    from scout.nodes.analyse import analyse_batch

    call_counter = {"n": 0}

    class _FlakyStructured:
        def invoke(self, messages):
            import json

            call_counter["n"] += 1
            data = json.loads(messages[1].content)
            # Fail batch containing posting_id 'fail-1'
            if any(p["posting_id"] == "fail-1" for p in data["postings"]):
                raise ValueError("Malformed LLM JSON")
            return BatchExtraction(
                batch_id=0,
                extractions=[
                    PostingExtraction(posting_id=p["posting_id"], is_relevant=True, skills=["SQL"])
                    for p in data["postings"]
                ],
            )

    class _FlakyLLM:
        def with_structured_output(self, _schema):
            return _FlakyStructured()

    with (
        patch("scout.nodes.analyse.get_llm", return_value=_FlakyLLM()),
        patch("scout.nodes.analyse.load_settings") as mock_settings,
    ):
        mock_settings.return_value.fallback_llm_model = None
        bad = analyse_batch({"postings": [{"id": "fail-1", "title": "DA"}], "batch_id": 0, "role": "DA"})
        good = analyse_batch({"postings": [{"id": "ok-1", "title": "DA"}], "batch_id": 1, "role": "DA"})

    assert bad["batch_results"][0].extractions == []
    assert any("skipped" in n for n in bad["run_notes"])
    assert len(good["batch_results"][0].extractions) == 1
