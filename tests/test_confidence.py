"""CP8: Unit tests for confidence boundaries (9/10, 29/30) and outlook rules."""

from __future__ import annotations

from scout.analytics.confidence import assign_confidence, compute_hiring_outlook_rating


def test_confidence_boundaries():
    assert assign_confidence(9) == "Low"
    assert assign_confidence(10) == "Medium"
    assert assign_confidence(29) == "Medium"
    assert assign_confidence(30) == "High"


def test_confidence_consistency_and_salary_rules():
    # >= 30 postings but very weak consistency (< 15% share) -> Low
    assert assign_confidence(35, consistency_share=0.10) == "Low"
    # >= 30 postings with mixed consistency (15%-29%) -> Medium
    assert assign_confidence(35, consistency_share=0.20) == "Medium"
    assert assign_confidence(35, consistency_share=0.30) == "High"

    # Salary requires >= 15 disclosed postings and >= 30% disclosure for High
    assert assign_confidence(30, consistency_share=0.35, is_salary=True) == "High"
    assert assign_confidence(14, consistency_share=0.50, is_salary=True) == "Medium"


def test_hiring_outlook_heuristic():
    assert compute_hiring_outlook_rating(0, 0, 0.0, 0.0) == "Inconclusive"
    assert compute_hiring_outlook_rating(23, 15, 50.0, 0.4) == "Inconclusive"
    assert compute_hiring_outlook_rating(35, 5, 20.0, 0.75) == "Hard to fill"
    assert compute_hiring_outlook_rating(40, 15, 50.0, 0.4) == "Competitive"
    assert compute_hiring_outlook_rating(35, 8, 30.0, 0.4) == "Favourable"
