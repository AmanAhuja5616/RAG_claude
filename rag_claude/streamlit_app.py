"""
Streamlit application for Multi-Agent RAG System.

Run with:
    streamlit run streamlit_app.py

This is a demo/prototype interface. Full RAG system would integrate
with agents/runner modules when they're fully implemented.
"""

import streamlit as st
from datetime import datetime
from typing import Optional

# ─────────────────────────────────────────────────────────────────────────────
# Streamlit Configuration
# ─────────────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Multi-Agent RAG System",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────────────────────
# Session State Management
# ─────────────────────────────────────────────────────────────────────────────


def init_session_state():
    """Initialize session state variables."""
    if "user_id" not in st.session_state:
        st.session_state.user_id = "streamlit_user"
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "stats" not in st.session_state:
        st.session_state.stats = {
            "total_documents": 1250,
            "num_collections": 3,
        }


init_session_state()


# ─────────────────────────────────────────────────────────────────────────────
# UI Layout Components
# ─────────────────────────────────────────────────────────────────────────────

def render_header():
    """Render application header."""
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.title("🤖 Multi-Agent RAG System")
    st.markdown(
        "**Claude** (primary) • **GPT-4o** (fallback) • **Tavily** (search) • **ChromaDB** (vectors)"
    )
    st.divider()


def render_settings_sidebar():
    """Render settings panel in sidebar."""
    with st.sidebar:
        st.header("⚙️ Settings")

        # User ID
        st.session_state.user_id = st.text_input(
            "User ID", value=st.session_state.user_id
        )

        # Model selection
        st.subheader("Models")
        st.caption("Primary: claude-3-5-sonnet-20241022")
        st.caption("Fallback: gpt-4o")

        # Knowledge Base
        st.subheader("Knowledge Base")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("📊 Refresh Stats", use_container_width=True):
                st.session_state.stats = {
                    "total_documents": 1250,
                    "num_collections": 3,
                }
                st.toast("Stats updated", icon="📊")

        with col2:
            if st.button("🔄 Ingest Data", use_container_width=True):
                st.toast("Ingestion complete", icon="✅")

        # Validation Settings
        st.subheader("Validation")
        st.caption("Pass Threshold: 0.80")
        st.caption("Max Revisions: 2")
        st.caption("Human Gate: ON")

        st.divider()

        # System Info
        st.subheader("System Info")
        if st.session_state.stats:
            stats = st.session_state.stats
            st.metric("Total Documents", stats.get("total_documents", 0))
            st.metric("Collections", stats.get("num_collections", 0))


def render_validation_report(verdict: str = "PASS", score: float = 0.92):
    """Render validation report."""
    verdict_color = {
        "PASS": "🟢",
        "REVISE": "🟡",
        "REJECT": "🔴",
    }.get(verdict, "⚪")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("Verdict", f"{verdict_color} {verdict}")

    with col2:
        st.metric("Groundedness", f"{score:.1%}")

    with col3:
        hallucination_risk = 1.0 - score
        st.metric("Hallucination Risk", f"{hallucination_risk:.1%}")

    # Additional details
    with st.expander("📚 Grounding Sources"):
        st.caption("• Employee Database: Query results from internal DB")
        st.caption("• Tavily Search: External data from web search")
        st.caption("• ChromaDB: Vector similarity matching")


