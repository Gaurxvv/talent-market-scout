# Talent Market Scout Agent: Build Spec (for the coding agent)

> **How to use this file:** Read it fully before writing code. Build in the phase order below. Commit after each phase with a meaningful message. After each phase, run the acceptance checks before moving on. If something is ambiguous, pick the simplest option, record it in `DECISIONS.md`, and continue.

---

## 0. Goal

Build a **human-in-the-loop LangGraph agent** that takes a hiring request (role + location + optional details), asks the user clarifying questions only when needed, fetches real job postings from the **Adzuna API**, analyses them, and outputs an **evidence-backed market brief** as **JSON and Markdown**.

The brief answers: how many jobs are open, what they pay, which skills employers want, and how hard the role is to hire.

**Priorities (in order):** a working core, explainable design, honest edge-case handling, then extras. A working core with fewer extras beats many unfinished features. The owner must be able to explain every line live, so **prefer simple, readable code with comments on the "why"**.

---

## 1. Hard rules

1. Python 3.11+, **LangGraph + LangChain** are required.
2. API keys live in `.env` only. Commit `.env.example`. **Never commit secrets.** `.env` is in `.gitignore`.
3. **Do not commit the assessment PDF.** Add `*.pdf` for assessment files to `.gitignore` if needed.
4. No scraping. Use only the Adzuna API.
5. No off-the-shelf salary/labour-market products as the core logic.
6. **All numbers (counts, medians, percentiles, shares) are computed in Python, never by the LLM.** The LLM is used for (a) extraction/normalisation per posting and (b) narrative text. Every figure in the brief must trace back to posting IDs.
7. The agent must never crash on bad input or API failure. Degrade gracefully and record it in run notes.

---

## 2. Tech stack

| Concern | Choice |
|---|---|
| Orchestration | `langgraph` (`StateGraph`, `interrupt`, `Command`, `Send`, `MemorySaver`) |
| LLM interface | `langchain` + one provider package (`langchain-anthropic` by default; keep provider swappable via env var) |
| Structured output | `pydantic` v2 + `llm.with_structured_output(Model)` |
| HTTP | `httpx` (or `requests`) with timeout |
| Retries | `tenacity` |
| Config | `python-dotenv` |
| Stats | stdlib `statistics` or `numpy` |
| UI (recommended) | `streamlit` (handles the pause) |
| Tests | `pytest` |

`.env.example`:

```
LLM_PROVIDER=anthropic          # anthropic | openai | google
LLM_MODEL=claude-sonnet-4-5     # any model supported by the provider package
FALLBACK_LLM_MODEL=             # optional, used if the primary returns malformed output
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
GOOGLE_API_KEY=
ADZUNA_APP_ID=
ADZUNA_APP_KEY=
```

---

## 3. Repository structure

```
talent-market-scout/
├── README.md
├── DECISIONS.md              # running log of design choices (feeds the write-up)
├── WRITEUP.md                # 1-page write-up (Phase 6)
├── .env.example
├── .gitignore
├── pyproject.toml / requirements.txt
├── src/scout/
│   ├── __init__.py
│   ├── config.py             # env loading, model factory, constants
│   ├── state.py              # typed graph state + Pydantic models for requests
│   ├── schemas.py            # Pydantic models: extraction, analysis, brief
│   ├── graph.py              # StateGraph assembly, routing functions, compile()
│   ├── nodes/
│   │   ├── intake.py
│   │   ├── clarify.py        # check_clarity + ask_user (interrupt)
│   │   ├── plan.py           # plan_search (+ optional approve_plan interrupt)
│   │   ├── fetch.py          # fetch_postings, dedupe, relevance filter, broaden
│   │   ├── analyse.py        # batching, extraction, aggregation (Send fan-out)
│   │   └── brief.py          # write_brief, render markdown
│   ├── tools/
│   │   └── adzuna.py         # @tool search_jobs
│   ├── analytics/
│   │   ├── salary.py         # normalisation + stats
│   │   ├── skills.py         # canonical skill merging + counting
│   │   ├── demand.py         # volume, recency, top employers
│   │   └── confidence.py     # thresholds
│   ├── prompts.py            # all prompts in one place
│   └── cli.py                # run + resume loop in the terminal
├── app.py                    # Streamlit UI (optional, Phase 7)
├── samples/
│   ├── clear_data_analyst_bangalore/   # brief.json, brief.md, questions.md
│   └── ambiguous_engineer_texas/       # brief.json, brief.md, questions.md
└── tests/
    ├── test_salary.py
    ├── test_skills.py
    ├── test_confidence.py
    ├── test_routing.py
    └── fixtures/             # sample Adzuna responses (no network in tests)
```

