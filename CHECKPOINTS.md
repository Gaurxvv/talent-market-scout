# Checkpoints Log

## CP0 🛑 — Setup sane (Phase 1)
- **Status:** PASSED
- **What ran:**
  - `python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r requirements.txt -e .`
  - `.\.venv\Scripts\python.exe -m scout.cli` with no `.env` / missing keys
  - `.\.venv\Scripts\python.exe -m scout.cli` with `ANTHROPIC_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` set
  - `git check-ignore -v .env test.pdf`
- **Results:**
  - Dependencies installed cleanly in `.venv` (`langgraph-1.3.2`, `langchain-1.6.0`, `langchain-anthropic-1.9.0`, `pydantic-2.14.4`, `httpx-0.29.0`, `tenacity-9.2.1`, `python-dotenv-1.2.4`, `pytest-9.2.0`).
  - Missing keys exited with code `1` and a one-line message (`Configuration error: Missing required environment variable(s) in .env: ...`), no stack trace.
  - With keys present, CLI exited with code `0` (`Talent Market Scout ready (provider=anthropic, model=claude-sonnet-4-5).`).
  - `.env` and `*.pdf` confirmed git-ignored; `.env.example` exists.
- **Assumptions:**
  - Used a local `.venv` (Python 3.12.10) for isolation; `.venv/` is in `.gitignore`.

## CP1 — Graph compiles (Phase 1)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -c "from scout.graph import compile_graph; g = compile_graph(); print(g.get_graph().draw_mermaid())"` and `test_cp1_graph_compiles_with_mermaid`.
- **Results:** Compiled with `MemorySaver`. Mermaid diagram includes all 10 nodes (`intake`, `check_clarity`, `ask_user`, `apply_answers`, `plan_search`, `fetch_postings`, `broaden_search`, `analyse_batch`, `merge_analysis`, `write_brief`) and both conditional edges. Every field in `ScoutState`, `HiringRequest`, and `SearchPlan` has an inline one-line comment.

## CP2 🛑 — Pause and resume work (Phase 1)
- **Status:** PASSED (mocked LLM & Adzuna HTTP; `.env` not yet populated for live run)
- **What ran:** `.\.venv\Scripts\python.exe -m pytest -v` (`test_cp2_ambiguous_request_pauses_and_resumes_on_same_thread`, `test_cp2_clarification_cap_prevents_infinite_loop`).
- **Results:**
  - `"Engineer, Texas"` paused at `interrupt()` with `type="clarification"` and 2 questions.
  - A different `thread_id` had empty state and did not resume the paused run.
  - `Command(resume=user_answers)` on the same `thread_id` resumed cleanly, recorded `answers` and `Ask/Answered` in `run_notes`, updated `HiringRequest` to `Software Engineer` in `Austin, TX`, and produced a `MarketBrief`.
  - Clarification cap (`MAX_CLARIFY_ROUNDS = 2`) prevented infinite looping on vague answers.

## CP3 — Clear request skips pause (Phase 1)
- **Status:** PASSED (mocked LLM & Adzuna HTTP)
- **What ran:** `test_cp3_clear_request_skips_pause` in `tests/test_phase1_hitl.py`.
- **Results:** `"Data Analyst, Bangalore"` inferred `country_code="in"`, produced no `__interrupt__`, flowed straight to `plan_search` -> `fetch_postings`, and returned 18 trimmed postings.
