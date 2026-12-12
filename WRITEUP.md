# Talent Market Scout — 1-Page Architecture & Design Write-Up

## 1. Architecture
Talent Market Scout is built as a typed `StateGraph` in LangGraph (`src/scout/graph.py`) with a strict separation between **LLM reasoning** (clarity checks, search planning, per-posting skill/salary extraction, and narrative prose) and **deterministic Python computation** (deduplication, relevance pre-filtering, salary annualisation, percentile stats, skill counting, confidence tagging, and hiring outlook).

After `intake` normalises the `HiringRequest`, `check_clarity` routes either to `ask_user` (HITL pause) or directly to `plan_search`. `fetch_postings` binds `@tool search_jobs` to the LLM in a bounded tool-calling loop (`page_cap * len(title_variants)`). A second conditional edge (`route_after_fetch`) triggers `broaden_search` up to `MAX_RETRIES = 2` times when fewer than `MIN_POSTINGS = 15` relevant postings are found (Attempt 1: broaden title variants + extend `max_days_old` 30→60; Attempt 2: widen location + drop seniority). When sufficient postings are gathered or retries are exhausted, `prepare_batches` fans out chunks of 50 postings via LangGraph `Send` to parallel `analyse_batch` workers, `merge_analysis` aggregates everything in Python, and `write_brief` renders `MarketBrief` to JSON and Markdown.

## 2. Human-in-the-Loop (HITL)
Clarification uses LangGraph's `interrupt()` inside a dedicated `ask_user` node (`src/scout/nodes/clarify.py`) with **no side effects prior to `interrupt()`**, because LangGraph re-executes the node from the top upon `Command(resume=...)`. State is persisted across the pause by `MemorySaver` keyed on `thread_id`. After `apply_answers` updates the `HiringRequest`, the graph loops back to `check_clarity` with a hard cap (`MAX_CLARIFY_ROUNDS = 2`) so vague user answers ("anything", "don't know") trigger a documented default assumption rather than an infinite loop.

## 3. Failure Modes (Observed & Honest)
1. **Description snippets underreport skills:** Adzuna's search API returns truncated snippets rather than full job descriptions, which limits skill recall.
2. **Sparse and predicted salaries:** Many Adzuna postings lack employer-disclosed pay or provide `salary_is_predicted="1"`. Excluding predicted salaries often drops `n_with_salary` below 5, forcing the brief to withhold a salary band.
3. **Demand-only outlook & location/sample-size validation:** Job-ad volume and recency measure employer demand, not candidate supply. Without a historical baseline, a single small snapshot (`< 30` postings) cannot support a "Favourable" rating, so `merge_analysis` runs a validation step that checks sample size (marking `< 30` as `Inconclusive`) and verifies posting locations against the target city/metro (flagging NCR/satellite expansions like Delhi → Noida/Gurugram and excluding mismatched cities).
4. **LLM structured-output failures & hallucinated numbers:** `analyse_batch` and `write_brief` handle malformed responses via 2x `tenacity` retries → `FALLBACK_LLM_MODEL` → deterministic fallback/skip with a `run_notes` entry. Additionally, `_sanitise_prose()` rejects any LLM narrative containing a number not present in `MarketAnalysis`. Single-mention skill noise (e.g., `"Ant"`, one-off tools) is filtered out of recommendations (`count >= 2`).
5. **In-memory checkpointing:** `MemorySaver` loses paused runs if the process exits before resume; production deployments should swap in `SqliteSaver` or `PostgresSaver`.

## 4. What's Next
- Replace `MemorySaver` with `SqliteSaver` for durable pause/resume across restarts.
- Add an optional `approve_plan` second `interrupt()` before `fetch_postings` and a Streamlit UI (`app.py`) for interactive review.
- Enrich postings with a secondary job-board API or full-text endpoint where legally available to improve skill and salary coverage.
