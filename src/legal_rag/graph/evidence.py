"""Graph that gathers evidence for a question, or concludes that the corpus has none.

route -> rewrite -> retrieve -> grade
  |                               |
  v                               v
out of scope            evidence found / not found

The question is always rewritten before the search. Rewriting only after a failed search was tried
first: the grader too often accepts a neighbouring passage, so the failure went unnoticed.
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from legal_rag.config import Settings
from legal_rag.graph.prompts import Grade, Rewrite, grade_prompt, rewrite_prompt
from legal_rag.graph.router import Route, route_question
from legal_rag.llm import JsonModel, ask
from legal_rag.retrieval.retriever import LegalRetriever, Passage

Outcome = Literal["evidence_found", "not_found", "out_of_scope"]
NOT_FOUND = "This cannot be determined from the documents."


class EvidenceState(TypedDict, total=False):
    question: str
    route: Route
    # The question, then its rewritten form. The latter may state a false rule: it is only a query.
    queries: list[str]
    passages: list[Passage]
    evidence: list[Passage]
    llm_calls: int
    outcome: Outcome
    message: str


def interleave(rankings: Iterable[list[Passage]], limit: int) -> list[Passage]:
    """Merge rankings by taking the best remaining passage of each in turn, without duplicates."""
    queues = [list(ranking) for ranking in rankings]
    merged: dict[str, Passage] = {}
    while any(queues) and len(merged) < limit:
        for queue in queues:
            while queue and queue[0].chunk.chunk_id in merged:
                queue.pop(0)
            if queue and len(merged) < limit:
                passage = queue.pop(0)
                merged[passage.chunk.chunk_id] = passage
    return list(merged.values())


def build_evidence_graph(
    retriever: LegalRetriever, model: JsonModel, settings: Settings
) -> CompiledStateGraph:
    """Compile the graph; invoke it with {"question": ...}."""

    def route(state: EvidenceState) -> EvidenceState:
        question = state["question"]
        decision = route_question(question)
        named = decision.refusal or decision.instruments or decision.references
        if not named and retriever.similarity(question) < settings.min_similarity:
            decision = replace(
                decision, refusal="The question does not seem to concern the GDPR or AI Act."
            )
        update: EvidenceState = {"route": decision, "evidence": [], "llm_calls": 0}
        if decision.refusal:
            update |= {"outcome": "out_of_scope", "message": decision.refusal}
        return update

    def rewrite(state: EvidenceState) -> EvidenceState:
        question = state["question"]
        answer = ask(model, rewrite_prompt(question), Rewrite)
        rewritten = [answer.provision] if answer and answer.provision.strip() else []
        return {"queries": [question, *rewritten], "llm_calls": state["llm_calls"] + 1}

    def retrieve(state: EvidenceState) -> EvidenceState:
        decision, rankings = state["route"], []
        # A question about both instruments is searched in each, so that neither hides the other.
        for instrument in decision.instruments or (None,):
            for ref in decision.references:
                rankings.append(
                    retriever.search(
                        state["question"],
                        instrument=instrument,
                        article=ref.article,
                        annex=ref.annex,
                    )
                )
            for query in state["queries"]:
                rankings.append(retriever.search(query, instrument=instrument))
        return {"passages": interleave(rankings, settings.retriever_k)}

    def grade(state: EvidenceState) -> EvidenceState:
        passages, calls = state["passages"], state["llm_calls"]
        numbers: set[int] = set()
        if passages:
            answer = ask(model, grade_prompt(state["question"], passages), Grade)
            calls += 1
            # An unusable answer counts as "no evidence": refusing is safer than guessing.
            numbers = set(answer.answering) if answer else set()
        kept = [passage for number, passage in enumerate(passages, 1) if number in numbers]
        if kept:
            return {"evidence": kept, "llm_calls": calls, "outcome": "evidence_found"}
        return {"llm_calls": calls, "outcome": "not_found", "message": NOT_FOUND}

    def after_route(state: EvidenceState) -> Literal["rewrite", "__end__"]:
        return END if state["route"].refusal else "rewrite"

    graph = StateGraph(EvidenceState)
    for node in (route, rewrite, retrieve, grade):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", after_route)
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("retrieve", "grade")
    graph.add_edge("grade", END)
    return graph.compile()
