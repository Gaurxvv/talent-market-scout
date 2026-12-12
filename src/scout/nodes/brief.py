"""Brief generation, number-traceability validation, and Markdown rendering."""

from __future__ import annotations

import re
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, SystemMessage
from tenacity import retry, stop_after_attempt, wait_fixed

from scout.analytics.confidence import assign_confidence, compute_hiring_outlook_rating
from scout.analytics.skills import recommend_skills
from scout.config import get_llm, load_settings
from scout.prompts import WRITE_BRIEF_PROMPT
from scout.schemas import (
    HiringOutlook,
    Insight,
    MarketAnalysis,
    MarketBrief,
    Recommendations,
    RunNotes,
)
from scout.state import ScoutState


class BriefNarrative(BaseModel):
    """Prose-only LLM output; all numbers and tags are injected in Python."""

    summary: str
    demand_finding: str
    compensation_finding: str
    skills_finding: str
    suggested_title: str
    outlook_reason: str


@retry(stop=stop_after_attempt(2), wait=wait_fixed(0.2), reraise=True)
def _invoke_brief_narrative(model_override: str | None, payload: str) -> BriefNarrative:
    llm = get_llm(model_override=model_override).with_structured_output(BriefNarrative)
    return llm.invoke(
        [SystemMessage(content=WRITE_BRIEF_PROMPT), HumanMessage(content=payload)]
    )


def extract_numbers(text: str) -> set[str]:
    """Extract numeric tokens (normalised without commas) from text for traceability checks."""
    raw = re.findall(r"\b\d[\d,]*(?:\.\d+)?\b", text)
    out: set[str] = set()
    for token in raw:
        cleaned = token.replace(",", "")
        out.add(cleaned)
        try:
            num = float(cleaned)
            if num.is_integer():
                out.add(str(int(num)))
        except ValueError:
            pass
    return out


def allowed_numbers_from_analysis(analysis: MarketAnalysis, run_notes: RunNotes) -> set[str]:
    """Collect every number present in MarketAnalysis and RunNotes."""
    nums: set[str] = {"0", "1", "5", "7", "14", "30"}
    candidates: list[float | int | None] = [
        analysis.total_fetched,
        analysis.total_after_dedupe,
        analysis.prefilter_excluded,
        analysis.llm_irrelevant_excluded,
        analysis.location_excluded,
        analysis.relevant_count,
        analysis.posted_last_7d_pct,
        analysis.posted_last_14d_pct,
        analysis.posted_last_30d_pct,
        analysis.query_max_days_old,
        analysis.distinct_employers,
        analysis.outliers_dropped,
        analysis.predicted_salaries_excluded,
        run_notes.postings_fetched,
        run_notes.postings_after_dedupe,
        run_notes.postings_analysed,
    ]
    if analysis.salary_band is not None:
        sb = analysis.salary_band
        candidates.extend(
            [
                sb.median,
                sb.p25,
                sb.p75,
                sb.disclosure_rate,
                round(sb.disclosure_rate * 100, 1),
                round(sb.disclosure_rate * 100),
                sb.n_with_salary,
            ]
        )
    for emp in analysis.top_employers:
        candidates.append(emp.count)
    for sk in analysis.top_skills:
        candidates.extend([sk.count, sk.share, round(sk.share * 100, 1), round(sk.share * 100)])

    for step in run_notes.broadening_steps:
        nums.update(extract_numbers(step))
    for assumption in run_notes.assumptions:
        nums.update(extract_numbers(assumption))
    for warning in analysis.validation_warnings:
        nums.update(extract_numbers(warning))

    for val in candidates:
        if val is None:
            continue
        nums.add(str(val))
        if isinstance(val, float) and val.is_integer():
            nums.add(str(int(val)))
        elif isinstance(val, float):
            nums.add(f"{val:.1f}")
            nums.add(f"{val:.2f}")
    return nums


def _build_deterministic_narrative(
    role: str, location: str, analysis: MarketAnalysis, rating: str
) -> BriefNarrative:
    """Fallback prose built strictly from MarketAnalysis when LLM fails or data is empty."""
    if analysis.relevant_count == 0:
        return BriefNarrative(
            summary=(
                f"Insufficient data to assess the {role} market in {location}: "
                f"0 relevant postings were found after search and broadening."
            ),
            demand_finding="No relevant active postings were found for this query.",
            compensation_finding="Pay data not available due to zero relevant postings.",
            skills_finding="Skill requirements could not be extracted from zero postings.",
            suggested_title=role,
            outlook_reason="Insufficient evidence from job-ad data to assess hiring difficulty.",
        )

    sb = analysis.salary_band
    if sb and sb.median is not None:
        comp_text = (
            f"Disclosed annual pay across {sb.n_with_salary} postings has a median of "
            f"{sb.currency} {sb.median:,.0f} (P25 {sb.p25:,.0f} to P75 {sb.p75:,.0f})."
        )
    else:
        comp_text = (
            f"Only {sb.n_with_salary if sb else 0} of {analysis.relevant_count} postings "
            "disclose pay; at least 5 are needed for a range."
        )

    rec_skills = recommend_skills(analysis.top_skills)
    top_skill_names = ", ".join(rec_skills[:5]) if rec_skills else "no skill met the minimum 2-posting threshold"
    if rating == "Inconclusive":
        outlook_reason = (
            f"Inconclusive from a single snapshot of {analysis.relevant_count} postings "
            "without a historical baseline."
        )
    else:
        outlook_reason = (
            f"Rated {rating} based on {analysis.relevant_count} postings across "
            f"{analysis.distinct_employers} employers (demand-side proxy only)."
        )

    return BriefNarrative(
        summary=(
            f"Analysed {analysis.relevant_count} relevant {role} postings in {location} "
            f"across {analysis.distinct_employers} employers."
        ),
        demand_finding=(
            f"{analysis.relevant_count} relevant postings found; "
            f"{analysis.posted_last_14d_pct}% were posted in the last 14 days."
        ),
        compensation_finding=comp_text,
        skills_finding=f"Most frequently requested skills (from description snippets): {top_skill_names}.",
        suggested_title=role,
        outlook_reason=outlook_reason,
    )


