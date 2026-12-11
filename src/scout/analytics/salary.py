"""Salary normalisation, outlier filtering, and percentile statistics."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from scout.schemas import PostingExtraction, SalaryBand

# Annualisation multipliers documented per spec §7.1
ANNUAL_MULTIPLIERS: dict[str, float] = {
    "hour": 2080.0,
    "day": 260.0,
    "week": 52.0,
    "month": 12.0,
    "year": 1.0,
}

# Native currency per Adzuna country code
COUNTRY_CURRENCY: dict[str, str] = {
    "at": "EUR",
    "au": "AUD",
    "be": "EUR",
    "br": "BRL",
    "ca": "CAD",
    "ch": "CHF",
    "de": "EUR",
    "es": "EUR",
    "fr": "EUR",
    "gb": "GBP",
    "in": "INR",
    "it": "EUR",
    "mx": "MXN",
    "nl": "EUR",
    "nz": "NZD",
    "pl": "PLN",
    "sg": "SGD",
    "us": "USD",
    "za": "ZAR",
}

# Fixed documented FX rates to USD (used only when user explicitly requests conversion)
FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "INR": 0.012,
    "GBP": 1.27,
    "EUR": 1.08,
    "CAD": 0.72,
    "AUD": 0.65,
    "SGD": 0.75,
    "CHF": 1.12,
    "NZD": 0.60,
    "BRL": 0.18,
    "MXN": 0.05,
    "PLN": 0.25,
    "ZAR": 0.055,
}

MIN_DISCLOSED_FOR_BAND = 5
OUTLIER_LOW_FACTOR = 0.01
OUTLIER_HIGH_FACTOR = 100.0


@dataclass
class SalaryStatsResult:
    """Computed salary band plus audit counts for run_notes."""

    salary_band: SalaryBand
    outliers_dropped: int
    predicted_excluded: int
    assumptions: list[str]


def annualise_amount(amount: float, period: str | None) -> float:
    """Convert a salary figure to an annual equivalent using documented constants."""
    multiplier = ANNUAL_MULTIPLIERS.get((period or "year").lower(), 1.0)
    return amount * multiplier


def _percentile(sorted_vals: list[float], p: float) -> float:
    """Linear-interpolation percentile (0 <= p <= 100) on a non-empty sorted list."""
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] + (k - f) * (sorted_vals[c] - sorted_vals[f])


def _convert_currency(amount: float, from_curr: str, to_curr: str) -> float | None:
    """Convert between supported currencies via fixed USD pivot rates."""
    src = from_curr.upper()
    dst = to_curr.upper()
    if src == dst:
        return amount
    if src not in FX_TO_USD or dst not in FX_TO_USD:
        return None
    usd = amount * FX_TO_USD[src]
    return usd / FX_TO_USD[dst]


def compute_salary_stats(
    postings: list[dict],
    extractions_by_id: dict[str, PostingExtraction],
    country_code: str,
    target_currency: str | None = None,
) -> SalaryStatsResult:
    """Compute annualised salary band from employer-disclosed salaries only.

    Predicted salaries (Adzuna salary_is_predicted == "1") are excluded.
    Outliers (< 1% or > 100x initial median) are dropped and counted.
    """
    native_currency = COUNTRY_CURRENCY.get(country_code.lower(), "USD")
    reporting_currency = target_currency.upper() if target_currency else native_currency
    assumptions: list[str] = []

    if target_currency and reporting_currency != native_currency:
        assumptions.append(
            f"Converted salaries from {native_currency} to {reporting_currency} using fixed documented FX rates."
        )

    annual_values: list[float] = []
    predicted_excluded = 0

    for posting in postings:
        pid = str(posting.get("id", ""))
        is_predicted = str(posting.get("salary_is_predicted", "0")) == "1"
        if is_predicted:
            predicted_excluded += 1
            continue

        ext = extractions_by_id.get(pid)
        s_min = posting.get("salary_min")
        s_max = posting.get("salary_max")
        period = "year"
        src_currency = native_currency

        # Prefer raw Adzuna salary fields when present; otherwise use LLM-extracted explicit salary
        if s_min is None and s_max is None and ext is not None:
            s_min = ext.salary_min
            s_max = ext.salary_max
            period = ext.salary_period or "year"
            src_currency = (ext.salary_currency or native_currency).upper()

        if s_min is None and s_max is None:
            continue

        if s_min is not None and s_max is not None:
            raw_val = (float(s_min) + float(s_max)) / 2.0
        elif s_min is not None:
            raw_val = float(s_min)
        else:
            raw_val = float(s_max)

        if raw_val <= 0:
            continue

        annual = annualise_amount(raw_val, period)
        converted = _convert_currency(annual, src_currency, reporting_currency)
        if converted is not None:
            annual_values.append(converted)

    outliers_dropped = 0
    if annual_values:
        initial_med = statistics.median(annual_values)
        if initial_med > 0:
            filtered = [
                v
                for v in annual_values
                if OUTLIER_LOW_FACTOR * initial_med <= v <= OUTLIER_HIGH_FACTOR * initial_med
            ]
            outliers_dropped = len(annual_values) - len(filtered)
            annual_values = filtered

    n_relevant = len(postings)
    n_with_salary = len(annual_values)
    disclosure_rate = round(n_with_salary / n_relevant, 4) if n_relevant > 0 else 0.0

    if n_with_salary < MIN_DISCLOSED_FOR_BAND:
        band = SalaryBand(
            currency=reporting_currency,
            period="year",
            median=None,
            p25=None,
            p75=None,
            disclosure_rate=disclosure_rate,
            n_with_salary=n_with_salary,
        )
    else:
        sorted_vals = sorted(annual_values)
        band = SalaryBand(
            currency=reporting_currency,
            period="year",
            median=round(statistics.median(sorted_vals), 2),
            p25=round(_percentile(sorted_vals, 25), 2),
            p75=round(_percentile(sorted_vals, 75), 2),
            disclosure_rate=disclosure_rate,
            n_with_salary=n_with_salary,
        )

    return SalaryStatsResult(
        salary_band=band,
        outliers_dropped=outliers_dropped,
        predicted_excluded=predicted_excluded,
        assumptions=assumptions,
    )