---

## 4. The flow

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
                                              (optional) approve_plan (interrupt)
                                                               │
                                                               ▼
                                                        fetch_postings ◄──────┐
                                                               │              │
                                                        check_enough          │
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

### The two required conditional edges

1. **`route_after_clarity`**: returns `"ask_user"` if `state.needs_clarification` else `"plan_search"`.
2. **`route_after_fetch`**: returns `"broaden_search"` if `len(relevant_postings) < MIN_POSTINGS and retry_count < MAX_RETRIES` else `"prepare_batches"`. `MAX_RETRIES = 2`, `MIN_POSTINGS = 15` (constants in `config.py`).

Routing logic lives **in the graph** (routing functions reading state), not hidden inside nodes.

---

## 5. State design (`state.py`)

Use a `TypedDict` (or Pydantic `BaseModel`) with explicit reducers. Every field must have a one-line comment explaining why it exists, because the owner will be asked to explain it field by field.

```python
class HiringRequest(BaseModel):
    role: str
    location: str
    seniority: str | None = None
    work_mode: Literal["remote", "onsite", "hybrid", "any"] = "any"
    currency: str | None = None          # target reporting currency, e.g. "INR"
    country_code: str | None = None      # Adzuna country, e.g. "in", "us", "gb"

class SearchPlan(BaseModel):
    title_variants: list[str]            # e.g. ["data analyst", "business data analyst"]
    location: str
    country_code: str
    max_days_old: int = 30
    target_postings: int = 100
    page_cap: int = 5                    # hard cap to protect rate limits

class ScoutState(TypedDict):
    request: HiringRequest
    needs_clarification: bool
    clarifying_questions: list[str]                 # 1-3 questions
    answers: dict[str, str]                         # question -> answer
    clarify_rounds: int                             # cap at 2 rounds to avoid loops
    search_plan: SearchPlan | None
    raw_postings: Annotated[list[dict], add_unique_by_id]   # reducer dedupes by id
    relevant_postings: list[dict]                   # after relevance filter
    retry_count: int                                # broaden attempts, max 2
    batch_results: Annotated[list[BatchExtraction], operator.add]  # fan-in from Send
    analysis: MarketAnalysis | None                 # computed stats (Python)
    brief: MarketBrief | None
    run_notes: Annotated[list[str], operator.add]   # assumptions, failures, retries
```

Keep it flat and explainable. Do not add fields without a reason.

---

## 6. Node specifications

### 6.1 `intake`
- Validate and normalise the incoming `HiringRequest`. Strip whitespace, infer `country_code` from location when obvious (Bangalore → `in`, Texas → `us`); otherwise leave `None` and let clarification handle it.
- Append a run note describing what was received.

### 6.2 `check_clarity` (LLM, structured output)
- Input: the request (and any answers so far).
- Output Pydantic model: `ClarityCheck(is_clear: bool, questions: list[str] (max 3), reasons: list[str])`.
- Mark **unclear** when, for example: the role maps to multiple distinct professions ("Engineer"), the location is a region/state where scope matters ("Texas"), country can't be determined, or the role is a single vague word.
- Mark **clear** for specific role + resolvable location ("Data Analyst, Bangalore").
- Questions must be **targeted and answerable** (offer options in the question text where possible).
- **Cap:** if `clarify_rounds >= 2`, force `is_clear = True` and record the assumption in run notes. This prevents infinite loops on vague answers.