def _sanitise_prose(text: str, fallback: str, allowed: set[str]) -> str:
    """Ensure no untraceable number appears in LLM-generated prose."""
    found = extract_numbers(text)
    if found - allowed:
        return fallback
    return text


def _build_run_notes(state: ScoutState, analysis: MarketAnalysis, extra_failures: list[str]) -> RunNotes:
    raw_notes = state.get("run_notes") or []
    broadening_steps = [n for n in raw_notes if "Broaden attempt" in n]
    assumptions = [
        n.replace("Assumption: ", "", 1)
        for n in raw_notes
        if n.startswith("Assumption:") or "FX rates" in n
    ]
    if analysis.prefilter_excluded or analysis.llm_irrelevant_excluded or analysis.location_excluded:
        assumptions.append(
            f"Excluded {analysis.prefilter_excluded + analysis.llm_irrelevant_excluded + analysis.location_excluded} "
            f"of {analysis.total_after_dedupe} deduplicated postings "
            f"({analysis.prefilter_excluded} title pre-filter, "
            f"{analysis.llm_irrelevant_excluded} LLM irrelevant, "
            f"{analysis.location_excluded} location mismatch)."
        )
    failures = [
        n
        for n in raw_notes
        if any(tok in n.lower() for tok in ("error", "failed", "skipped", "unsupported"))
    ] + extra_failures

    return RunNotes(
        questions_asked=state.get("clarifying_questions") or [],
        answers_given=state.get("answers") or {},
        postings_fetched=analysis.total_fetched,
        postings_after_dedupe=analysis.total_after_dedupe,
        postings_analysed=analysis.relevant_count,
        broadening_steps=broadening_steps,
        assumptions=assumptions,
        failures=failures,
    )


