"""CP8: Unit tests for canonical skill merging and per-posting counting."""

from __future__ import annotations

from scout.analytics.skills import aggregate_skills, canonicalise_skill
from scout.schemas import PostingExtraction


def test_canonicalise_skill_merges_aliases():
    assert canonicalise_skill("Postgres") == "PostgreSQL"
    assert canonicalise_skill("postgresql!") == "PostgreSQL"
    assert canonicalise_skill("JS") == "JavaScript"
    assert canonicalise_skill("powerbi") == "Power BI"
    assert canonicalise_skill("Power-BI") == "Power BI"


def test_aggregate_skills_counts_once_per_posting():
    extractions = [
        PostingExtraction(
            posting_id="p1",
            is_relevant=True,
            skills=["Postgres", "PostgreSQL", "psql", "Python"],
        ),
        PostingExtraction(
            posting_id="p2",
            is_relevant=True,
            skills=["postgresql", "SQL"],
        ),
    ]
    stats = aggregate_skills(extractions, top_n=10)
    by_name = {s.skill: s for s in stats}

    assert by_name["PostgreSQL"].count == 2
    assert by_name["PostgreSQL"].share == 1.0
    assert by_name["PostgreSQL"].posting_ids == ["p1", "p2"]
    assert by_name["Python"].count == 1
    assert by_name["SQL"].count == 1
