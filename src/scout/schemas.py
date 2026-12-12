"""Pydantic schemas for structured LLM outputs, analysis, and the final brief."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class ClarityCheck(BaseModel):
    """Structured output from check_clarity deciding whether to pause for user input."""

    is_clear: bool = Field(description="True if role and location are specific enough to search.")
    questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="1-3 targeted clarifying questions with options where possible.",
    )
    reasons: list[str] = Field(
        default_factory=list,
        description="Short reasons explaining why clarification is or is not needed.",
    )


class ClarifiedRequest(BaseModel):
    """Structured output from apply_answers merging user answers into the hiring request."""

    role: str = Field(description="Normalised, specific job title.")
    location: str = Field(description="Normalised city, region, or country.")
    seniority: str | None = Field(default=None, description="Seniority level if specified.")
    work_mode: Literal["remote", "onsite", "hybrid", "any"] = Field(
        default="any", description="Work mode preference."
    )
    currency: str | None = Field(default=None, description="Target reporting currency if requested.")
    country_code: str | None = Field(
        default=None, description="2-letter Adzuna country code (e.g. 'in', 'us', 'gb')."
    )
    assumptions: list[str] = Field(
        default_factory=list,
        description="Any default assumptions made when user answers were vague.",
    )


class PostingExtraction(BaseModel):
    """Per-posting structured extraction from analyse_batch."""

    posting_id: str
    is_relevant: bool
    skills: list[str] = Field(default_factory=list, max_length=15)
    seniority: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: Literal["hour", "day", "week", "month", "year"] | None = None
    salary_currency: str | None = None


class BatchExtraction(BaseModel):
    """Wrapper for a batch of PostingExtraction results from one Send worker."""

    batch_id: int
    extractions: list[PostingExtraction] = Field(default_factory=list)


class SkillStat(BaseModel):
    """Aggregated skill frequency with traceable posting IDs."""

    skill: str
    count: int
    share: float
    posting_ids: list[str] = Field(default_factory=list)


class EmployerStat(BaseModel):
    """Top employer posting count."""

    company: str
    count: int


class SalaryBand(BaseModel):
    """Annualised compensation statistics from employer-disclosed salaries."""

    currency: str
    period: Literal["year"] = "year"
    median: float | None = None
    p25: float | None = None
    p75: float | None = None
    disclosure_rate: float = 0.0
    n_with_salary: int = 0


class MarketAnalysis(BaseModel):
    """Pure-Python aggregated market statistics traceable to posting IDs."""

    total_fetched: int = 0
    total_after_dedupe: int = 0
    prefilter_excluded: int = 0
    llm_irrelevant_excluded: int = 0
    location_excluded: int = 0
    relevant_count: int = 0
    relevant_posting_ids: list[str] = Field(default_factory=list)
    posted_last_7d_pct: float = 0.0
    posted_last_14d_pct: float = 0.0
    posted_last_30d_pct: float = 0.0
    query_max_days_old: int = 30
    top_employers: list[EmployerStat] = Field(default_factory=list)
    distinct_employers: int = 0
    salary_band: SalaryBand | None = None
    outliers_dropped: int = 0
    predicted_salaries_excluded: int = 0
    top_skills: list[SkillStat] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)


class Insight(BaseModel):
    """Single evidence-backed finding in the market brief."""

    finding: str
    confidence: Literal["High", "Medium", "Low"]
    supporting_postings: int
    evidence: str


class Recommendations(BaseModel):
    """Actionable hiring recommendations derived from the market analysis."""

    suggested_title: str
    salary_band: SalaryBand | None = None
    top_skills: list[str] = Field(default_factory=list)


class HiringOutlook(BaseModel):
    """Rule-derived hiring difficulty rating with an LLM-written one-line reason."""

    rating: Literal["Favourable", "Competitive", "Hard to fill", "Inconclusive"]
    reason: str


class RunNotes(BaseModel):
    """Audit trail of questions, counts, broadenings, assumptions, and failures."""

    questions_asked: list[str] = Field(default_factory=list)
    answers_given: dict[str, str] = Field(default_factory=dict)
    postings_fetched: int = 0
    postings_after_dedupe: int = 0
    postings_analysed: int = 0
    broadening_steps: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)


class MarketBrief(BaseModel):
    """Final structured market brief rendered to JSON and Markdown."""

    summary: str
    insights: list[Insight] = Field(default_factory=list)
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
