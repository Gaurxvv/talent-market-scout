"""CLI entrypoint for Talent Market Scout with HITL interrupt/resume loop."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

from langgraph.types import Command

from scout.config import ConfigError, load_settings
from scout.graph import compile_graph
from scout.nodes.brief import render_markdown
from scout.state import HiringRequest


def initial_state(request: HiringRequest, require_plan_approval: bool = False) -> dict:
    """Build the initial ScoutState dictionary for a new graph run."""
    return {
        "request": request,
        "needs_clarification": False,
        "clarifying_questions": [],
        "answers": {},
        "clarify_rounds": 0,
        "search_plan": None,
        "require_plan_approval": require_plan_approval,
        "raw_postings": [],
        "relevant_postings": [],
        "retry_count": 0,
        "batch_results": [],
        "analysis": None,
        "brief": None,
        "run_notes": [],
    }


def run_cli(
    role: str | None = None,
    location: str | None = None,
    out_dir: str = "output",
    approve_plan: bool = False,
) -> int:
    """Run the Talent Market Scout graph interactively in the terminal."""
    try:
        load_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    if not role:
        role = input("Role (e.g. Data Analyst): ").strip()
    if not location:
        location = input("Location (e.g. Bangalore): ").strip()

    if not role or not location:
        print("Error: both role and location are required.", file=sys.stderr)
        return 1

    graph = compile_graph()
    thread_id = f"run-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": thread_id}}

    result = graph.invoke(
        initial_state(HiringRequest(role=role, location=location), require_plan_approval=approve_plan),
        config,
    )

    while "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        if isinstance(payload, dict) and payload.get("type") == "plan_approval":
            plan = payload.get("plan", {})
            print("\nProposed Search Plan:")
            print(f"  Title variants: {', '.join(plan.get('title_variants', []))}")
            print(f"  Location: {plan.get('location')} ({plan.get('country_code')})")
            print(f"  Max days old: {plan.get('max_days_old')}")
            edit_variants = input("  Override title variants (comma-separated, or Enter to approve): ").strip()
            resume_val = {"title_variants": edit_variants} if edit_variants else "approve"
            result = graph.invoke(Command(resume=resume_val), config)
            continue

        questions = payload.get("questions", []) if isinstance(payload, dict) else []
        print("\nClarifying questions:")
        answers: dict[str, str] = {}
        for idx, question in enumerate(questions, start=1):
            print(f"  {idx}. {question}")
            answers[question] = input("  > ").strip()
        result = graph.invoke(Command(resume=answers), config)

    brief = result.get("brief")
    if brief is None:
        print("No brief produced.", file=sys.stderr)
        return 1

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "brief.json").write_text(
        json.dumps(brief.model_dump(), indent=2), encoding="utf-8"
    )
    final_req = result.get("request")
    md_text = render_markdown(
        brief,
        role=final_req.role if final_req else role,
        location=final_req.location if final_req else location,
    )
    (out_path / "brief.md").write_text(md_text, encoding="utf-8")
    print(f"\nThread: {thread_id}")
    print(md_text)
    return 0


def main() -> int:
    """Parse CLI arguments and run Talent Market Scout."""
    parser = argparse.ArgumentParser(description="Talent Market Scout Agent")
    parser.add_argument("--role", help="Target role (e.g. 'Data Analyst')")
    parser.add_argument("--location", help="Target location (e.g. 'Bangalore')")
    parser.add_argument("--out-dir", default="output", help="Directory for brief output")
    parser.add_argument(
        "--approve-plan",
        action="store_true",
        help="Pause after plan_search to approve or edit the search plan",
    )
    args = parser.parse_args()
    return run_cli(
        role=args.role,
        location=args.location,
        out_dir=args.out_dir,
        approve_plan=args.approve_plan,
    )


if __name__ == "__main__":
    raise SystemExit(main())
