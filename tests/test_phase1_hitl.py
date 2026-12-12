"""Phase 1 tests verifying CP1 (graph compile), CP2 (HITL pause/resume), and CP3 (clear skip)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from langgraph.types import Command

from scout.cli import initial_state
from scout.graph import compile_graph
from scout.schemas import ClarifiedRequest, ClarityCheck
from scout.state import HiringRequest, SearchPlan


class _FakeStructuredLLM:
    """Minimal fake structured-output LLM returning preconfigured Pydantic objects."""

    def __init__(self, responses):
        self._responses = list(responses)

    def invoke(self, _messages):
        if len(self._responses) > 1:
            return self._responses.pop(0)
        return self._responses[0]


class _FakeLLM:
    """Fake chat model supporting with_structured_output(schema) and bind_tools()."""

    def __init__(self, mapping):
        self._structured = {schema: _FakeStructuredLLM(resps) for schema, resps in mapping.items()}
        self._tool_call_done = False

    def with_structured_output(self, schema):
        if schema in self._structured:
            return self._structured[schema]
        if schema is SearchPlan:
            return _FakeStructuredLLM(
                [SearchPlan(title_variants=["Software Engineer", "Data Analyst"], location="Austin, TX", country_code="us")]
            )
        raise KeyError(schema)

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages):
        return SimpleNamespace(
            tool_calls=[
                {
                    "id": "call-1",
                    "name": "search_jobs",
                    "args": {"what": "Engineer", "where": "Austin, TX", "country": "us", "page": 1},
                }
            ]
        )


def test_cp1_graph_compiles_with_mermaid():
    graph = compile_graph()
    mermaid = graph.get_graph().draw_mermaid()
    for node in [
        "intake",
        "check_clarity",
        "ask_user",
        "apply_answers",
        "plan_search",
        "fetch_postings",
        "broaden_search",
        "analyse_batch",
        "merge_analysis",
        "write_brief",
    ]:
        assert node in mermaid


def test_cp2_ambiguous_request_pauses_and_resumes_on_same_thread():
    questions = [
        "Which engineering discipline? (e.g., Software Engineer, Mechanical Engineer)",
        "Which city or metro in Texas, or statewide?",
    ]
    fake_llm = _FakeLLM(
        {
            ClarityCheck: [
                ClarityCheck(
                    is_clear=False,
                    questions=questions,
                    reasons=["'Engineer' is too broad", "'Texas' is statewide"],
                ),
                ClarityCheck(is_clear=True, questions=[], reasons=["Clarified"]),
            ],
            ClarifiedRequest: [
                ClarifiedRequest(
                    role="Software Engineer",
                    location="Austin, TX",
                    country_code="us",
                )
            ],
        }
    )

    sample_postings = [
        {"id": str(i), "title": "Software Engineer", "company": "Acme", "location": "Austin, TX"}
        for i in range(20)
    ]

    with (
        patch("scout.nodes.clarify.get_llm", return_value=fake_llm),
        patch(
            "scout.nodes.fetch.search_jobs",
            return_value=None,
        ) as _,
    ):
        pass

    with (
        patch("scout.nodes.clarify.get_llm", return_value=fake_llm),
        patch("scout.nodes.plan.get_llm", return_value=fake_llm),
        patch("scout.nodes.fetch.get_llm", return_value=fake_llm),
        patch("scout.tools.adzuna._fetch_adzuna_page") as mock_http,
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        mock_http.return_value = {
            "count": 20,
            "results": [
                {
                    "id": str(i),
                    "title": "Software Engineer",
                    "company": {"display_name": f"Acme {i}"},
                    "location": {"display_name": "Austin, TX"},
                    "description": "Python and SQL",
                    "created": "2026-12-01T00:00:00Z",
                }
                for i in range(20)
            ],
        }

        graph = compile_graph()
        config = {"configurable": {"thread_id": "cp2-thread-1"}}
        first = graph.invoke(
            initial_state(HiringRequest(role="Engineer", location="Texas")),
            config,
        )

        assert "__interrupt__" in first
        payload = first["__interrupt__"][0].value
        assert payload["type"] == "clarification"
        assert 1 <= len(payload["questions"]) <= 3

        user_answers = {
            questions[0]: "Software Engineer",
            questions[1]: "Austin, TX",
        }

        # Resuming on a DIFFERENT thread_id must not resume the paused run
        wrong_thread_state = graph.get_state({"configurable": {"thread_id": "different-thread"}})
        assert wrong_thread_state.values == {}

        resumed = graph.invoke(Command(resume=user_answers), config)
        assert "__interrupt__" not in resumed
        assert resumed["answers"] == user_answers
        assert any("Asked:" in note and "Answered:" in note for note in resumed["run_notes"])
        assert resumed["request"].role == "Software Engineer"
        assert resumed["request"].location == "Austin, TX"
        assert resumed["brief"] is not None


def test_cp2_clarification_cap_prevents_infinite_loop():
    """Even if the LLM keeps saying unclear, clarify_rounds >= 2 forces is_clear=True."""
    questions = ["Please clarify role?"]
    fake_llm = _FakeLLM(
        {
            ClarityCheck: [
                ClarityCheck(is_clear=False, questions=questions, reasons=["vague"]),
                ClarityCheck(is_clear=False, questions=questions, reasons=["still vague"]),
                ClarityCheck(is_clear=False, questions=questions, reasons=["ignored by cap"]),
            ],
            ClarifiedRequest: [
                ClarifiedRequest(
                    role="Engineer",
                    location="Texas",
                    country_code="us",
                    assumptions=["User gave vague answer 'anything'"],
                ),
                ClarifiedRequest(
                    role="Software Engineer",
                    location="Texas",
                    country_code="us",
                    assumptions=["Defaulted to Software Engineer"],
                ),
            ],
        }
    )

    with (
        patch("scout.nodes.clarify.get_llm", return_value=fake_llm),
        patch("scout.nodes.plan.get_llm", return_value=fake_llm),
        patch("scout.nodes.fetch.get_llm", return_value=fake_llm),
        patch("scout.tools.adzuna._fetch_adzuna_page") as mock_http,
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        mock_http.return_value = {"count": 20, "results": [{"id": str(i)} for i in range(20)]}

        graph = compile_graph()
        config = {"configurable": {"thread_id": "cp2-cap-thread"}}
        r1 = graph.invoke(initial_state(HiringRequest(role="Engineer", location="Texas")), config)
        assert "__interrupt__" in r1

        r2 = graph.invoke(Command(resume={"Please clarify role?": "anything"}), config)
        assert "__interrupt__" in r2

        r3 = graph.invoke(Command(resume={"Please clarify role?": "don't know"}), config)
        assert "__interrupt__" not in r3
        assert r3["clarify_rounds"] == 2
        assert any("Included all experience levels" in n for n in r3["run_notes"])


def test_cp3_clear_request_skips_pause():
    fake_llm = _FakeLLM(
        {
            ClarityCheck: [
                ClarityCheck(
                    is_clear=True,
                    questions=[],
                    reasons=["Specific role and city"],
                )
            ]
        }
    )

    with (
        patch("scout.nodes.clarify.get_llm", return_value=fake_llm),
        patch("scout.nodes.plan.get_llm", return_value=fake_llm),
        patch("scout.nodes.fetch.get_llm", return_value=fake_llm),
        patch("scout.tools.adzuna._fetch_adzuna_page") as mock_http,
        patch("scout.tools.adzuna.load_settings") as mock_settings,
    ):
        mock_settings.return_value.adzuna_app_id = "id"
        mock_settings.return_value.adzuna_app_key = "key"
        mock_http.return_value = {
            "count": 18,
            "results": [
                {
                    "id": str(i),
                    "title": "Data Analyst",
                    "company": {"display_name": f"DataCorp {i}"},
                    "location": {"display_name": "Bangalore"},
                    "description": "SQL, Python, Tableau",
                    "created": "2026-12-01T00:00:00Z",
                }
                for i in range(18)
            ],
        }

        graph = compile_graph()
        config = {"configurable": {"thread_id": "cp3-thread-1"}}
        result = graph.invoke(
            initial_state(HiringRequest(role="Data Analyst", location="Bangalore")),
            config,
        )

        assert "__interrupt__" not in result
        assert result["request"].country_code == "in"
        assert len(result["raw_postings"]) == 18
        assert result["brief"] is not None