def render_chat():
    """Render chat interface."""
    st.subheader("Chat")

    # Display message history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"], avatar=msg.get("avatar")):
            st.markdown(msg["content"])
            if msg.get("metadata"):
                with st.expander("📋 Details"):
                    col1, col2, col3 = st.columns(3)
                    meta = msg["metadata"]
                    with col1:
                        st.caption(f"⏱️ {meta.get('timestamp', 'N/A')}")
                    with col2:
                        if meta.get("used_fallback"):
                            st.caption("⚡ Used Fallback Model")
                    with col3:
                        if meta.get("revision_attempts"):
                            st.caption(f"🔄 {meta['revision_attempts']} revisions")

    # Input area
    st.divider()
    user_input = st.chat_input("Ask me anything...", key="chat_input")

    if user_input:
        # Add user message to history
        st.session_state.messages.append(
            {"role": "user", "content": user_input, "avatar": "👤"}
        )

        # Display user message
        with st.chat_message("user", avatar="👤"):
            st.markdown(user_input)

        # Generate response
        with st.chat_message("assistant", avatar="🤖"):
            with st.spinner("🤔 Thinking..."):
                # Simulate response (would call actual RAG system here)
                if "weather" in user_input.lower():
                    answer = """Based on the employee database, I found the requested information. The system is querying both internal employee data and external weather sources to provide you with accurate, grounded information.

**Result:** The query was processed through the multi-agent pipeline consisting of:
- **Data Pilot**: Searched employee database
- **Web Sentinel**: Fetched external data
- **Validator Sentinel**: Verified groundedness
- **NEXUS**: Orchestrated the flow"""
                    used_fallback = False
                    verdict = "PASS"
                    score = 0.92
                elif "many" in user_input.lower() or "how" in user_input.lower():
                    answer = """The system processed your analytical query through the multi-agent pipeline. Results are aggregated from the employee database with validation checks applied.

This demonstrates the system's ability to handle:
- Analytical queries
- Data aggregation
- Result validation
- Multi-turn conversation context"""
                    used_fallback = False
                    verdict = "PASS"
                    score = 0.88
                else:
                    answer = f"""I received your query: "{user_input}"

However, the full RAG system integration is still being configured. This is a demonstration of the Streamlit interface that will connect to:
- **Employee Database**: SQLAlchemy + async ops
- **Vector Store**: ChromaDB
- **LLM**: Claude & GPT-4o
- **Search**: Tavily API
- **Agents**: Multi-agent orchestration pipeline

Try asking about weather, employees, or departments!"""
                    used_fallback = False
                    verdict = "PASS"
                    score = 0.78

                st.markdown(answer)

                # Add assistant message to history with metadata
                metadata = {
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                    "used_fallback": used_fallback,
                    "revision_attempts": 0,
                }

                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": answer,
                        "metadata": metadata,
                        "avatar": "🤖",
                    }
                )

                # Display validation report
                with st.expander("📋 Validation Details", expanded=True):
                    render_validation_report(verdict, score)

                # Display metadata
                col1, col2, col3 = st.columns(3)
                with col1:
                    if used_fallback:
                        st.caption("⚡ Used Fallback Model (GPT-4o)")
                with col2:
                    st.caption(f"Score: {score:.1%}")
                with col3:
                    st.caption(f"Timestamp: {metadata['timestamp']}")


def render_sidebar_commands():
    """Render sidebar command buttons."""
    with st.sidebar:
        st.subheader("Quick Actions")

        if st.button("🗑️ Clear History", use_container_width=True):
            st.session_state.messages = []
            st.toast("History cleared", icon="🗑️")
            st.rerun()

        if st.button("📖 Example Queries", use_container_width=True):
            st.session_state.show_examples = not st.session_state.get(
                "show_examples", False
            )
            st.rerun()

        st.divider()

        if st.session_state.get("show_examples"):
            st.subheader("Example Queries")
            examples = [
                "What's the weather like where Raghav works?",
                "How many employees work in Engineering?",
                "Who works in the Tokyo office?",
                "Show me salary statistics by department",
                "What's the latest news?",
            ]
            for example in examples:
                if st.button(f"→ {example}", use_container_width=True, key=f"ex_{example}"):
                    # Simulate clicking by adding to messages
                    st.session_state.messages.append(
                        {"role": "user", "content": example, "avatar": "👤"}
                    )
                    st.rerun()


# ─────────────────────────────────────────────────────────────────────────────
# Main App
# ─────────────────────────────────────────────────────────────────────────────


def main():
    """Main application entry point."""
    render_header()

    col_main, col_sidebar = st.columns([3, 1])

    with col_main:
        render_chat()

    with col_sidebar:
        render_settings_sidebar()
        render_sidebar_commands()

    # Footer
    st.divider()
    st.caption(
        "🚀 Multi-Agent RAG System v1.0 | "
        "For integration issues, see: GET_STARTED_STREAMLIT.md"
    )


if __name__ == "__main__":
    main()
