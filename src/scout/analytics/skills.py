"""Canonical skill normalisation and per-posting frequency counting."""

from __future__ import annotations

import re

from scout.schemas import PostingExtraction, SkillStat

# Alias dictionary applied after lowercasing and punctuation stripping
SKILL_ALIASES: dict[str, str] = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "psql": "PostgreSQL",
    "mysql": "MySQL",
    "mssql": "SQL Server",
    "sql server": "SQL Server",
    "sql": "SQL",
    "py": "Python",
    "python": "Python",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "power bi": "Power BI",
    "powerbi": "Power BI",
    "tableau": "Tableau",
    "excel": "Excel",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "azure": "Azure",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "docker": "Docker",
    "react": "React",
    "reactjs": "React",
    "node": "Node.js",
    "nodejs": "Node.js",
    "spark": "Apache Spark",
    "pyspark": "Apache Spark",
    "snowflake": "Snowflake",
    "dbt": "dbt",
    "airflow": "Apache Airflow",
    "looker": "Looker",
    "git": "Git",
    "ci cd": "CI/CD",
    "cicd": "CI/CD",
}


MIN_SKILL_RECOMMENDATION_COUNT = 2
_NOISE_SKILLS = {"ant"}


def canonicalise_skill(raw_skill: str) -> str:
    """Normalise a skill string via lowercasing, punctuation stripping, and alias lookup."""
    cleaned = re.sub(r"[^a-z0-9+#.\s]", " ", raw_skill.lower())
    collapsed = " ".join(cleaned.split())
    if not collapsed or collapsed in _NOISE_SKILLS:
        return ""
    if collapsed in SKILL_ALIASES:
        return SKILL_ALIASES[collapsed]
    return raw_skill.strip()


def recommend_skills(
    top_skills: list[SkillStat],
    min_count: int = MIN_SKILL_RECOMMENDATION_COUNT,
    max_skills: int = 8,
) -> list[str]:
    """Return only skills appearing in at least `min_count` postings to filter single-mention noise."""
    return [s.skill for s in top_skills if s.count >= min_count][:max_skills]


def aggregate_skills(
    extractions: list[PostingExtraction],
    top_n: int = 10,
) -> list[SkillStat]:
    """Count each canonical skill at most once per posting and return top_n SkillStats."""
    n_postings = len(extractions)
    if n_postings == 0:
        return []

    skill_postings: dict[str, list[str]] = {}
    for ext in extractions:
        unique_for_posting: set[str] = set()
        for raw in ext.skills:
            canon = canonicalise_skill(raw)
            if canon:
                unique_for_posting.add(canon)
        for skill in unique_for_posting:
            skill_postings.setdefault(skill, []).append(ext.posting_id)

    sorted_skills = sorted(
        skill_postings.items(),
        key=lambda item: (-len(item[1]), item[0]),
    )[:top_n]

    return [
        SkillStat(
            skill=skill,
            count=len(pids),
            share=round(len(pids) / n_postings, 4),
            posting_ids=pids,
        )
        for skill, pids in sorted_skills
    ]
