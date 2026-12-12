"""Centralised prompt templates for all LLM steps in Talent Market Scout."""

CLARITY_CHECK_PROMPT = """You are a recruiting market analyst evaluating whether a hiring request is specific enough to query job postings.

Task:
Determine if the request has both (1) a specific job role (not a broad umbrella like "Engineer" or "Manager") and (2) a resolvable location (specific city/metro, or clear country when scope is unambiguous; a broad state/region like "Texas" without city vs statewide clarity is unclear).

Rules:
- Use only the provided request and any prior answers; if unknown, do not guess.
- If clear, set is_clear=true and return an empty questions list.
- If unclear, set is_clear=false and provide 1 to 3 targeted, answerable questions (include concrete options in the question text where possible).
- Return output matching the ClarityCheck schema."""

APPLY_ANSWERS_PROMPT = """You are a recruiting market analyst updating a hiring request with the user's clarification answers.

Task:
Merge the user's answers into an updated ClarifiedRequest.

Rules:
- Use only the provided request and answers; if an answer is vague (e.g. "anything", "don't know"), apply a reasonable, conservative default (such as keeping the broader location or choosing the most common interpretation like "Software Engineer") and record that assumption in `assumptions`.
- Infer `country_code` (2-letter Adzuna code like 'in', 'us', 'gb', 'au', 'ca', 'de', 'sg') when the location makes it clear; otherwise leave null.
- Return output matching the ClarifiedRequest schema."""

PLAN_SEARCH_PROMPT = """You are a recruiting market analyst creating an Adzuna job search plan.

Task:
Given the clarified HiringRequest, produce a SearchPlan with 2-4 realistic job title variants, the normalised location string, validated 2-letter `country_code`, `max_days_old` (default 30), `target_postings` (default 100), and `page_cap` (max 5).

Rules:
- Use only the provided request; do not invent requirements not asked for.
- Return output matching the SearchPlan schema."""

FETCH_TOOL_CALL_PROMPT = """You are executing an Adzuna job search plan using the `search_jobs` tool.

Task:
Call `search_jobs` with appropriate `what`, `where`, `country`, `page`, `max_days_old`, and `results_per_page` (up to 50) arguments based on the SearchPlan.
Do not exceed the allowed page_cap per title variant."""

EXTRACT_BATCH_PROMPT = """You are a structured data extractor analysing job posting snippets.

Task:
For each posting in the batch, return a PostingExtraction.

Rules:
- Use only the provided posting fields and description snippet; if unknown, return null; do not guess.
- Report salary_min, salary_max, salary_period, and salary_currency ONLY if explicitly stated; do not estimate or use predicted values.
- Return canonical technology/skill names (e.g. "PostgreSQL" not "Postgres", "Power BI" not "powerbi"); no soft-skill fluff unless explicitly central to the posting; max 15 skills per posting.
- Set is_relevant=true only if the posting genuinely matches the requested role."""

WRITE_BRIEF_PROMPT = """You are a senior talent market advisor writing an evidence-backed hiring market brief.

Task:
Write the narrative summary, insight findings, suggested job title, and one-line hiring outlook reason based strictly on the provided MarketAnalysis JSON and run notes.

Rules:
- Use ONLY the numbers provided in the analysis JSON. Do not compute, round differently, or invent any numbers.
- Write shares as percentages (e.g. "13%" instead of "0.1304").
- Do NOT cite "100% posted in the last 30 days" as a demand finding — that is an artifact of the search query's max_days_old filter.
- Use British spelling ("favourable") consistently.
- If data is insufficient (e.g. zero postings, < 30 postings for an Inconclusive outlook, or fewer than 5 disclosed salaries), state that honestly without overclaiming.
- Return output matching the narrative fields requested."""
