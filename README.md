# Talent Market Scout

A **human-in-the-loop LangGraph agent** that takes a hiring request (role, location, and optional details), asks targeted clarifying questions only when needed, fetches real job postings via the **Adzuna API**, computes market statistics in Python, and outputs an **evidence-backed market brief** as JSON (`brief.json`) and Markdown (`brief.md`).

## Architecture

```
START
  │
  ▼
intake ──► check_clarity ──┬── clear ─────────────────────────┐
                           │                                   │
                           └── unclear ► ask_user (interrupt)  │
                                              │ resume(answers)│
                                              ▼                │
                                        apply_answers ─────────┤
                                                               ▼
                                                          plan_search
                                                               │
                                                               ▼
                                                        fetch_postings ◄──────┐
                                                               │              │
                                                        route_after_fetch     │
                                              ┌── enough OR retries>=2        │
                                              │                 │             │
                                              │                 └─ too few ► broaden_search
                                              ▼
                                       prepare_batches
                                              │ (Send fan-out, one per batch)
                                              ▼
                                       analyse_batch × N  (parallel)
                                              │
                                              ▼
                                         merge_analysis   (pure Python aggregation)
                                              │
                                              ▼
                                         write_brief
                                              │
                                              ▼
                                             END
```

### Key Design Principles
- **Python computes every number:** Counts, medians, percentiles (P25/P75), recency shares, skill frequencies, and confidence tags are computed deterministically in `src/scout/analytics/`. The LLM handles only per-posting extraction and narrative prose.
- **Zero untraceable numbers:** `write_brief` injects all numbers programmatically and validates LLM prose against `MarketAnalysis` via `_sanitise_prose()`.
- **Graceful degradation:** API timeouts, 429s, 5xx errors, unsupported countries, and malformed LLM outputs are caught, logged in `run_notes`, and never crash a run mid-flight.

## Setup

1. **Clone & create a virtual environment (Python 3.11+):**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # macOS/Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt -e .
   ```

3. **Configure environment variables:**
   ```bash
   cp .env.example .env
   ```
   Fill in your keys in `.env`:
   - `LLM_PROVIDER` (`anthropic` | `openai` | `google`) and `LLM_MODEL`
   - Provider API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GOOGLE_API_KEY`)
   - `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`
   - Optional: `FALLBACK_LLM_MODEL` for structured-output fallback

## How to Run

### CLI (interactive or with flags)
```bash
python -m scout.cli --role "Data Analyst" --location "Bangalore"
```
Or interactively:
```bash
python -m scout.cli
```
Outputs are written to `output/brief.json` and `output/brief.md`, and the Markdown brief is printed to stdout.

### Run Tests (no network or API keys required)
```bash
pytest -v
```

## How Pause & Resume Works (HITL)
1. `check_clarity` evaluates whether the role and location are specific enough.
2. If unclear (e.g. `"Engineer"` in `"Texas"`), `route_after_clarity` routes to `ask_user`, which calls LangGraph's `interrupt({"type": "clarification", "questions": ...})`.
3. `MemorySaver` checkpoints the graph state under `config = {"configurable": {"thread_id": thread_id}}`.
4. The CLI collects answers from the user and resumes the **exact same `thread_id`** via `graph.invoke(Command(resume=answers), config)`.
5. `apply_answers` merges the answers into an updated `HiringRequest` and loops back to `check_clarity` (capped at `MAX_CLARIFY_ROUNDS = 2` to prevent infinite loops on vague answers).

## Known Limitations
- Adzuna returns **description snippets**, not full job texts, so skills are underreported.
- Adzuna salary data is sparse and often predicted (`salary_is_predicted == "1"`), which we exclude from disclosed pay statistics.
- Job postings measure **employer demand**, not candidate **supply**, so `HiringOutlook` is a demand-side proxy.
- Adzuna coverage and deduplication vary by country; counts are not exact market totals.
- `MemorySaver` stores checkpoints in memory only (use `SqliteSaver` or Postgres in production).
- LLM extraction can mis-tag niche skills; the alias map in `src/scout/analytics/skills.py` covers common variants.

### Streamlit UI & Cloud Deployment
Run the web UI locally (supports both clarification and optional plan-approval pauses):
```bash
streamlit run app.py
```
To deploy on **Streamlit Community Cloud**, push the repository to GitHub, select `app.py` as the main file, and add your `.env` keys in **App Settings → Secrets**.
