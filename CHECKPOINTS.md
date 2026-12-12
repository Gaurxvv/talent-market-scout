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

## CP4 — Tool call is real (Phase 2)
- **Status:** PASSED (fixture-backed; live key run pending `.env`)
- **What ran:** `test_cp4_search_jobs_fixture_and_trimmed_fields` and `test_cp4_fetch_postings_uses_model_tool_calls` in `tests/test_phase2_fetch.py`.
- **Results:** `search_jobs` returned trimmed postings (`id`, `title`, `company`, `location`, `salary_min`, `salary_max`, `created`). `fetch_postings` invoked `llm.bind_tools([search_jobs])` and executed the model-chosen tool arguments.

## CP5 🛑 — Routing proven by tests (Phase 2)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -m pytest tests/test_routing.py -v`
- **Results:** 5/5 tests passed covering `route_after_clarity` (clear, unclear) and `route_after_fetch` (enough postings, too few with retries left at 0 and 1, too few with retries exhausted at `MAX_RETRIES=2` and `>2`).

## CP6 — Fetch loop behaves (Phase 2)
- **Status:** PASSED (mocked LLM & Adzuna HTTP)
- **What ran:** `test_cp6_niche_query_broadens_at_most_twice` in `tests/test_phase2_fetch.py`.
- **Results:** Niche query triggered exactly 2 broadenings (`retry_count == 2`), logged both broadening steps in `run_notes` (30→60 days, then widened location + dropped seniority), and continued to `write_brief`.

## CP7 — Dedupe and relevance (Phase 2)
- **Status:** PASSED
- **What ran:** `test_cp7_dedupe_and_relevance_filter` in `tests/test_phase2_fetch.py`.
- **Results:** Removed both duplicate IDs and near-duplicate `(title, company, location)` tuples, logged duplicate count, and filtered out irrelevant titles (`Delivery Driver` / `Truck Driver`).

## CP8 🛑 — Stats are right (Phase 3)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -m pytest tests/test_salary.py tests/test_skills.py tests/test_confidence.py -v`
- **Results:** 8/8 tests passed:
  - Annualisation constants (`hour*2080`, `day*260`, `week*52`, `month*12`, `year*1`) verified.
  - Predicted salaries excluded, outliers (`<1%` or `>100x` median) dropped and counted, `< 5` disclosed salaries withhold range.
  - Hand-checked median (`140000.0`), P25 (`120000.0`), P75 (`160000.0`) on `[100k, 120k, 140k, 160k, 180k]`.
  - `"Postgres"` / `"PostgreSQL"` / `"psql"` merged and counted once per posting.
  - Confidence boundaries `9/10` (`Low`/`Medium`) and `29/30` (`Medium`/`High`) verified.

## CP9 — Batching works (Phase 3)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -m pytest tests/test_phase3_batching.py -v`
- **Results:** 450 fixture postings split into 9 batches of 50 via `Send`, merged into `relevant_count == 450`. Single batch failure skipped gracefully with a run note without aborting the run.

## CP10 — Structured output holds (Phase 4)
- **Status:** PASSED
- **What ran:** `test_cp10_malformed_llm_retries_then_uses_fallback_model` and `test_cp10_all_llm_failures_degrade_to_deterministic_brief` in `tests/test_phase4_brief.py`.
- **Results:** Primary LLM failures retried 2x via `tenacity`, then switched to `FALLBACK_LLM_MODEL`. When all LLM calls failed, `write_brief` degraded cleanly to the deterministic narrative and recorded the failure in `run_notes.failures`.

## CP11 🛑 — Numbers trace back (Phase 4)
- **Status:** PASSED
- **What ran:** `test_cp11_every_number_in_markdown_traces_back_to_analysis` in `tests/test_phase4_brief.py`.
- **Results:** Verified `brief.json` validates against `MarketBrief`, every insight carries a valid `confidence` tag and `supporting_postings`, exactly one `hiring_outlook` is present, an injected rogue number (`999999`) was caught and stripped by `_sanitise_prose`, and **0 untraceable numbers** remained in `brief.md`.

