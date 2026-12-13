"""HTTP API: ask a question, follow the steps, review an uncertain answer.

Run with: python -m legal_rag.api
"""

import logging
import queue
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import httpx
import ollama
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from legal_rag.api.schemas import Answer, AskRequest, Baseline, Failure, Health, ResumeRequest
from legal_rag.api.service import AnswerService, UnknownAnswerError
from legal_rag.config import Settings, load_settings
from legal_rag.llm import OllamaJsonModel
from legal_rag.retrieval.factory import open_retriever

logger = logging.getLogger(__name__)
# What a stopped Ollama, a missing model or a missing index raise.
UNAVAILABLE = (OSError, RuntimeError, httpx.HTTPError, ollama.ResponseError)


@contextmanager
def open_service(settings: Settings) -> Iterator[AnswerService]:
    """Service over the real index and model; holds the index until it is closed."""
    with open_retriever(settings) as retriever:
        yield AnswerService(retriever, OllamaJsonModel(settings), settings)


def check_models() -> None:
    """Raise if Ollama does not answer or lacks one of the two models."""
    settings = load_settings()
    client = ollama.Client(host=settings.ollama_base_url, timeout=5)
    for name in (settings.llm_model, settings.embeddings_model):
        client.show(name)


def create_app(service: AnswerService, model_check: Callable[[], None] = check_models) -> FastAPI:
    """Build the app around an open service."""
    app = FastAPI(title="Agentic Legal RAG")

    def unavailable(request: Request, error: Exception) -> JSONResponse:
        logger.error("service unavailable", exc_info=error)
        return JSONResponse({"detail": f"Service unavailable: {error}"}, status_code=503)

    for kind in UNAVAILABLE:
        app.add_exception_handler(kind, unavailable)

    @app.get("/health")
    def health() -> Health:
        try:
            model_check()
        except UNAVAILABLE as error:
            return Health(status="unavailable", detail=f"Ollama: {error}")
        return Health(status="ok", detail="")

    @app.post("/ask")
    def ask(request: AskRequest) -> Answer:
        """Answer a question. The outcome needs_review calls for POST /resume."""
        return service.ask(request.question)

    @app.post("/ask/stream")
    def ask_stream(request: AskRequest) -> StreamingResponse:
        """Same as /ask as server-sent events: `step` for each step, `evidence` once
        the passages are chosen, then `answer` or `error`."""
        return StreamingResponse(_events(service, request.question), media_type="text/event-stream")

    @app.post("/baseline")
    def baseline(request: AskRequest) -> Baseline:
        """Answer of a simple RAG without any check, for comparison."""
        return service.baseline(request.question)

    @app.post("/resume")
    def resume(request: ResumeRequest) -> Answer:
        """Approve, edit or reject an answer that needs a review."""
        try:
            return service.resume(request.id, request)
        except UnknownAnswerError as error:
            detail = "No answer with this id awaits a review (already reviewed, or API restarted)."
            raise HTTPException(404, detail) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    return app


def _events(service: AnswerService, question: str) -> Iterator[str]:
    # The graph runs in its own thread: if the client leaves, the run still ends normally and frees
    # the service for the next question.
    events: queue.Queue[str | None] = queue.Queue()

    def run() -> None:
        try:
            answer = service.ask(question, lambda name, data: events.put(_event(name, data)))
            events.put(_event("answer", answer))
        except Exception as error:
            logger.exception("question failed")
            known = isinstance(error, UNAVAILABLE)
            detail = f"Service unavailable: {error}" if known else "Internal error."
            events.put(_event("error", Failure(detail=detail)))
        finally:
            events.put(None)

    threading.Thread(target=run, daemon=True).start()
    yield from iter(events.get, None)


def _event(name: str, data: BaseModel) -> str:
    return f"event: {name}\ndata: {data.model_dump_json()}\n\n"
