# Design Decisions Log

This file records design choices, trade-offs, and assumptions made during the build.

## Phase 1: Setup & Skeleton
- **Blueprint file**: Stored the build specification in `BLUEPRINT.md` at the repository root.
- **Package layout**: Used `src/scout/` with `pyproject.toml` (`pythonpath = ["src"]` for pytest) and `requirements.txt` so both `pip install -r requirements.txt` and `pip install -e .` work out of the box.
- **Provider flexibility**: Defaulted `LLM_PROVIDER=anthropic` and `LLM_MODEL=claude-sonnet-4-5` per spec. The model factory in `src/scout/config.py` lazily imports `langchain_anthropic`, `langchain_openai`, or `langchain_google_genai` based on `LLM_PROVIDER`, so only the configured provider package needs to be installed.
- **Fail-fast key validation**: `validate_config()` raises a custom `ConfigError` with a single-line actionable message when required keys (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and the active provider's API key) are missing, and `cli.py` catches it cleanly without printing a traceback.
