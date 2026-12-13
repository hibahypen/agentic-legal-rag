"""Run the graph on one question and print each step.

Usage: python -m legal_rag.graph.trace "When must a data breach be reported?"
"""

import sys
import time

import httpx
import ollama

from legal_rag.config import load_settings
from legal_rag.graph.answer import format_answer
from legal_rag.graph.workflow import build_graph
from legal_rag.llm import OllamaJsonModel
from legal_rag.retrieval.factory import open_retriever


def describe(node: str, update: dict) -> str:
    """One line on what a step decided."""
    if node == "route":
        found = update.get("message") or f"search in {update['route'].instruments or 'all texts'}"
        return f"translated: {update['english']} | {found}" if update["llm_calls"] else found
    if node == "retrieve":
        return ", ".join(passage.chunk.citation for passage in update["passages"]) or "nothing"
    if node == "grade":
        kept = [passage.chunk.citation for passage in update.get("evidence", [])]
        return f"evidence: {'; '.join(kept)}" if kept else update["message"]
    if node == "draft":
        return f"claims: {len(update['draft'])}" if update["draft"] else update["message"]
    if node == "audit":
        verdicts = [claim.verdict for claim in update["claims"]]
        return f"{update['outcome']} ({', '.join(verdicts)})"
    if node == "review":
        return update["outcome"]
    # The rewritten sentence may state a false rule, so it is not shown.
    titles = "; ".join(dict.fromkeys(heading.title for heading in update["headings"]))
    return f"question reworded, likely articles: {titles or 'none'}"


def summarize(node: str, update: dict) -> str:
    """What a step found, in a few words for the interface."""
    if node == "route":
        if update["route"].refusal:
            return "Out of scope"
        return " and ".join(update["route"].instruments) or "GDPR and AI Act"
    if node == "rewrite":
        titles = "; ".join(dict.fromkeys(heading.title for heading in update["headings"]))
        return titles or "Legal terms"
    if node == "retrieve":
        return _count(len(update["passages"]), "passage") + " read"
    if node == "grade":
        return f"{len(update.get('evidence', []))} kept"
    if node == "draft":
        return _count(len(update["draft"]), "statement")
    if node == "audit":
        proven = sum(claim.verdict == "supported" for claim in update["claims"])
        return f"{proven} of {len(update['claims'])} proven"
    return "Rejected" if update["outcome"] == "rejected" else "Published"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print('usage: python -m legal_rag.graph.trace "question"', file=sys.stderr)
        return 2
    try:
        settings = load_settings()
        with open_retriever(settings) as retriever:
            graph = build_graph(retriever, OllamaJsonModel(settings), settings)
            start = time.perf_counter()
            state: dict = {}
            for step in graph.stream({"question": arguments[0]}, stream_mode="updates"):
                for node, update in step.items():
                    state |= update
                    elapsed = time.perf_counter() - start
                    print(f"{elapsed:6.1f} s  {node}: {describe(node, update)}")
            print(f"\n{format_answer(state)}")
    except (OSError, RuntimeError, ValueError, httpx.HTTPError, ollama.ResponseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
