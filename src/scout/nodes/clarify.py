"""Clarification nodes: check_clarity, ask_user (HITL interrupt), and apply_answers."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt

from scout.config import MAX_CLARIFY_ROUNDS, get_llm
from scout.prompts import APPLY_ANSWERS_PROMPT, CLARITY_CHECK_PROMPT
from scout.schemas import ClarifiedRequest, ClarityCheck
from scout.state import HiringRequest, ScoutState


def _format_answers(questions: list[str], raw_answers: dict | list | str) -> dict[str, str]:
    """Normalise resume payload into a question -> answer dict."""
    if isinstance(raw_answers, dict):
        return {str(k): str(v) for k, v in raw_answers.items()}
    if isinstance(raw_answers, list):
        return {
            q: str(raw_answers[i]) if i < len(raw_answers) else ""
            for i, q in enumerate(questions)
        }
    if questions:
        return {questions[0]: str(raw_answers)}
    return {"answer": str(raw_answers)}


def check_clarity(state: ScoutState) -> dict:
    """Decide if the request is specific enough to search, capping at MAX_CLARIFY_ROUNDS."""
    rounds = state.get("clarify_rounds", 0)
    if rounds >= MAX_CLARIFY_ROUNDS:
        req = state["request"]
        assumed: list[str] = []
        if not req.seniority:
            assumed.append("Assumption: Included all experience levels (no seniority filter applied).")
        if req.work_mode == "any":
            assumed.append("Assumption: Included all work modes (remote, hybrid, and onsite).")
        if not assumed:
            assumed.append(f"Assumption: Proceeded with role='{req.role}' and location='{req.location}'.")
        return {
            "needs_clarification": False,
            "clarifying_questions": [],
            "run_notes": assumed,
        }

    req = state["request"]
    answers = state.get("answers") or {}
    user_content = (
        f"Request: role='{req.role}', location='{req.location}', "
        f"seniority={req.seniority}, work_mode='{req.work_mode}', "
        f"country_code={req.country_code}\n"
        f"Prior answers: {answers}"
    )

    try:
        llm = get_llm().with_structured_output(ClarityCheck)
        result: ClarityCheck = llm.invoke(
            [SystemMessage(content=CLARITY_CHECK_PROMPT), HumanMessage(content=user_content)]
        )
    except Exception as exc:
        # Degrade gracefully: proceed without clarification and record failure in run_notes
        return {
            "needs_clarification": False,
            "clarifying_questions": [],
            "run_notes": [f"check_clarity LLM failed ({exc}); proceeding without clarification."],
        }

    if result.is_clear or not result.questions:
        return {
            "needs_clarification": False,
            "clarifying_questions": [],
            "run_notes": [f"Clarity check passed: {'; '.join(result.reasons) or 'clear'}"],
        }

    return {
        "needs_clarification": True,
        "clarifying_questions": result.questions[:3],
        "run_notes": [f"Clarification needed: {'; '.join(result.reasons)}"],
    }


def ask_user(state: ScoutState) -> dict:
    """Pause the graph to collect clarifying answers from the user via interrupt().

    Kept in its own node with no side effects before interrupt() because LangGraph
    re-executes the node from the top upon resume.
    """
    questions = state.get("clarifying_questions", [])
    raw_answers = interrupt({"type": "clarification", "questions": questions})
    answers = _format_answers(questions, raw_answers)
    return {
        "answers": answers,
        "clarify_rounds": state.get("clarify_rounds", 0) + 1,
        "run_notes": [f"Asked: {questions} | Answered: {answers}"],
    }


def apply_answers(state: ScoutState) -> dict:
    """Merge user clarification answers into an updated HiringRequest."""
    req = state["request"]
    answers = state.get("answers") or {}

    user_content = (
        f"Original request: {req.model_dump_json()}\n"
        f"User answers: {answers}"
    )

    try:
        llm = get_llm().with_structured_output(ClarifiedRequest)
        updated: ClarifiedRequest = llm.invoke(
            [SystemMessage(content=APPLY_ANSWERS_PROMPT), HumanMessage(content=user_content)]
        )
    except Exception as exc:
        return {
            "request": req,
            "run_notes": [f"apply_answers LLM failed ({exc}); keeping original request."],
        }

    new_req = HiringRequest(
        role=updated.role,
        location=updated.location,
        seniority=updated.seniority,
        work_mode=updated.work_mode,
        currency=updated.currency or req.currency,
        country_code=updated.country_code or req.country_code,
    )

    notes = [f"Applied answers -> role='{new_req.role}', location='{new_req.location}'"]
    for assumption in updated.assumptions:
        notes.append(f"Assumption: {assumption}")

    return {
        "request": new_req,
        "run_notes": notes,
    }
