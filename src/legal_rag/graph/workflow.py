"""Graph that answers a question: gather evidence, draft claims, audit each of them.

route -> rewrite -> retrieve -> grade -> draft -> audit -> answered
  |                               |        |        |
  v                               v        v        v
out of scope                      not found      review -> answered / rejected

The question is always rewritten before the search. Rewriting only after a failed search was tried
first: the grader too often accepts a neighbouring passage, so the failure went unnoticed.
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from legal_rag.config import Settings
from legal_rag.graph.audit import AuditedClaim, audit_claim, cited_passage
from legal_rag.graph.draft import DraftClaim, draft_claims
from legal_rag.graph.headings import matching_headings
from legal_rag.graph.language import is_french, translate
from legal_rag.graph.prompts import Grade, Rewrite, grade_prompt, rewrite_prompt
from legal_rag.graph.review import REJECTED, Review, apply_review
from legal_rag.graph.router import Route, route_question
from legal_rag.llm import JsonModel, ask
from legal_rag.retrieval.retriever import Heading, LegalRetriever, Passage

Outcome = Literal["answered", "needs_review", "not_found", "out_of_scope", "rejected"]
PASSAGES_PER_HEADING = 3
NOT_FOUND = "This cannot be determined from the documents."
OFF_TOPIC = (
    "The question does not seem to concern the GDPR or AI Act. "
    "Questions are read in English or French only."
)
UNTRANSLATED = "The question could not be translated reliably. Please ask it in English."


class AnswerState(TypedDict, total=False):
    question: str
    english: str  # the question, translated if it was in French: every step reads this one
    route: Route
    # The question, then its rewritten form. The latter may state a false rule: it is only a query.
    queries: list[str]
    headings: list[Heading]  # articles whose title seems relevant
    passages: list[Passage]
    evidence: list[Passage]
    draft: list[DraftClaim]
    claims: list[AuditedClaim]
    llm_calls: int
    outcome: Outcome
    message: str
    comment: str  # left by the reviewer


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


def _start(decision: Route, question: str, calls: int) -> AnswerState:
    return {
        "english": question,
        "route": decision,
        "evidence": [],
        "claims": [],
        "llm_calls": calls,
    }


def _refuse(decision: Route, question: str, calls: int) -> AnswerState:
    refusal = {"outcome": "out_of_scope", "message": decision.refusal}
    return _start(decision, question, calls) | refusal


def build_graph(
    retriever: LegalRetriever,
    model: JsonModel,
    settings: Settings,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Compile the graph; invoke it with {"question": ...}.

    With a checkpointer, an answer that needs a review pauses the graph until it is resumed with
    `Command(resume=<Review as a dict>)`. Without one the graph ends with `needs_review`.
    """
    contents = retriever.headings()

    def route(state: AnswerState) -> AnswerState:
        question, calls = state["question"], 0
        if is_french(question):
            calls = 1
            translated = translate(model, question)
            if translated is None:
                decision = Route(refusal=UNTRANSLATED)
                return _refuse(decision, question, calls)
            question = translated
        decision = route_question(question)
        named = decision.refusal or decision.instruments or decision.references
        if not named and retriever.similarity(question) < settings.min_similarity:
            decision = replace(decision, refusal=OFF_TOPIC)
        if decision.refusal:
            return _refuse(decision, question, calls)
        return _start(decision, question, calls)

    def rewrite(state: AnswerState) -> AnswerState:
        question = state["english"]
        answer = ask(model, rewrite_prompt(question, contents), Rewrite)
        rewritten = [answer.provision] if answer and answer.provision.strip() else []
        titles = answer.titles if answer else []
        return {
            "queries": [question, *rewritten],
            "headings": matching_headings(titles, contents, state["route"].instruments),
            "llm_calls": state["llm_calls"] + 1,
        }

    def retrieve(state: AnswerState) -> AnswerState:
        decision, rankings = state["route"], []
        # A question about both instruments is searched in each, so that neither hides the other.
        for instrument in decision.instruments or (None,):
            for ref in decision.references:
                rankings.append(
                    retriever.search(
                        state["english"],
                        instrument=instrument,
                        article=ref.article,
                        annex=ref.annex,
                    )
                )
            for query in state["queries"]:
                rankings.append(retriever.search(query, instrument=instrument))
        for heading in state["headings"]:
            rankings.append(
                retriever.search(
                    state["english"],
                    k=PASSAGES_PER_HEADING,
                    instrument=heading.instrument,
                    article=heading.article,
                    annex=heading.annex,
                )
            )
        return {"passages": interleave(rankings, settings.retriever_k)}

    def grade(state: AnswerState) -> AnswerState:
        passages, calls = state["passages"], state["llm_calls"]
        numbers: set[int] = set()
        if passages:
            answer = ask(model, grade_prompt(state["english"], passages), Grade)
            calls += 1
            # An unusable answer counts as "no evidence": refusing is safer than guessing.
            numbers = set(answer.answering) if answer else set()
        kept = [passage for number, passage in enumerate(passages, 1) if number in numbers]
        if kept:
            return {"evidence": kept, "llm_calls": calls}
        return {"llm_calls": calls, "outcome": "not_found", "message": NOT_FOUND}

    def draft(state: AnswerState) -> AnswerState:
        claims = draft_claims(model, state["english"], state["evidence"])
        update: AnswerState = {"draft": claims, "llm_calls": state["llm_calls"] + 1}
        if not claims:
            update |= {"outcome": "not_found", "message": NOT_FOUND}
        return update

    def audit(state: AnswerState) -> AnswerState:
        audited, calls = [], state["llm_calls"]
        for claim in state["draft"]:
            passage = cited_passage(claim, state["evidence"])
            if passage is None:
                reason = "The cited source is not among the retrieved passages."
                audited.append(AuditedClaim(claim.text, None, "not_supported", reason))
                continue
            result, used = audit_claim(model, claim, passage)
            audited.append(result)
            calls += used
        update: AnswerState = {"claims": audited, "llm_calls": calls}
        verdicts = {claim.verdict for claim in audited}
        if verdicts == {"not_supported"}:
            # Nothing is left to show: the claims are kept for the trace, not for the answer.
            return update | {"outcome": "not_found", "message": NOT_FOUND}
        return update | {"outcome": "answered" if verdicts == {"supported"} else "needs_review"}

    def review(state: AnswerState) -> AnswerState:
        # The node runs again from its start when the graph is resumed.
        decision = Review.model_validate(interrupt("The answer needs a human review."))
        claims = apply_review(state["claims"], decision)
        update: AnswerState = {"claims": claims, "comment": decision.comment}
        if not claims:
            return update | {"outcome": "rejected", "message": REJECTED}
        return update | {"outcome": "answered"}

    def after_route(state: AnswerState) -> Literal["rewrite", "__end__"]:
        return END if state["route"].refusal else "rewrite"

    def after_grade(state: AnswerState) -> Literal["draft", "__end__"]:
        return "draft" if state["evidence"] else END

    def after_draft(state: AnswerState) -> Literal["audit", "__end__"]:
        return "audit" if state["draft"] else END

    def after_audit(state: AnswerState) -> Literal["review", "__end__"]:
        return "review" if checkpointer and state["outcome"] == "needs_review" else END

    graph = StateGraph(AnswerState)
    for node in (route, rewrite, retrieve, grade, draft, audit, review):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", after_route)
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges("grade", after_grade)
    graph.add_conditional_edges("draft", after_draft)
    graph.add_conditional_edges("audit", after_audit)
    graph.add_edge("review", END)
    return graph.compile(checkpointer=checkpointer)