def write_brief(state: ScoutState) -> dict:
    """Generate MarketBrief by combining LLM prose with Python-computed numbers & confidence."""
    req = state["request"]
    analysis = state.get("analysis") or MarketAnalysis()
    extra_failures: list[str] = []

    top_skill_share = analysis.top_skills[0].share if analysis.top_skills else 0.0
    rating = compute_hiring_outlook_rating(
        relevant_count=analysis.relevant_count,
        distinct_employers=analysis.distinct_employers,
        posted_last_14d_pct=analysis.posted_last_14d_pct,
        top_skill_share=top_skill_share,
    )

    fallback_narrative = _build_deterministic_narrative(req.role, req.location, analysis, rating)

    if analysis.relevant_count == 0:
        narrative = fallback_narrative
    else:
        payload = (
            f"Role: {req.role}\nLocation: {req.location}\n"
            f"Computed outlook rating: {rating}\n"
            f"MarketAnalysis JSON:\n{analysis.model_dump_json(indent=2)}"
        )
        try:
            narrative = _invoke_brief_narrative(None, payload)
        except Exception as primary_exc:
            fallback_model = None
            try:
                fallback_model = load_settings().fallback_llm_model
            except Exception:
                fallback_model = None

            if fallback_model:
                try:
                    narrative = _invoke_brief_narrative(fallback_model, payload)
                except Exception as fb_exc:
                    extra_failures.append(
                        f"write_brief failed on primary ({primary_exc}) and fallback ({fb_exc}); "
                        "used deterministic narrative."
                    )
                    narrative = fallback_narrative
            else:
                extra_failures.append(
                    f"write_brief LLM failed ({primary_exc}); used deterministic narrative."
                )
                narrative = fallback_narrative

    run_notes = _build_run_notes(state, analysis, extra_failures)
    allowed = allowed_numbers_from_analysis(analysis, run_notes)

    summary = _sanitise_prose(narrative.summary, fallback_narrative.summary, allowed)
    demand_finding = _sanitise_prose(
        narrative.demand_finding, fallback_narrative.demand_finding, allowed
    )
    comp_finding = _sanitise_prose(
        narrative.compensation_finding, fallback_narrative.compensation_finding, allowed
    )
    skills_finding = _sanitise_prose(
        narrative.skills_finding, fallback_narrative.skills_finding, allowed
    )
    outlook_reason = _sanitise_prose(
        narrative.outlook_reason, fallback_narrative.outlook_reason, allowed
    )

    sb = analysis.salary_band
    n_sal = sb.n_with_salary if sb else 0
    disc_rate = sb.disclosure_rate if sb else 0.0

    demand_insight = Insight(
        finding=demand_finding,
        confidence=assign_confidence(analysis.relevant_count),
        supporting_postings=analysis.relevant_count,
        evidence=(
            f"{analysis.relevant_count} relevant postings across {analysis.distinct_employers} "
            f"employers; {analysis.posted_last_7d_pct}% in 7d, {analysis.posted_last_14d_pct}% in 14d."
        ),
    )

    if sb and sb.median is not None:
        comp_evidence = (
            f"{n_sal} of {analysis.relevant_count} postings disclose pay "
            f"({round(disc_rate * 100)}%); median {sb.currency} {sb.median:,.0f} "
            f"(P25 {sb.p25:,.0f}, P75 {sb.p75:,.0f})."
        )
    else:
        comp_evidence = (
            f"Only {n_sal} of {analysis.relevant_count} postings disclose pay; "
            "at least 5 are needed for a range."
        )
        comp_finding = comp_evidence

    comp_insight = Insight(
        finding=comp_finding,
        confidence=assign_confidence(n_sal, disc_rate, is_salary=True),
        supporting_postings=n_sal,
        evidence=comp_evidence,
    )

    rec_skills = recommend_skills(analysis.top_skills)
    skills_summary = (
        ", ".join(f"{s.skill} ({s.count}, {round(s.share * 100)}%)" for s in analysis.top_skills[:5])
        or "none"
    )
    top_skill_count = analysis.top_skills[0].count if analysis.top_skills else 0
    skills_confidence = (
        "Low"
        if top_skill_count < 5
        else assign_confidence(analysis.relevant_count, top_skill_share)
    )
    skills_insight = Insight(
        finding=skills_finding,
        confidence=skills_confidence,
        supporting_postings=analysis.relevant_count,
        evidence=(
            f"Snippet-extracted skills across {analysis.relevant_count} postings: {skills_summary}."
        ),
    )

    recommended_band = sb if (sb is not None and sb.median is not None) else None
    brief = MarketBrief(
        summary=summary,
        insights=[demand_insight, comp_insight, skills_insight],
        recommendations=Recommendations(
            suggested_title=narrative.suggested_title or req.role,
            salary_band=recommended_band,
            top_skills=rec_skills,
        ),
        hiring_outlook=HiringOutlook(rating=rating, reason=outlook_reason),
        run_notes=run_notes,
    )
    return {"brief": brief}


def render_markdown(brief: MarketBrief, role: str = "", location: str = "") -> str:
    """Render MarketBrief to clean Markdown using a deterministic Python template."""
    header = f"# Talent Market Brief: {role} ({location})" if role else "# Talent Market Brief"
    lines: list[str] = [
        header,
        "",
        "## Summary",
        brief.summary,
        "",
        "## Key Insights",
    ]
    for ins in brief.insights:
        lines.append(
            f"- **[{ins.confidence} | {ins.supporting_postings} postings]** {ins.finding}  "
        )
        lines.append(f"  *Evidence:* {ins.evidence}")

    lines.extend(["", "## Recommendations"])
    lines.append(f"- **Suggested Title:** {brief.recommendations.suggested_title}")
    sb = brief.recommendations.salary_band
    if sb and sb.median is not None:
        lines.append(
            f"- **Salary Band ({sb.currency}/{sb.period}):** "
            f"Median {sb.median:,.0f} (P25 {sb.p25:,.0f} – P75 {sb.p75:,.0f}; "
            f"{sb.n_with_salary} disclosed)"
        )
    else:
        lines.append("- **Salary Band:** Pay data not available")
    skills_str = ", ".join(brief.recommendations.top_skills) if brief.recommendations.top_skills else "None"
    lines.append(f"- **Top Skills:** {skills_str}")

    lines.extend(
        [
            "",
            "## Hiring Outlook",
            f"**{brief.hiring_outlook.rating}** — {brief.hiring_outlook.reason}",
            "",
            "## Run Notes",
            f"- **Postings fetched:** {brief.run_notes.postings_fetched}",
            f"- **Postings after dedupe:** {brief.run_notes.postings_after_dedupe}",
            f"- **Postings analysed:** {brief.run_notes.postings_analysed}",
        ]
    )
    if brief.run_notes.questions_asked:
        lines.append(f"- **Questions asked:** {'; '.join(brief.run_notes.questions_asked)}")
    if brief.run_notes.broadening_steps:
        lines.append(f"- **Broadening steps:** {'; '.join(brief.run_notes.broadening_steps)}")
    if brief.run_notes.assumptions:
        lines.append(f"- **Assumptions:** {'; '.join(brief.run_notes.assumptions)}")
    if brief.run_notes.failures:
        lines.append(f"- **Failures:** {'; '.join(brief.run_notes.failures)}")

    return "\n".join(lines) + "\n"
