"""Requests and responses of the API."""

from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from legal_rag.graph.answer import NOTICE
from legal_rag.graph.audit import ClaimVerdict
from legal_rag.graph.review import Review
from legal_rag.graph.workflow import Outcome


class AskRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class ResumeRequest(Review):
    id: str


class Source(BaseModel):
    """A passage kept as evidence, with the official page it comes from."""

    citation: str
    title: str
    instrument: str
    version_date: str
    text: str
    url: str


class Claim(BaseModel):
    text: str
    verdict: ClaimVerdict
    reason: str
    quote: str
    citation: str | None
    review: Literal["", "approved", "edited"]


class Step(BaseModel):
    """One step of the graph, in words."""

    node: str
    summary: str
    detail: str
    found: list[str] = []  # citations of the passages found by the search
    seconds: float


class Evidence(BaseModel):
    """Sent as soon as the evidence is chosen, before the answer is written."""

    sources: list[Source]


class Baseline(BaseModel):
    """Answer of the simple RAG. `unproven`: figures that none of its passages contains."""

    text: str
    sources: list[str]
    unproven: list[str]


class Answer(BaseModel):
    """`id` is only useful to resume an answer whose outcome is needs_review."""

    id: str
    question: str
    english: str  # the question as it was read: translated if it was in French
    outcome: Outcome
    message: str
    claims: list[Claim]
    sources: list[Source]
    unused: list[str]  # citations judged relevant that no claim uses
    limits: list[str]
    comment: str
    steps: list[Step]
    llm_calls: int
    markdown: str
    notice: str = NOTICE


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    detail: str


class Failure(BaseModel):
    """Sent as the last event of a stream that could not finish."""

    detail: str
