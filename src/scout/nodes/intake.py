"""Intake node: validates and normalises the incoming HiringRequest."""

from __future__ import annotations

from scout.state import HiringRequest, ScoutState

# Obvious location -> Adzuna 2-letter country code mappings for zero-LLM normalisation
_LOCATION_COUNTRY_HINTS: dict[str, str] = {
    "bangalore": "in",
    "bengaluru": "in",
    "mumbai": "in",
    "delhi": "in",
    "hyderabad": "in",
    "pune": "in",
    "chennai": "in",
    "india": "in",
    "texas": "us",
    "austin": "us",
    "new york": "us",
    "san francisco": "us",
    "california": "us",
    "seattle": "us",
    "usa": "us",
    "united states": "us",
    "london": "gb",
    "manchester": "gb",
    "uk": "gb",
    "united kingdom": "gb",
    "toronto": "ca",
    "vancouver": "ca",
    "canada": "ca",
    "sydney": "au",
    "melbourne": "au",
    "australia": "au",
    "berlin": "de",
    "munich": "de",
    "germany": "de",
    "singapore": "sg",
}


def infer_country_code(location: str) -> str | None:
    """Infer Adzuna country code from an obvious city/state/country name."""
    lowered = location.lower()
    for token, code in _LOCATION_COUNTRY_HINTS.items():
        if token in lowered:
            return code
    return None


def intake(state: ScoutState) -> dict:
    """Normalise whitespace on HiringRequest and infer obvious country codes."""
    req = state["request"]
    role = " ".join(req.role.split())
    location = " ".join(req.location.split())
    seniority = req.seniority.strip() if req.seniority else None
    country_code = req.country_code.lower().strip() if req.country_code else infer_country_code(location)

    normalised = HiringRequest(
        role=role,
        location=location,
        seniority=seniority,
        work_mode=req.work_mode,
        currency=req.currency.upper().strip() if req.currency else None,
        country_code=country_code,
    )

    return {
        "request": normalised,
        "run_notes": [
            f"Intake received: role='{normalised.role}', location='{normalised.location}', "
            f"country_code={normalised.country_code or 'unset'}"
        ],
    }