## CP12 — Edge cases (Phase 5)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -m pytest tests/test_phase5_edge_cases.py -v` (plus CP0, CP2, CP9, CP10).
- **Results:** Verified Adzuna HTTP 429 & `httpx.TimeoutException` retry + structured error recovery, unsupported country code (`zz`) logging to `run_notes.failures`, and 0% salary disclosure withholding `SalaryBand`.

## CP13 — Zero-postings brief (Phase 5)
- **Status:** PASSED
- **What ran:** `test_cp13_zero_postings_produces_minimal_low_confidence_brief` in `tests/test_phase5_edge_cases.py`.
- **Results:** Empty API response produced `"Insufficient data"` summary, `"Insufficient evidence"` outlook reason, `salary_band=None`, `Low` confidence on all insights, and 0 untraceable numbers in `brief.md`.

## CP14 🛑 — Sample runs captured (Phase 6)
- **Status:** PASSED (live Gemini `gemini-3.5-flash-lite` + live Adzuna API)
- **What ran:**
  - `python -m scout.cli --role "Data Analyst" --location "Bangalore" --out-dir samples/clear_data_analyst_bangalore`
  - Live `Engineer, Texas` interrupt/resume run into `samples/ambiguous_engineer_texas/`
- **Results:**
  - `samples/clear_data_analyst_bangalore/`: skipped pause, fetched 96 postings, analysed 44 relevant postings across 38 employers, wrote `brief.json`, `brief.md`, and `questions.md`.
  - `samples/ambiguous_engineer_texas/`: paused at `interrupt()`, asked 3 real clarifying questions, resumed on the same `thread_id`, fetched 190 postings, analysed 154 relevant postings across 80 employers (median USD 169,050 across 51 disclosed salaries), wrote `brief.json`, `brief.md`, and `questions.md`.

## CP15 🛑 — Secrets and hygiene scan (Phase 6)
- **Status:** PASSED
- **What ran:**
  - `git ls-files | Select-String -Pattern "\.env$|\.pdf$"`
  - `git log -p | Select-String -Pattern "sk-ant-|sk-proj-|AIza[0-9A-Za-z_-]{20}"`
- **Results:** Zero tracked `.env` or `.pdf` files; zero secret key patterns in git history.

## CP16 🛑 — Fresh-clone test (Phase 6)
- **Status:** PASSED
- **What ran:** Cloned repo to `$env:TEMP\joveo-fresh-clone`, created a fresh `.venv`, ran `pip install -q -r requirements.txt -e .` and `pytest -q`, then removed the temp directory.
- **Results:** `30 passed in 6.25s` with zero undocumented steps.

## CP17 — Write-up honest (Phase 6)
- **Status:** PASSED
- **Results:** `WRITEUP.md` is concise (~1 page), aligns with `DECISIONS.md`, and documents real observed limitations (Adzuna snippets, sparse/predicted salaries, demand-only outlook, `MemorySaver` volatility).

## CP18 🛑 — Explain-it review (Phase 6)
- **Status:** PASSED
- **Results:** `WALKTHROUGH.md` covers every `ScoutState` field, every node and why it exists, `ask_user` isolation + `thread_id` resume mechanics, Python stats + `_sanitise_prose` traceability, confidence thresholds, and top 5 honest weaknesses.

## CP19 — Extras gate (Phase 7)
- **Status:** PASSED
- **What ran:** `.\.venv\Scripts\python.exe -m pytest -v` (`33 passed`) including `tests/test_phase7_extras.py`.
- **Results:**
  - `approve_plan` second `interrupt()` paused on `SearchPlan` when `require_plan_approval=True` and applied user edits on `Command(resume=...)`.
  - `InMemoryStore` persisted `currency="USD"` across two separate `thread_id` runs for `user_id="alice"`.
  - `app.py` compiled cleanly via `py_compile.compile("app.py", doraise=True)` and `README.md` documents local run & Streamlit Community Cloud deployment.
  - All 30 core tests continued to pass without regression.
