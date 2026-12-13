"""Human review of an answer whose claims are not all supported."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel, Field, field_validator, model_validator

from legal_rag.corpus.parse import Chunk
from legal_rag.graph.audit import AuditedClaim
from legal_rag.graph.draft import DraftClaim
from legal_rag.graph.router import Reference, Route
from legal_rag.retrieval.retriever import Heading, Passage

REJECTED = "A reviewer rejected the drafted answer."
EDITED = "Written by the reviewer, not checked automatically."


class KeptClaim(BaseModel):
    """A claim to keep, with its new text if the reviewer changed it."""

    number: int = Field(ge=1, description="Position of the claim in the answer, from 1")
    text: str | None = Field(default=None, max_length=1000)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, text: str | None) -> str | None:
        if text is not None and not text.strip():
            raise ValueError("the text is empty: leave the claim out to remove it")
        return text.strip() if text else None


class Review(BaseModel):
    """approve: keep everything; edit: keep only the listed claims; reject: give no answer."""

    decision: Literal["approve", "edit", "reject"]
    claims: list[KeptClaim] = []
    comment: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _claims_match_decision(self) -> "Review":
        numbers = [claim.number for claim in self.claims]
        if (self.decision == "edit") != bool(numbers):
            raise ValueError("list the claims to keep with 'edit', and only with 'edit'")
        if len(set(numbers)) != len(numbers):
            raise ValueError("a claim is listed twice")
        return self


def apply_review(claims: Sequence[AuditedClaim], review: Review) -> list[AuditedClaim]:
    """Claims left after the review. The automatic verdict stays visible on unchanged claims."""
    if review.decision == "reject":
        return []
    kept = review.claims or [KeptClaim(number=n) for n in range(1, len(claims) + 1)]
    if unknown := [claim.number for claim in kept if claim.number > len(claims)]:
        raise ValueError(f"unknown claim number: {unknown[0]}")
    result = []
    for choice in kept:
        claim = claims[choice.number - 1]
        if choice.text in (None, claim.text):
            result.append(replace(claim, review="approved"))
        else:
            # The verdict was given to the previous text: it says nothing about the new one.
            result.append(
                replace(
                    claim,
                    text=choice.text,
                    verdict="not_checked",
                    reason=EDITED,
                    quote="",
                    review="edited",
                )
            )
    return result


def make_checkpointer() -> InMemorySaver:
    """Memory for paused graphs, lost on restart. Only our own types can be read back."""
    ours = (Chunk, Passage, Heading, Route, Reference, DraftClaim, AuditedClaim)
    return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=ours))
