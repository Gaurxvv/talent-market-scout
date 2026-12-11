"""Phase 4 tests verifying CP10 (structured output retry/fallback) and CP11 (number traceability)."""

from __future__ import annotations

import json
from unittest.mock import patch

from scout.cli import initial_state
from scout.nodes.brief import (
    BriefNarrative,
    allowed_numbers_from_analysis,
    extract_numbers,
    render_markdown,
    write_brief,
)
from scout.schemas import EmployerStat, MarketAnalysis, MarketBrief, SalaryBand, SkillStat
from scout.state import HiringRequest


def _sample_analysis() -> MarketAnalysis:
    return MarketAnalysis(
        total_fetched=40,
        total_after_dedupe=35,
        relevant_count=32,
        relevant_posting_ids=[str(i) for i in range(32)],
        posted_last_7d_pct=25.0,
        posted_last_14d_pct=50.0,
        posted_last_30d_pct=100.0,
        top_employers=[EmployerStat(company="Acme", count=6)],
        distinct_employers=12,
        salary_band=SalaryBand(
            currency="INR",
            period="year",
            median=1200000.0,
            p25=900000.0,
            p75=1500000.0,
            disclosure_rate=0.5,
            n_with_salary=16,
        ),
        top_skills=[
            SkillStat(skill="SQL", count=24, share=0.75, posting_ids=[str(i) for i in range(24)]),
            SkillStat(skill="Python", count=18, share=0.5625, posting_ids=[str(i) for i in range(18)]),
        ],
    )


def test_cp10_malformed_llm_retries_then_uses_fallback_model():
    calls: list[str | None] = []

    class _FakeStructured:
        def __init__(self, model_override):
            self._model = model_override

        def invoke(self, _msgs):
            calls.append(self._model)
            if self._model is None:
                raise ValueError("Malformed structured output")
            return BriefNarrative(
                summary="Analysed 32 Data Analyst postings in Bangalore.",
                demand_finding="32 relevant postings found across 12 employers.",
                compensation_finding="Median annual pay is INR 1,200,000 across 16 postings.",
                skills_finding="SQL appears in 24 postings and Python in 18.",
                suggested_title="Data Analyst",
                outlook_reason="Competitive market with 32 postings across 12 employers.",
            )

    class _FakeLLM:
        def __init__(self, model_override=None):
            self._model = model_override

        def with_structured_output(self, _schema):
            return _FakeStructured(self._model)

    state = initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"))
    state["analysis"] = _sample_analysis()

    with (
        patch("scout.nodes.brief.get_llm", side_effect=lambda model_override=None: _FakeLLM(model_override)),
        patch("scout.nodes.brief.load_settings") as mock_settings,
    ):
        mock_settings.return_value.fallback_llm_model = "claude-haiku"
        out = write_brief(state)

    # 2 retries on primary (None) + 1 success on fallback ("claude-haiku")
    assert calls == [None, None, "claude-haiku"]
    assert out["brief"].summary.startswith("Analysed 32")


def test_cp10_all_llm_failures_degrade_to_deterministic_brief():
    class _AlwaysFail:
        def with_structured_output(self, _schema):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("Total LLM outage")

    state = initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"))
    state["analysis"] = _sample_analysis()

    with (
        patch("scout.nodes.brief.get_llm", return_value=_AlwaysFail()),
        patch("scout.nodes.brief.load_settings") as mock_settings,
    ):
        mock_settings.return_value.fallback_llm_model = None
        out = write_brief(state)

    brief = out["brief"]
    assert isinstance(brief, MarketBrief)
    assert any("deterministic narrative" in f for f in brief.run_notes.failures)


def test_cp11_every_number_in_markdown_traces_back_to_analysis():
    """Even if LLM injects an invented number (999999), sanitiser strips it so 0 untraceable numbers remain."""
    analysis = _sample_analysis()
    rogue_narrative = BriefNarrative(
        summary="Analysed 32 Data Analyst postings in Bangalore with 999999 fake jobs.",
        demand_finding="32 postings found.",
        compensation_finding="Median INR 1,200,000.",
        skills_finding="SQL (24) and Python (18) lead.",
        suggested_title="Data Analyst",
        outlook_reason="Competitive hiring market across 12 employers.",
    )

    class _FakeLLM:
        def with_structured_output(self, _schema):
            return self

        def invoke(self, _msgs):
            return rogue_narrative

    state = initial_state(HiringRequest(role="Data Analyst", location="Bangalore", country_code="in"))
    state["analysis"] = analysis

    with patch("scout.nodes.brief.get_llm", return_value=_FakeLLM()):
        out = write_brief(state)

    brief: MarketBrief = out["brief"]
    # Validate JSON roundtrip against MarketBrief
    validated = MarketBrief.model_validate_json(json.dumps(brief.model_dump()))
    assert len(validated.insights) == 3
    for ins in validated.insights:
        assert ins.confidence in ("High", "Medium", "Low")
        assert ins.supporting_postings >= 0
    assert validated.hiring_outlook.rating in ("Favourable", "Competitive", "Hard to fill")

    md = render_markdown(validated, role="Data Analyst", location="Bangalore")
    assert "999999" not in md

    md_numbers = extract_numbers(md)
    allowed = allowed_numbers_from_analysis(analysis, validated.run_notes)
    untraceable = md_numbers - allowed
    assert untraceable == set(), f"Untraceable numbers found in brief.md: {untraceable}"
