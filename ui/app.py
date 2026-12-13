"""Streamlit interface. Run with: streamlit run ui/app.py (the API must be running).

The screen is one component (app.js, app.css); Python keeps the session and calls the API.
"""

from pathlib import Path

import httpx
import streamlit as st
from client import TIMEOUT, Session

from legal_rag.config import load_settings
from legal_rag.corpus.sources import SOURCES

HERE = Path(__file__).parent
POLL_SECONDS = 0.5
FULL_SCREEN = """<style>
[data-testid="stHeader"]{display:none}
[data-testid="stMainBlockContainer"]{padding:0;max-width:none}
[data-testid="stMain"]{overflow:hidden}
[data-testid="stVerticalBlock"]{gap:0}
</style>"""

st.set_page_config("Agentic Legal RAG", ":material/gavel:", layout="wide")
st.html(FULL_SCREEN)
component = st.components.v2.component(
    "legal_app", css=(HERE / "app.css").read_text("utf-8"), js=(HERE / "app.js").read_text("utf-8")
)

if "session" not in st.session_state:
    settings = load_settings()
    base_url = f"http://{settings.api_host}:{settings.api_port}"
    st.session_state.session = Session(httpx.Client(base_url=base_url, timeout=TIMEOUT))
session: Session = st.session_state.session
versions = [f"{s.instrument}, version of {s.version_date:%d %B %Y}" for s in SOURCES]


def screen() -> None:
    polling = session.busy
    result = component(
        data=session.view() | {"versions": versions},
        key="app",
        on_ask_change=lambda: None,
        on_compare_change=lambda: None,
        on_review_change=lambda: None,
    )
    if result.ask:
        session.ask(result.ask["question"])
    if result.compare:
        session.compare(result.compare["id"])
    if result.review:
        review = result.review
        session.review(review["id"], review["decision"], review["claims"])
    # A full run starts or stops the polling, and draws what the action changed.
    if result.ask or result.compare or result.review or (polling and not session.busy):
        st.rerun()


st.fragment(screen, run_every=POLL_SECONDS if session.busy else None)()
