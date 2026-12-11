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
