"""LangGraph StateGraph assembly and conditional routing for Talent Market Scout."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Send

from scout.config import BATCH_SIZE, LARGE_RESULT_THRESHOLD, MAX_RETRIES, MIN_POSTINGS
from scout.nodes.analyse import analyse_batch, merge_analysis
from scout.nodes.brief import write_brief
from scout.nodes.clarify import apply_answers, ask_user, check_clarity
from scout.nodes.fetch import broaden_search, fetch_postings
from scout.nodes.intake import intake
from scout.nodes.plan import approve_plan, plan_search
from scout.state import ScoutState


def route_after_clarity(state: ScoutState) -> str:
    """Pause for user clarification if needed; otherwise proceed to search planning."""
    if state.get("needs_clarification"):
        return "ask_user"
    return "plan_search"


def route_after_fetch(state: ScoutState) -> str:
    """Broaden the search if too few relevant postings were found and retries remain."""
    relevant = state.get("relevant_postings") or []
    retries = state.get("retry_count", 0)
    if len(relevant) < MIN_POSTINGS and retries < MAX_RETRIES:
        return "broaden_search"
    return "prepare_batches"


def prepare_batches(state: ScoutState) -> list[Send]:
    """Fan out relevant postings into parallel analyse_batch workers via Send."""
    postings = state.get("relevant_postings") or []
    role = state["request"].role
    if not postings:
        return [Send("analyse_batch", {"postings": [], "batch_id": 0, "role": role})]

    if len(postings) <= LARGE_RESULT_THRESHOLD:
        return [Send("analyse_batch", {"postings": postings, "batch_id": 0, "role": role})]

    sends: list[Send] = []
    for batch_id, idx in enumerate(range(0, len(postings), BATCH_SIZE)):
        chunk = postings[idx : idx + BATCH_SIZE]
        sends.append(Send("analyse_batch", {"postings": chunk, "batch_id": batch_id, "role": role}))
    return sends


def route_fetch_or_fanout(state: ScoutState) -> str | list[Send]:
    """Graph edge helper: either broaden_search or fan out batches via Send."""
    if route_after_fetch(state) == "broaden_search":
        return "broaden_search"
    return prepare_batches(state)


def build_graph() -> StateGraph:
    """Construct the Talent Market Scout StateGraph without compiling."""
    builder = StateGraph(ScoutState)

    builder.add_node("intake", intake)
    builder.add_node("check_clarity", check_clarity)
    builder.add_node("ask_user", ask_user)
    builder.add_node("apply_answers", apply_answers)
    builder.add_node("plan_search", plan_search)
    builder.add_node("approve_plan", approve_plan)
    builder.add_node("fetch_postings", fetch_postings)
    builder.add_node("broaden_search", broaden_search)
    builder.add_node("analyse_batch", analyse_batch)
    builder.add_node("merge_analysis", merge_analysis)
    builder.add_node("write_brief", write_brief)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "check_clarity")
    builder.add_conditional_edges(
        "check_clarity",
        route_after_clarity,
        {"ask_user": "ask_user", "plan_search": "plan_search"},
    )
    builder.add_edge("ask_user", "apply_answers")
    builder.add_edge("apply_answers", "check_clarity")

    builder.add_edge("plan_search", "approve_plan")
    builder.add_edge("approve_plan", "fetch_postings")
    builder.add_conditional_edges(
        "fetch_postings",
        route_fetch_or_fanout,
        ["broaden_search", "analyse_batch"],
    )
    builder.add_edge("broaden_search", "fetch_postings")
    builder.add_edge("analyse_batch", "merge_analysis")
    builder.add_edge("merge_analysis", "write_brief")
    builder.add_edge("write_brief", END)

    return builder


def compile_graph(checkpointer=None, store=None):
    """Compile the StateGraph with MemorySaver and InMemoryStore by default."""
    saver = checkpointer if checkpointer is not None else MemorySaver()
    mem_store = store if store is not None else InMemoryStore()
    return build_graph().compile(checkpointer=saver, store=mem_store)
