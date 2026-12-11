"""CP8: Unit tests for salary normalisation, predicted exclusion, outliers, and percentiles."""

from __future__ import annotations

from scout.analytics.salary import annualise_amount, compute_salary_stats
from scout.schemas import PostingExtraction


def test_annualise_constants():
    assert annualise_amount(50.0, "hour") == 50.0 * 2080.0
    assert annualise_amount(200.0, "day") == 200.0 * 260.0
    assert annualise_amount(1000.0, "week") == 1000.0 * 52.0
    assert annualise_amount(5000.0, "month") == 5000.0 * 12.0
    assert annualise_amount(100000.0, "year") == 100000.0


def test_salary_mixed_periods_predicted_exclusion_and_outliers():
    postings = [
        # Disclosed annual midpoints: 100k, 120k, 140k, 160k, 180k -> median = 140k, P25 = 120k, P75 = 160k
        {"id": "1", "salary_min": 90000, "salary_max": 110000, "salary_is_predicted": "0"},
        {"id": "2", "salary_min": 120000, "salary_max": 120000, "salary_is_predicted": "0"},
        {"id": "3", "salary_min": 140000, "salary_max": 140000, "salary_is_predicted": "0"},
        {"id": "4", "salary_min": 160000, "salary_max": 160000, "salary_is_predicted": "0"},
        # Extracted hourly ($86.53846/hr * 2080 ~= 180k)
        {"id": "5", "salary_min": None, "salary_max": None, "salary_is_predicted": "0"},
        # Predicted salary -> must be excluded
        {"id": "6", "salary_min": 999999, "salary_max": 999999, "salary_is_predicted": "1"},
        # Outlier (< 1% of median -> 500/yr) -> must be dropped and counted
        {"id": "7", "salary_min": 500, "salary_max": 500, "salary_is_predicted": "0"},
    ]
    extractions = {
        "5": PostingExtraction(
            posting_id="5",
            is_relevant=True,
            salary_min=180000 / 2080.0,
            salary_max=180000 / 2080.0,
            salary_period="hour",
            salary_currency="USD",
        )
    }

    res = compute_salary_stats(postings, extractions, country_code="us")
    assert res.predicted_excluded == 1
    assert res.outliers_dropped == 1
    assert res.salary_band.currency == "USD"
    assert res.salary_band.n_with_salary == 5
    # Hand-checked: sorted = [100000, 120000, 140000, 160000, 180000]
    assert res.salary_band.median == 140000.0
    assert res.salary_band.p25 == 120000.0
    assert res.salary_band.p75 == 160000.0
    assert res.salary_band.disclosure_rate == round(5 / 7, 4)


def test_salary_insufficient_when_fewer_than_5():
    postings = [
        {"id": str(i), "salary_min": 100000, "salary_max": 120000, "salary_is_predicted": "0"}
        for i in range(4)
    ]
    res = compute_salary_stats(postings, {}, country_code="in")
    assert res.salary_band.currency == "INR"
    assert res.salary_band.n_with_salary == 4
    assert res.salary_band.median is None
    assert res.salary_band.p25 is None
    assert res.salary_band.p75 is None