### 6.3 `ask_user` (HITL pause #1): critical
```python
from langgraph.types import interrupt

def ask_user(state):
    # NOTE: node re-executes from the top on resume. Keep NO side effects before interrupt().
    answers = interrupt({
        "type": "clarification",
        "questions": state["clarifying_questions"],
    })
    return {
        "answers": answers,                       # dict or list matching the questions
        "clarify_rounds": state["clarify_rounds"] + 1,
        "run_notes": [f"Asked: {state['clarifying_questions']} | Answered: {answers}"],
    }
```
- Put `interrupt()` in a node **by itself** with no prior side effects.
- Resume from the caller with `graph.invoke(Command(resume=answers), config)` using the **same `thread_id`**.
- After `ask_user`, go to `apply_answers`: an LLM step (structured output) that merges the answers into an updated `HiringRequest` (e.g., role → "Software Engineer", location → "Austin, TX", country `us`). Then loop back to `check_clarity` once (bounded by `clarify_rounds`).
- **Vague answers** ("anything", "don't know"): do not loop forever. Apply a documented default assumption (e.g., "Software Engineer", whole state) and record it in `run_notes`.

### 6.4 `plan_search` (LLM, structured output → `SearchPlan`)
- Generate 2-4 title variants, resolve location + country code, set `max_days_old` (default 30), `target_postings`, `page_cap`.
- **Optional second pause `approve_plan`** (recommended): `interrupt({"type": "plan_approval", "plan": plan})`; the user can approve or edit. Implement only after the core works.

### 6.5 `fetch_postings` (tool calling)
- Bind the `search_jobs` tool to the model: `llm.bind_tools([search_jobs])`. The model decides the tool arguments from the plan (title, location, page). Execute the tool calls (a small loop, or `ToolNode`), cap total tool calls to `page_cap × len(title_variants)`.
- Merge results into `raw_postings` with dedupe (see §7.3).
- Run the **relevance filter** (§7.4) to produce `relevant_postings`.
- On tool failure: catch, add a run note, continue with whatever has been fetched.

### 6.6 `check_enough` / `route_after_fetch`
See §4. Pure Python routing function.

### 6.7 `broaden_search`
- Increment `retry_count`.
- Broaden in a fixed, documented order. Attempt 1: add more title variants and extend `max_days_old` (30 → 60). Attempt 2: widen location (city → state/region) and drop seniority. Record each broadening in `run_notes` so the brief can say exactly what changed.
- Then edge back to `fetch_postings`.

### 6.8 `prepare_batches` and `analyse_batch` (parallel via `Send`)
- If `len(relevant_postings) <= 200`: one batch. Otherwise chunk into batches of ~40-50 postings (keep within context window).
- `prepare_batches` is a conditional-edge function returning `[Send("analyse_batch", {"postings": chunk, "batch_id": i}) ...]`.
- `analyse_batch` (LLM, structured output): for **each posting**, extract a `PostingExtraction`:

```python
class PostingExtraction(BaseModel):
    posting_id: str
    is_relevant: bool                 # does it match the requested role?
    skills: list[str]                 # canonical names, e.g. "PostgreSQL" not "Postgres"
    seniority: str | None
    salary_min: float | None          # only if explicitly stated in the posting text/fields
    salary_max: float | None
    salary_period: Literal["hour","day","week","month","year"] | None
    salary_currency: str | None
```
- Results append to `batch_results` via a reducer. Use **retry with fallback model** if structured output fails validation (tenacity, 2 attempts, then fallback model, then skip the batch with a run note).

### 6.9 `merge_analysis` (pure Python, no LLM)
- Combine all `batch_results`, drop `is_relevant == False` postings, and compute the `MarketAnalysis`:
  - **Demand:** relevant count, % posted in last 7 / 14 / 30 days, top 5 employers by posting count.
  - **Compensation:** normalise (§7.1), then median, P25, P75, disclosure rate.
  - **Skills:** count each skill **once per posting**, merge variants (§7.2), return top 10 with counts and % of postings.
- Every aggregate stores the **posting IDs / counts** behind it.

