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
