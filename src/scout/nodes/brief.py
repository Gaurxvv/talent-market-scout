"""Brief generation node (Phase 1 stub; full structured brief & Markdown in Phase 4)."""

from __future__ import annotations

from scout.schemas import HiringOutlook, MarketBrief, Recommendations, RunNotes
from scout.state import ScoutState


def write_brief(state: ScoutState) -> dict:
    """Produce a MarketBrief from MarketAnalysis and run_notes (Phase 1 stub)."""
    analysis = state.get("analysis")
    req = state["request"]
    count = analysis.relevant_count if analysis else 0
    brief = MarketBrief(
        summary=f"Phase 1 skeleton brief for {req.role} in {req.location}: {count} postings fetched.",
        insights=[],
        recommendations=Recommendations(suggested_title=req.role, salary_band=None, top_skills=[]),
        hiring_outlook=HiringOutlook(rating="Competitive", reason="Phase 1 stub evaluation."),
        run_notes=RunNotes(
            questions_asked=state.get("clarifying_questions") or [],
            answers_given=state.get("answers") or {},
            postings_fetched=analysis.total_fetched if analysis else 0,
            postings_after_dedupe=analysis.total_after_dedupe if analysis else 0,
            postings_analysed=count,
            broadening_steps=[],
            assumptions=[],
            failures=[],
        ),
    )
    return {"brief": brief}
