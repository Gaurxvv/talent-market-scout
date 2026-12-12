# Design Decisions Log

This file records design choices, trade-offs, and assumptions made during the build.

## Phase 1: Setup & Skeleton
- **Blueprint file**: Stored the build specification in `BLUEPRINT.md` at the repository root.
- **Package layout**: Used `src/scout/` with `pyproject.toml` (`pythonpath = ["src"]` for pytest) and `requirements.txt` so both `pip install -r requirements.txt` and `pip install -e .` work out of the box.
- **Provider flexibility**: Defaulted `LLM_PROVIDER=anthropic` and `LLM_MODEL=claude-sonnet-4-5` per spec. The model factory in `src/scout/config.py` lazily imports `langchain_anthropic`, `langchain_openai`, or `langchain_google_genai` based on `LLM_PROVIDER`, so only the configured provider package needs to be installed.
- **Fail-fast key validation**: `validate_config()` raises a custom `ConfigError` with a single-line actionable message when required keys (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and the active provider's API key) are missing, and `cli.py` catches it cleanly without printing a traceback.

## Phase 1: Graph Skeleton, HITL Clarification & Adzuna Tool
- **Separate `route_after_fetch` and `route_fetch_or_fanout`**: Kept `route_after_fetch(state) -> str` as a pure, unit-testable function returning `"broaden_search"` or `"prepare_batches"`, and added `route_fetch_or_fanout(state)` in `src/scout/graph.py` to return `list[Send]` for LangGraph's `Send` fan-out.
- **Clarification cap**: Enforced `MAX_CLARIFY_ROUNDS = 2` inside `check_clarity` before calling the LLM so vague user answers cannot trigger infinite `ask_user` loops.
- **Resume payload normalisation**: `_format_answers()` in `src/scout/nodes/clarify.py` accepts `dict`, `list`, or `str` from `Command(resume=...)` so both CLI and programmatic callers work seamlessly.
- **Adzuna structured errors**: `search_jobs` in `src/scout/tools/adzuna.py` validates `country` against `SUPPORTED_ADZUNA_COUNTRIES` and catches retry-exhausted HTTP errors, returning `{"error": ..., "postings": [], "count": 0}` so the graph never crashes mid-run.

## Phase 2: Search Planning, Tool-Calling Fetch, Dedupe & Broadening
- **Bounded tool-calling loop**: `fetch_postings` binds `search_jobs` to the LLM and caps tool executions at `page_cap * len(title_variants)` and stops early if `target_postings` is reached.
- **Two-key deduplication**: `dedupe_postings` removes duplicates by Adzuna `id` first and normalised `(title, company, location)` second, logging `n_removed_duplicates` in `run_notes`.
- **Code-level relevance pre-filter**: `filter_relevant_postings` uses token overlap (ignoring common stopwords/seniority words) against `title_variants` so `route_after_fetch` can check sufficiency without extra LLM calls.
- **Fixed broadening order**: Attempt 1 adds broader title variants and extends `max_days_old` from 30 to 60; Attempt 2 widens `location` (city → state/country) and drops `seniority`.

## Phase 3: Analytics, Batch Extraction & Pure-Python Aggregation
- **Confidence thresholds (`src/scout/analytics/confidence.py`)**:
  - `High`: `>= 30` supporting postings with `>= 30%` consistency share (and `>= 15` disclosed salaries for pay insights).
  - `Medium`: `10–29` supporting postings, or `>= 30` with mixed/inconsistent evidence (`< 30%`).
  - `Low`: `< 10` supporting postings.
- **Salary normalisation (`src/scout/analytics/salary.py`)**: Annualises via `hour*2080`, `day*260`, `week*52`, `month*12`, `year*1`. Excludes `salary_is_predicted == "1"`, drops `< 1%` or `> 100x` median outliers, and withholds median/P25/P75 when `n_with_salary < 5`.
- **Resilient batch extraction (`src/scout/nodes/analyse.py`)**: Retries primary LLM 2x via `tenacity`, falls back to `FALLBACK_LLM_MODEL` if set, and skips only the failing batch with a run note so `Send` fan-in never aborts the whole run.

## Phase 4: Brief Generation, Traceability & Markdown Rendering
- **Prose-only LLM output + Python number injection**: `write_brief` asks the LLM only for `BriefNarrative` (prose fields). All numbers, `SalaryBand`, `supporting_postings`, `confidence` tags, and `HiringOutlook.rating` are injected deterministically from `MarketAnalysis`.
- **Zero-untraceable-numbers guard**: `_sanitise_prose()` checks every numeric token in LLM-generated prose against `allowed_numbers_from_analysis()` and falls back to the deterministic template if an ungrounded number is detected.
- **Deterministic Markdown template**: `render_markdown()` formats `MarketBrief` into `brief.md` in pure Python without an extra LLM call.

## Phase 7: Extras (Streamlit UI, Plan Approval, InMemoryStore)
- **Opt-in `approve_plan` interrupt**: Added `require_plan_approval: bool` to `ScoutState` (default `False` so core CLI/tests remain unchanged, enabled via `--approve-plan` or the Streamlit checkbox).
- **Long-term currency memory**: `compile_graph()` attaches `InMemoryStore()`, and `intake` uses `get_store()` / `get_config()` to save/recall preferred currency per `user_id` across separate `thread_id` runs.
- **Streamlit UI (`app.py`)**: Stores `graph`, `thread_id`, and `result` in `st.session_state`, handles both `clarification` and `plan_approval` interrupts with forms, and provides `brief.md` / `brief.json` downloads.

## Post-Review Validation & Honesty Fixes
- **`Inconclusive` outlook for small snapshots (`< 30` postings)**: A single snapshot without a historical baseline cannot justify `"Favourable"`, so `compute_hiring_outlook_rating` returns `"Inconclusive"` when `relevant_count < 30`.
- **Location & exclusion validation (`merge_analysis`)**: Validates posting locations against the target city/metro (documenting NCR/metro expansions like Delhi → Noida/Gurugram and excluding mismatched cities) and logs an explicit exclusion breakdown (`prefilter_excluded`, `llm_irrelevant_excluded`, `location_excluded`).
- **Skill noise & confidence**: Suppressed `"Ant"` false-match noise, required `count >= 2` (`recommend_skills`) for `recommendations.top_skills`, and marked skills insights `Low` confidence when `< 5` postings support the top skill or share `< 15%`.
- **Wording & filter-effect guard**: Formatted shares as `"13%"` instead of `"0.1304"`, simplified insufficient-pay copy to `"Only X of Y postings disclose pay; at least 5 are needed for a range."`, replaced internal clarification-cap messages with user-facing assumptions, and instructed the brief prompt not to cite the `max_days_old=30` query filter as a demand signal.
