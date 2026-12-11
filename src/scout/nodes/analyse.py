"""Analysis nodes (Phase 1 stub; full batch extraction & Python aggregation in Phase 3)."""

from __future__ import annotations

from scout.schemas import BatchExtraction, MarketAnalysis
from scout.state import ScoutState


def analyse_batch(state: dict) -> dict:
    """Analyse a single batch of postings (Phase 1 stub)."""
    batch_id = state.get("batch_id", 0)
    return {"batch_results": [BatchExtraction(batch_id=batch_id, extractions=[])]}


def merge_analysis(state: ScoutState) -> dict:
    """Aggregate batch results into MarketAnalysis in Python (Phase 1 stub)."""
    postings = state.get("relevant_postings") or []
    analysis = MarketAnalysis(
        total_fetched=len(state.get("raw_postings") or []),
        total_after_dedupe=len(state.get("raw_postings") or []),
        relevant_count=len(postings),
        relevant_posting_ids=[str(p.get("id", "")) for p in postings],
    )
    return {
        "analysis": analysis,
        "run_notes": [f"Merged analysis for {analysis.relevant_count} relevant postings."],
    }
