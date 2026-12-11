"""Adzuna job search tool with retries, country validation, and trimmed output."""

from __future__ import annotations

import httpx
from langchain_core.tools import tool
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from scout.config import SUPPORTED_ADZUNA_COUNTRIES, load_settings

ADZUNA_BASE_URL = "https://api.adzuna.com/v1/api/jobs"
REQUEST_TIMEOUT_SECONDS = 15.0


class _RetryableHttpError(Exception):
    """Internal exception for transient Adzuna HTTP errors (429, 5xx, timeouts)."""


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, (_RetryableHttpError, httpx.TimeoutException, httpx.TransportError))


@retry(
    retry=retry_if_exception(_is_retryable),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def _fetch_adzuna_page(url: str, params: dict) -> dict:
    """Execute a single Adzuna GET request with retry on timeouts, 429, and 5xx."""
    with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        response = client.get(url, params=params)
        if response.status_code == 429 or response.status_code >= 500:
            raise _RetryableHttpError(f"Adzuna HTTP {response.status_code}")
        response.raise_for_status()
        return response.json()


def _trim_posting(raw: dict) -> dict:
    """Keep only fields needed for analysis and brief traceability."""
    company = raw.get("company") or {}
    location = raw.get("location") or {}
    return {
        "id": str(raw.get("id", "")),
        "title": raw.get("title") or "",
        "company": company.get("display_name") if isinstance(company, dict) else str(company),
        "location": location.get("display_name") if isinstance(location, dict) else str(location),
        "description": raw.get("description") or "",
        "salary_min": raw.get("salary_min"),
        "salary_max": raw.get("salary_max"),
        "salary_is_predicted": str(raw.get("salary_is_predicted", "0")),
        "created": raw.get("created") or "",
        "contract_type": raw.get("contract_type"),
        "redirect_url": raw.get("redirect_url") or "",
    }


@tool
def search_jobs(
    what: str,
    where: str,
    country: str = "in",
    page: int = 1,
    max_days_old: int = 30,
    results_per_page: int = 50,
) -> dict:
    """Search job postings via Adzuna. Returns a list of trimmed postings and the total count."""
    country_code = country.strip().lower()
    if country_code not in SUPPORTED_ADZUNA_COUNTRIES:
        return {
            "error": f"Unsupported Adzuna country code '{country_code}'.",
            "postings": [],
            "count": 0,
        }

    settings = load_settings()
    clamped_results = max(1, min(int(results_per_page), 50))
    url = f"{ADZUNA_BASE_URL}/{country_code}/search/{max(1, int(page))}"
    params = {
        "app_id": settings.adzuna_app_id,
        "app_key": settings.adzuna_app_key,
        "what": what,
        "where": where,
        "results_per_page": clamped_results,
        "max_days_old": max(1, int(max_days_old)),
        "sort_by": "date",
        "content-type": "application/json",
    }

    try:
        payload = _fetch_adzuna_page(url, params)
    except Exception as exc:
        # Return structured error so the graph degrades gracefully instead of crashing
        return {
            "error": f"Adzuna request failed: {exc}",
            "postings": [],
            "count": 0,
        }

    raw_results = payload.get("results") or []
    postings = [_trim_posting(item) for item in raw_results]
    return {
        "postings": postings,
        "count": int(payload.get("count", len(postings))),
        "error": None,
    }