### 6.10 `write_brief` (LLM, structured output → `MarketBrief`)
- Input: the **computed `MarketAnalysis`** plus the run notes. The LLM writes the narrative **only from these numbers** and must not invent figures.
- After generation, run a **validation pass in code**: confirm every number quoted in insights matches the analysis (or simply attach numbers from analysis into the model programmatically and let the LLM only write the text). Prefer the second approach: it is more reliable.
- Assign confidence tags **in code** (§7.5), not from the LLM.
- Compute the hiring outlook candidate from rules (§7.6), let the LLM write the one-line reason.
- Render Markdown from the Pydantic model (a plain Python template, not an LLM).

---

## 7. Key logic

### 7.1 Salary normalisation (`analytics/salary.py`)
- Annualise: hour × 2080, day × 260, week × 52, month × 12, year × 1. Document these constants.
- Postings with `salary_min`/`salary_max`: use the midpoint when both are present.
- **Adzuna `salary_is_predicted == "1"` means the number is an estimate, not an employer-disclosed salary.** Treat predicted salaries as **not disclosed**. Optionally report them separately, but never in the main median.
- Currency: use the Adzuna country's native currency (e.g., INR for `in`). Do **not** do FX conversion unless the user requests another currency; if they do, use a fixed documented rate and flag it as an assumption.
- Outlier handling: drop obviously broken values (e.g., annual salary < 1% or > 100× the median) and count them in run notes.
- Report: `disclosure_rate = n_with_salary / n_relevant`. If `n_with_salary < 5`, do not report a range as a finding. Say pay data is insufficient.

### 7.2 Skill canonicalisation (`analytics/skills.py`)
- A small alias dictionary (`postgres → PostgreSQL`, `js → JavaScript`, `power bi → Power BI`, etc.) applied after lowercasing and punctuation stripping.
- The LLM is instructed to output canonical names; the code still applies the alias map as a safety net.
- Use a `set()` per posting before counting, so a skill is counted once per posting.

### 7.3 Dedupe
- Primary key: Adzuna `id`.
- Secondary key: normalised `(title, company, location)` tuple, which catches the same job posted multiple times.
- Record `n_removed_duplicates` in run notes.

