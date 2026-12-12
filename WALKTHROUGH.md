# Talent Market Scout — Live Walkthrough & Interview Sheet

Use this sheet to explain every part of the system without opening the code.

---

## 1. State Fields (`src/scout/state.py`)
- **`request` (`HiringRequest`)**: Validated target `role`, `location`, `seniority`, `work_mode`, `currency`, and `country_code`.
- **`needs_clarification` (`bool`)**: Set by `check_clarity`; drives `route_after_clarity`.
- **`clarifying_questions` (`list[str]`)**: 1–3 targeted questions shown to the user during `interrupt()`.
- **`answers` (`dict[str, str]`)**: Question → answer mapping returned by `Command(resume=...)`.
- **`clarify_rounds` (`int`)**: Number of clarification rounds completed; capped at `2` to prevent infinite loops.
- **`search_plan` (`SearchPlan | None`)**: `title_variants`, `location`, `country_code`, `max_days_old`, `target_postings`, `page_cap`.
- **`raw_postings` (`Annotated[list[dict], add_unique_by_id]`)**: Deduplicated Adzuna postings accumulated across fetch/broaden passes.
- **`relevant_postings` (`list[dict]`)**: Postings remaining after the cheap code-level title-overlap pre-filter.
- **`retry_count` (`int`)**: Broadening attempts executed (`0` to `2`).
- **`batch_results` (`Annotated[list[BatchExtraction], operator.add]`)**: Fan-in list collecting results from parallel `Send("analyse_batch", ...)` workers.
- **`analysis` (`MarketAnalysis | None`)**: Pure-Python aggregated stats (demand, salary band, top skills, posting IDs).
- **`brief` (`MarketBrief | None`)**: Final structured brief rendered to `brief.json` and `brief.md`.
- **`run_notes` (`Annotated[list[str], operator.add]`)**: Append-only audit trail of assumptions, broadenings, and failures.

---

## 2. Nodes & Why Each Exists
1. **`intake`**: Strips whitespace and infers obvious `country_code` (e.g. Bangalore → `in`, Texas → `us`) in Python without spending an LLM call.
2. **`check_clarity`**: LLM structured check deciding if role + location are specific enough; enforces `clarify_rounds < 2`.
3. **`ask_user`**: Calls `interrupt()` to pause for human input. **Isolated in its own node with zero prior side effects** because LangGraph re-executes the node from the top on resume.
4. **`apply_answers`**: Merges user answers into an updated `HiringRequest` and logs any default assumptions for vague answers.
5. **`plan_search`**: Generates 2–4 title variants, validated country code, and rate-limit caps (`page_cap <= 5`).
6. **`fetch_postings`**: Binds `@tool search_jobs` to the LLM (bounded by `page_cap * len(title_variants)`), deduplicates by `id` and `(title, company, location)`, and pre-filters by title token overlap.
7. **`broaden_search`**: Runs up to 2 times when `< 15` relevant postings are found (Attempt 1: more variants + 60 days; Attempt 2: wider location + drop seniority).
8. **`analyse_batch`**: Parallel `Send` worker extracting per-posting `is_relevant`, canonical `skills`, and explicit `salary_*` (with retry → fallback model → skip).
9. **`merge_analysis`**: Pure-Python aggregation computing demand recency, top employers, annualised salary percentiles, and per-posting deduplicated skill counts.
10. **`write_brief`**: Asks the LLM for prose only (`BriefNarrative`), injects all numbers/confidence/outlook in Python, validates against untraceable numbers, and renders Markdown.

---

## 3. Pause, Resume & `thread_id`
- `compile_graph()` attaches `MemorySaver()`.
- When `ask_user` calls `interrupt(payload)`, LangGraph checkpoints the entire `ScoutState` under `config["configurable"]["thread_id"]` and returns `__interrupt__`.
- Calling `graph.invoke(Command(resume=answers), config)` with the **same `thread_id`** loads that checkpoint, injects `answers` as the return value of `interrupt()`, and continues to `apply_answers`. A different `thread_id` has an empty checkpoint and cannot resume the paused run.

---

## 4. Why Numbers Are Computed in Python & How Thresholds Were Chosen
- **Why Python:** LLMs hallucinate arithmetic, double-count repeated skills, and invent medians. Computing stats in Python guarantees every figure traces back to `posting_id`s, and `_sanitise_prose()` strips any LLM-generated number not present in `MarketAnalysis`.
- **Confidence thresholds (`src/scout/analytics/confidence.py`):**
  - **High** (`>= 30` postings + `>= 30%` consistency share; `>= 15` disclosed for salary): classic `n >= 30` central-limit rule of thumb for stable medians/shares.
  - **Medium** (`10–29` postings, or `>= 30` with `< 30%` consistency): directional signal, but sensitive to outliers.
  - **Low** (`< 10` postings): too small to generalise; flagged explicitly.

---

## 5. Top 5 Honest Weaknesses
1. **Snippets, not full JDs:** Adzuna returns truncated descriptions, so skills are underreported.
2. **Sparse disclosed pay:** Excluding `salary_is_predicted="1"` often leaves `< 5` disclosed salaries, withholding a salary band.
3. **Demand-side proxy only:** Job ads cannot measure candidate supply, so `HiringOutlook` is an approximation.
4. **In-memory checkpointer:** `MemorySaver` loses paused threads on process restart (needs `SqliteSaver` in production).
5. **Skill alias coverage:** The alias map handles common variants (`postgres`, `js`, `powerbi`), but rare/emerging tools rely on the LLM's canonicalisation.
