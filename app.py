"""Streamlit UI for Talent Market Scout with HITL clarification & plan approval."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

# Ensure src/ is importable on platforms like Streamlit Community Cloud
_SRC_DIR = str(Path(__file__).resolve().parent / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

import streamlit as st
from langgraph.types import Command

from scout.cli import initial_state
from scout.config import ConfigError, load_settings
from scout.graph import compile_graph
from scout.nodes.brief import render_markdown
from scout.state import HiringRequest

st.set_page_config(page_title="Talent Market Scout", page_icon="🧭", layout="wide")
st.title("🧭 Talent Market Scout")
st.caption("Human-in-the-loop LangGraph agent backed by real Adzuna job postings")

try:
    settings = load_settings()
except ConfigError as exc:
    st.error(f"Configuration error: {exc}")
    st.stop()

if "graph" not in st.session_state:
    st.session_state.graph = compile_graph()
if "thread_id" not in st.session_state:
    st.session_state.thread_id = None
if "result" not in st.session_state:
    st.session_state.result = None

with st.sidebar:
    st.header("Hiring Request")
    role = st.text_input("Role", placeholder="e.g. Data Analyst or Engineer")
    location = st.text_input("Location", placeholder="e.g. Bangalore or Texas")
    seniority = st.text_input("Seniority (optional)", placeholder="e.g. Senior")
    work_mode = st.selectbox("Work Mode", ["any", "remote", "hybrid", "onsite"])
    currency = st.text_input("Preferred Currency (optional)", placeholder="e.g. USD, INR")
    approve_plan = st.checkbox("Require Search Plan Approval", value=False)
    user_id = st.text_input("User ID (for currency memory)", value="default")

    if st.button("Run Scout", type="primary", use_container_width=True):
        if not role.strip() or not location.strip():
            st.warning("Please enter both a role and a location.")
        else:
            thread_id = f"ui-{uuid.uuid4().hex[:8]}"
            st.session_state.thread_id = thread_id
            config = {"configurable": {"thread_id": thread_id, "user_id": user_id or "default"}}
            req = HiringRequest(
                role=role.strip(),
                location=location.strip(),
                seniority=seniority.strip() or None,
                work_mode=work_mode,
                currency=currency.strip().upper() or None,
            )
            with st.spinner("Scouting talent market..."):
                st.session_state.result = st.session_state.graph.invoke(
                    initial_state(req, require_plan_approval=approve_plan), config
                )

result = st.session_state.result
thread_id = st.session_state.thread_id

if result is None:
    st.info("Enter a role and location in the sidebar and click **Run Scout**.")
    st.stop()

config = {"configurable": {"thread_id": thread_id, "user_id": user_id or "default"}}

if "__interrupt__" in result:
    payload = result["__interrupt__"][0].value
    interrupt_type = payload.get("type") if isinstance(payload, dict) else "clarification"

    if interrupt_type == "plan_approval":
        st.subheader("📋 Approve or Edit Search Plan")
        plan = payload.get("plan", {})
        with st.form("plan_approval_form"):
            variants_str = st.text_input(
                "Title Variants (comma-separated)",
                value=", ".join(plan.get("title_variants", [])),
            )
            loc_str = st.text_input("Location", value=plan.get("location", ""))
            days_val = st.number_input(
                "Max Days Old", min_value=1, max_value=90, value=int(plan.get("max_days_old", 30))
            )
            submitted = st.form_submit_button("Approve & Fetch Postings", type="primary")
            if submitted:
                with st.spinner("Fetching and analysing postings..."):
                    st.session_state.result = st.session_state.graph.invoke(
                        Command(
                            resume={
                                "title_variants": variants_str,
                                "location": loc_str,
                                "max_days_old": int(days_val),
                            }
                        ),
                        config,
                    )
                st.rerun()
    else:
        st.subheader("❓ Clarifying Questions")
        questions = payload.get("questions", []) if isinstance(payload, dict) else []
        with st.form("clarify_form"):
            answers: dict[str, str] = {}
            for idx, q in enumerate(questions):
                answers[q] = st.text_input(q, key=f"q_{thread_id}_{idx}")
            submitted = st.form_submit_button("Submit Answers", type="primary")
            if submitted:
                with st.spinner("Resuming scout..."):
                    st.session_state.result = st.session_state.graph.invoke(
                        Command(resume=answers), config
                    )
                st.rerun()
    st.stop()

brief = result.get("brief")
req = result.get("request")
if brief is not None:
    md_text = render_markdown(
        brief,
        role=req.role if req else "",
        location=req.location if req else "",
    )
    st.markdown(md_text)

    col1, col2 = st.columns(2)
    with col1:
        st.download_button(
            "Download brief.md",
            data=md_text,
            file_name="brief.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with col2:
        st.download_button(
            "Download brief.json",
            data=json.dumps(brief.model_dump(), indent=2),
            file_name="brief.json",
            mime="application/json",
            use_container_width=True,
        )

    with st.expander("Run Notes & Audit Trail"):
        for note in result.get("run_notes", []):
            st.write(f"- {note}")