### 7.4 Relevance filter
- Cheap first pass in code: title must fuzzy-match one of the `title_variants` (token overlap), else mark as likely-irrelevant.
- Final decision comes from the LLM's `is_relevant` in the batch extraction. Only relevant postings feed the stats, and the count is reported as "postings analysed".
- For `check_enough`, use the code-based count (so routing doesn't need an LLM call).

### 7.5 Confidence thresholds (`analytics/confidence.py`)
Make these constants, and justify them in `DECISIONS.md`:

| Tag | Rule (default) |
|---|---|
| **High** | ≥ 30 supporting postings **and** consistent evidence (e.g., skill appears in ≥ 30% of postings, or salary disclosure ≥ 30% with n ≥ 15) |
| **Medium** | 10-29 supporting postings, **or** ≥ 30 but mixed/inconsistent evidence |
| **Low** | < 10 supporting postings |

Each insight carries `confidence`, `supporting_postings` (count), and a short `evidence` string.

### 7.6 Hiring outlook (rules first, LLM writes the reason)
Inputs available in the data: posting volume, share of recent postings, number of distinct employers, employer concentration, pay disclosure, and skill rarity. A simple documented heuristic is fine, for example:
- Many postings across many employers, mostly fresh → **Competitive** or **Hard to fill** (high demand).
- Few postings and a narrow, demanding skill profile → **Hard to fill** (scarce).
- Modest volume, broad skill requirements, no pressure signals → **Favourable**.

Be honest in the write-up: the job-ad data alone cannot measure candidate supply, so this is a proxy. State this in the brief's reason line when the evidence is thin.

---

## 8. Tool: Adzuna (`tools/adzuna.py`)

```python
@tool
def search_jobs(what: str, where: str, country: str = "in",
                page: int = 1, max_days_old: int = 30,
                results_per_page: int = 50) -> dict:
    """Search job postings via Adzuna. Returns a list of postings and the total count."""
```
- Endpoint: `https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`
- Params: `app_id`, `app_key`, `what`, `where`, `results_per_page` (max 50), `max_days_old`, `sort_by=date`, `content-type=application/json`.
- Relevant response fields: `id`, `title`, `company.display_name`, `location.display_name`, `description` (a truncated snippet), `salary_min`, `salary_max`, `salary_is_predicted`, `created`, `contract_type`, `redirect_url`.
- Note: the description is a **snippet**, not the full posting. State this as a known limitation (skills extraction is based on partial text).
- Timeout 15s. Use tenacity to retry (3 tries, exponential backoff) on timeouts, 429, and 5xx. On final failure, **return a structured error object** (`{"error": "...", "postings": []}`) rather than raising, so the graph continues.
- Validate the country code against the Adzuna supported list; if unsupported, return a clear error and record it in run notes.
- Return a trimmed posting dict (only the fields above) to save tokens.

---

## 9. Output schemas (`schemas.py`)

```python
class Insight(BaseModel):
    finding: str
    confidence: Literal["High", "Medium", "Low"]
    supporting_postings: int
    evidence: str                        # how the number was derived

class SalaryBand(BaseModel):
    currency: str
    period: Literal["year"]
    median: float | None
    p25: float | None
    p75: float | None
    disclosure_rate: float               # 0-1
    n_with_salary: int

class Recommendations(BaseModel):
    suggested_title: str
    salary_band: SalaryBand | None
    top_skills: list[str]                # 5-8 skills to lead the JD with

class HiringOutlook(BaseModel):
    rating: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str                          # one line

class RunNotes(BaseModel):
    questions_asked: list[str]
    answers_given: dict[str, str]
    postings_fetched: int
    postings_after_dedupe: int
    postings_analysed: int
    broadening_steps: list[str]
    assumptions: list[str]
    failures: list[str]

class MarketBrief(BaseModel):
    summary: str                         # 2-3 sentences
    insights: list[Insight]
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
```

Rule: **numbers in the brief are injected from `MarketAnalysis`**, and the LLM writes the prose only.

---

## 10. Prompts (`prompts.py`)

Keep every prompt as a named constant. Each prompt must:
- State the role, the exact task, and the output schema expectations.
- Say "use only the provided data; if unknown, return null; do not guess".
- For extraction: say "report salary only if explicitly stated; do not estimate".
- For skills: "return canonical technology/skill names; no soft-skill fluff unless it is in the posting; max 15 skills per posting".
- For the brief: "use only the numbers provided in the analysis JSON. Do not compute or invent numbers."

---

## 11. Edge-case handling checklist

| Case | Expected behaviour |
|---|---|
| > 200 postings | Batch + parallel `Send`, merge in Python |
| Very few postings (niche/small town) | Up to 2 broadenings, then continue; brief says so; confidence tags go Low |
| Zero postings | Produce a minimal brief: "insufficient data", outlook with reason "insufficient evidence", and no fabricated numbers. Must not crash. |
| Vague request | Clarify pause |
| Vague answer | One more round at most, then documented default assumption |
| No salary data | Disclosure 0%; the compensation insight says "pay data not available"; no salary band recommended |
| Mixed hourly/annual | Annualise with documented constants |
| Adzuna 429/timeout/5xx | Retry with backoff, then continue with partial data and a run note |
| Unsupported country | Clear note + ask the user or fall back |
| Malformed LLM output | Retry → fallback model → skip batch with a run note |
| Missing API keys | Fail fast at startup with a clear message (the only acceptable "hard" failure) |

---

## 12. Compile and run

```python
from langgraph.checkpoint.memory import MemorySaver
graph = builder.compile(checkpointer=MemorySaver())  # + store=InMemoryStore() for the bonus

config = {"configurable": {"thread_id": "run-001"}}
result = graph.invoke({"request": req, ...}, config)

if "__interrupt__" in result:
    payload = result["__interrupt__"][0].value   # show questions to the user
    result = graph.invoke(Command(resume=user_answers), config)   # SAME thread_id
```

**CLI (`cli.py`):** prompt for role/location (or accept args), run the graph, and while the result contains `__interrupt__`, print the questions, read answers from stdin, and resume. Finally, write `brief.json` and `brief.md` to an output folder and print the Markdown.

---

## 13. Build phases (follow this order)

### Phase 1: Skeleton end to end (Day 1)
- Project setup, `config.py`, `.env.example`, `.gitignore`.
- `state.py`, `graph.py` with stub nodes, `MemorySaver`.
- `check_clarity` + `ask_user` with a real `interrupt()` and resume in the CLI.
- `search_jobs` tool: one real Adzuna fetch.
- **Acceptance:** "Engineer, Texas" pauses and resumes correctly on the same thread; "Data Analyst, Bangalore" skips the pause; a real posting count prints.

### Phase 2: Fetch loop (Day 1-2)
- `plan_search`, `fetch_postings` (tool calling), dedupe, relevance pre-filter.
- `check_enough` conditional edge + `broaden_search` (max 2).
- **Acceptance:** a niche query triggers exactly ≤ 2 broadenings, then proceeds; `retry_count` visible in the state.

### Phase 3: Analysis (Day 2)
- Batching, `analyse_batch` extraction, `merge_analysis` in Python (salary, skills, demand).
- Unit tests for `salary.py`, `skills.py`, `confidence.py`.
- **Acceptance:** tests pass; a > 200 posting run is batched (simulate with fixtures) and merged.

### Phase 4: Brief (Day 2)
- Pydantic schemas, `write_brief`, confidence tags, outlook, Markdown renderer, JSON output.
- Retry + fallback model for malformed output.
- **Acceptance:** `brief.json` validates against `MarketBrief`; every number in `brief.md` exists in `MarketAnalysis`.

### Phase 5: Robustness (Day 3)
- Walk through the §11 checklist; add tests for routing functions and failure paths (mock the HTTP layer).
- **Acceptance:** killing the network or using a bad key produces a graceful brief or a clear error, never a stack trace mid-run.

### Phase 6: Deliverables (Day 3)
- `README.md`: what it does, architecture diagram (the §4 flow), setup, `.env`, how to run, how the pause/resume works, known limitations.
- `samples/clear_data_analyst_bangalore/` and `samples/ambiguous_engineer_texas/`, each with `brief.json`, `brief.md`, and `questions.md` (the questions asked + answers given).
- `WRITEUP.md` (1 page): Architecture, Human-in-the-loop, Failure modes (honest), What's next. Draw from `DECISIONS.md`.
- **Acceptance:** a fresh clone, `pip install`, `.env` filled → the CLI works. No secrets in `git log`.

### Phase 7: Extras (only if Phases 1-6 are solid)
In this order: (1) Streamlit UI handling the pause, (2) `approve_plan` second interrupt, (3) deployment (Streamlit Community Cloud), (4) long-term memory with `InMemoryStore` for the preferred currency.

---

## 13A. Checkpoints (verification gates)

A checkpoint is a **gate**: do not continue until every item passes. At each checkpoint the coding agent must:

1. Run the listed verification (tests, a command, or a manual run).
2. Write a short report to `CHECKPOINTS.md` (what ran, what passed, what failed, what was assumed).
3. Commit, then tag: `git tag cp-<number>`.
4. **STOP and show the report to the owner** at every checkpoint marked 🛑 and wait for a go-ahead before continuing. The owner must understand each of these parts, because they will explain them live.

| # | Checkpoint | Verify | Pass criteria | Phase |
|---|---|---|---|---|
| CP0 🛑 | **Setup sane** | `pip install -r requirements.txt`; app starts with `.env` filled; start with the keys missing | Missing keys give a clear one-line error, not a stack trace. `.env` is git-ignored. `.env.example` exists. | 1 |
| CP1 | **Graph compiles** | Compile the graph; print the Mermaid diagram via `graph.get_graph().draw_mermaid()` | All nodes and both conditional edges appear. State schema has a comment per field. | 1 |
| CP2 🛑 | **Pause and resume work** | Run "Engineer, Texas" in the CLI; answer the questions; confirm resume | Run stops at `interrupt()`, payload holds 1-3 questions, `Command(resume=...)` continues on the **same `thread_id`**, answers appear in state and in `run_notes`. A different `thread_id` does not resume the run. | 1 |
| CP3 | **Clear request skips pause** | Run "Data Analyst, Bangalore" | No `__interrupt__` in the result; flows straight to planning. | 1 |
| CP4 | **Tool call is real** | Run `search_jobs` once with live keys, and once against a fixture | Returns trimmed postings with `id`, `title`, `company`, `salary_*`, `created`. The model (not hard-coded code) chose the tool arguments. | 1-2 |
| CP5 🛑 | **Routing proven by tests** | `pytest tests/test_routing.py` | `route_after_clarity` and `route_after_fetch` tested for: clear, unclear, enough, too few with retries left, too few with retries exhausted. `retry_count` never exceeds 2. | 2 |
| CP6 | **Fetch loop behaves** | Run a niche query (e.g. a rare role in a small town) | At most 2 broadenings, each logged in `run_notes` with what changed; the run then continues with what it has. | 2 |
| CP7 | **Dedupe and relevance** | Unit tests on fixtures with duplicate IDs and near-duplicate title/company/location | Duplicates removed, count recorded; irrelevant titles flagged. | 2 |
| CP8 🛑 | **Stats are right** | `pytest tests/test_salary.py tests/test_skills.py tests/test_confidence.py` | Hourly/monthly/yearly mix annualises correctly; predicted salaries excluded; outliers dropped and counted; "Postgres" and "PostgreSQL" merge; a skill is counted once per posting; each confidence boundary (9/10, 29/30) behaves as documented. Hand-check one median against a calculator. | 3 |
| CP9 | **Batching works** | Feed 450 fixture postings | Split into batches of the configured size, run in parallel via `Send`, merged into one analysis, total relevant count equals the sum of batches. A single batch failure does not kill the run. | 3 |
| CP10 | **Structured output holds** | Force a malformed LLM response (mock) | Retry, then fallback model, then skip with a run note. No free-text JSON parsing anywhere. | 4 |
| CP11 🛑 | **Numbers trace back** | Script that extracts every number from `brief.md` and checks it exists in `MarketAnalysis` | Zero untraceable numbers. Every insight has a confidence tag and a supporting-postings count. Exactly one hiring outlook. `brief.json` validates against `MarketBrief`. | 4 |
| CP12 | **Edge cases** | Walk the §11 table with mocks (zero postings, no salary data, 429, timeout, vague answer, unsupported country) | Each row gives its expected behaviour and a run note. No unhandled exception reaches the user. | 5 |
| CP13 | **Zero-postings brief** | Mock an empty API response | A minimal "insufficient data" brief with no invented numbers and Low confidence throughout. | 5 |
| CP14 🛑 | **Sample runs captured** | Generate both samples with live keys | `samples/` has `brief.json`, `brief.md` and `questions.md` for both runs. The ambiguous run shows real questions and answers. | 6 |
| CP15 🛑 | **Secrets and hygiene scan** | `git log -p \| grep -iE "api[_-]?key\|secret\|app_id"`; `git ls-files \| grep -iE "\.env$\|\.pdf$"` | No keys in history, no `.env`, no assessment PDF tracked. If a secret was ever committed, rotate the key and clean the history. | 6 |
| CP16 🛑 | **Fresh-clone test** | Clone into a new folder, create a new venv, follow only the README | Runs end to end without any undocumented step. Fix the README until it does. | 6 |
| CP17 | **Write-up honest** | Review `WRITEUP.md` against the real behaviour | One page. Failure modes section lists real, observed weaknesses (not generic ones). Matches `DECISIONS.md`. | 6 |
| CP18 🛑 | **Explain-it review** | The agent produces a "walkthrough sheet" in `WALKTHROUGH.md` | Covers: each state field, each node and why it exists, where the pause happens and why it is in its own node, how the thread ID ties pause to resume, why numbers are computed in Python, how thresholds were chosen, top 5 weaknesses. The owner can answer these without reading the code. | 6 |
| CP19 | **Extras gate** | Only after CP0-CP18 pass | Each extra (UI, plan approval, deploy, memory) gets its own mini-checkpoint: it works, it is tested, and it does not break the core. | 7 |

### Rollback rule
If a checkpoint fails and cannot be fixed within a reasonable effort, **revert to the last passing tag** (`git checkout cp-<n>`), record the failure in `DECISIONS.md`, and pick a simpler approach rather than stacking workarounds.

### Live-interview rehearsal checkpoint (final, owner-run)
Before submitting, the owner runs the agent on **three roles they have never tested** (one clear, one ambiguous, one niche) and confirms: pause triggers only when it should, no crash, brief is sensible, and they can explain every step shown in the console or UI. Any crash found here is fixed and re-tagged.

---

## 14. Known limitations to document honestly

- Adzuna returns **description snippets**, not full job text, so skills are underreported.
- Adzuna salary data is sparse and often predicted; the disclosure rate is usually low.
- Job-ad data measures **demand**, not candidate **supply**, so the hiring outlook is a proxy.
- Adzuna's coverage and de-duplication differ by country; counts are not exact market totals.
- `MemorySaver` is in-memory, so paused runs are lost on process restart (use `SqliteSaver` / Postgres saver in production).
- LLM extraction can mis-tag skills; the alias map covers only common variants.

---

## 15. Definition of done

- [x] `StateGraph` with a typed state you can explain field by field (`src/scout/state.py`, `src/scout/graph.py`)
- [x] `interrupt()` + `Command(resume=...)` + `MemorySaver`, resumed on the same `thread_id` (`ask_user` + `cli.py`)
- [x] Two conditional edges: clarify-or-skip and enough-or-broaden (max 2) (`route_after_clarity`, `route_after_fetch`, `tests/test_routing.py`)
- [x] `@tool` Adzuna function bound to the model (`src/scout/tools/adzuna.py`, `src/scout/nodes/fetch.py`)
- [x] Pydantic structured output for the brief (no free-text parsing) (`src/scout/nodes/brief.py`, `src/scout/schemas.py`)
- [x] All stats computed in Python and traceable to postings (`src/scout/analytics/`, `merge_analysis`)
- [x] Confidence tags with documented thresholds (`src/scout/analytics/confidence.py`, `DECISIONS.md`)
- [x] JSON + Markdown brief with summary, insights, recommendations, outlook, run notes (`write_brief`, `render_markdown`, `cli.py`)
- [x] Edge cases from §11 handled without crashing (`tests/test_phase5_edge_cases.py`)
- [x] Two sample runs in `samples/` (`samples/clear_data_analyst_bangalore/`, `samples/ambiguous_engineer_texas/`)
- [x] README, `.env.example`, `WRITEUP.md`, no secrets, assessment PDF not committed
- [x] Meaningful commit history (one commit per phase or sub-feature)
- [x] All checkpoints CP0-CP18 passed, logged in `CHECKPOINTS.md`, and tagged in git *(CP0–CP18 complete)*
- [x] `WALKTHROUGH.md` written and the owner can explain every item in it (`WALKTHROUGH.md`)
- [ ] Final live-interview rehearsal on three unseen roles completed

---

## 16. Instructions to the coding agent

1. Work phase by phase. Do not start extras until the core passes its acceptance checks. **Follow the checkpoints in §13A: log each in `CHECKPOINTS.md`, tag it in git, and stop for owner review at every 🛑.**
2. Keep functions small and typed. Add a brief docstring or comment on *why* for every node and routing function.
3. Do not call the LLM for anything that can be computed in Python.
4. Never print or log API keys. Never write secrets to files tracked by git.
5. Write tests for pure logic (salary, skills, confidence, routing). Mock all network and LLM calls in tests.
6. After each phase, summarise what was built, what was decided (append to `DECISIONS.md`), and what is next.
7. If a requirement here conflicts with a library's current API, follow the library's current docs, keep the same behaviour, and note the change in `DECISIONS.md`.
