"""Run the graph for the API, one question at a time, and keep the answers awaiting a review."""

import threading
import time
import uuid
from collections.abc import Callable

from langgraph.types import Command
from pydantic import BaseModel

from legal_rag.api.schemas import Answer, Baseline, Claim, Evidence, Source, Step
from legal_rag.baseline.naive import answer_naively
from legal_rag.config import Settings
from legal_rag.corpus.sources import SOURCES
from legal_rag.graph.answer import format_answer, limits, unused_evidence
from legal_rag.graph.review import Review, apply_review, make_checkpointer
from legal_rag.graph.trace import describe, summarize
from legal_rag.graph.workflow import AnswerState, build_graph
from legal_rag.llm import JsonModel
from legal_rag.retrieval.retriever import LegalRetriever, Passage

MAX_PENDING = 100
# Called with the name of the event ("step" or "evidence") and its content.
Listener = Callable[[str, BaseModel], None]
_URLS = {source.instrument: source.url for source in SOURCES}


class UnknownAnswerError(LookupError):
    """Raised when no answer with this id awaits a review."""


class AnswerService:
    """The local model and index serve one question at a time: others wait for their turn."""

    def __init__(self, retriever: LegalRetriever, model: JsonModel, settings: Settings) -> None:
        self._retriever, self._model = retriever, model
        self._memory = make_checkpointer()
        self._graph = build_graph(retriever, model, settings, self._memory)
        self._lock = threading.Lock()
        self._pending: dict[str, list[Step]] = {}  # steps so far, oldest answer first

    def ask(self, question: str, listener: Listener = lambda name, data: None) -> Answer:
        """Answer a question, telling `listener` about each step as it ends."""
        with self._lock:
            return self._run(uuid.uuid4().hex, {"question": question}, [], listener)

    def baseline(self, question: str) -> Baseline:
        """Answer of the simple RAG to the same question."""
        with self._lock:
            answer = answer_naively(self._retriever, self._model, question)
        return Baseline(
            text=answer.text,
            sources=[passage.chunk.citation for passage in answer.passages],
            unproven=answer.unproven,
        )

    def resume(self, answer_id: str, review: Review) -> Answer:
        """Apply the decision of a reviewer.

        Raises UnknownAnswerError, or ValueError if the review names a claim that does not exist.
        """
        with self._lock:
            if answer_id not in self._pending:
                raise UnknownAnswerError(answer_id)
            # Checked before resuming, so that a wrong request leaves the answer pending.
            apply_review(self._graph.get_state(_config(answer_id)).values["claims"], review)
            command = Command(resume=review.model_dump())
            return self._run(answer_id, command, self._pending[answer_id], lambda *event: None)

    def _run(
        self,
        answer_id: str,
        graph_input: dict | Command,
        steps: list[Step],
        listener: Listener,
    ) -> Answer:
        config, start, steps = _config(answer_id), time.perf_counter(), list(steps)
        paused = False
        try:
            for update in self._graph.stream(graph_input, config, stream_mode="updates"):
                for node, values in update.items():
                    if node == "__interrupt__":
                        paused = True
                        continue
                    elapsed = round(time.perf_counter() - start, 1)
                    step = Step(
                        node=node,
                        summary=summarize(node, values),
                        detail=describe(node, values),
                        found=[passage.chunk.citation for passage in values.get("passages", [])],
                        seconds=elapsed,
                    )
                    steps.append(step)
                    listener("step", step)
                    if evidence := values.get("evidence"):
                        sources = [_to_source(passage) for passage in evidence]
                        listener("evidence", Evidence(sources=sources))
            answer = _to_answer(answer_id, self._graph.get_state(config).values, steps)
        finally:
            if not paused:
                self._forget(answer_id)
        if paused:
            self._pending[answer_id] = steps
            if len(self._pending) > MAX_PENDING:
                self._forget(next(iter(self._pending)))
        return answer

    def _forget(self, answer_id: str) -> None:
        self._pending.pop(answer_id, None)
        self._memory.delete_thread(answer_id)


def _config(answer_id: str) -> dict:
    return {"configurable": {"thread_id": answer_id}}


def _to_source(passage: Passage) -> Source:
    chunk = passage.chunk
    return Source(
        citation=chunk.citation,
        title=chunk.title,
        instrument=chunk.instrument,
        version_date=chunk.version_date,
        text=chunk.text,
        url=_URLS.get(chunk.instrument, ""),
    )


def _to_answer(answer_id: str, state: AnswerState, steps: list[Step]) -> Answer:
    # A refused answer gives no claims: they are unsupported, or rejected by a reviewer.
    shown = state["claims"] if state["outcome"] in ("answered", "needs_review") else []
    return Answer(
        id=answer_id,
        question=state["question"],
        english=state["english"],
        outcome=state["outcome"],
        message=state.get("message", ""),
        claims=[
            Claim(
                text=claim.text,
                verdict=claim.verdict,
                reason=claim.reason,
                quote=claim.quote,
                citation=claim.passage.chunk.citation if claim.passage else None,
                review=claim.review,
            )
            for claim in shown
        ],
        sources=[_to_source(passage) for passage in state["evidence"]],
        unused=unused_evidence(shown, state["evidence"]) if shown else [],
        limits=limits(shown) if shown else [],
        comment=state.get("comment", ""),
        steps=steps,
        llm_calls=state["llm_calls"],
        markdown=format_answer(state),
    )
