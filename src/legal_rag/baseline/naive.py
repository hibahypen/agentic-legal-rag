"""Simple RAG, for comparison: one dense search, one free answer, no check.

It uses the same index, model and number of passages as the graph, so that only the method differs.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from langchain_qdrant import RetrievalMode

from legal_rag.graph.audit import find_numbers, numbers, unknown_numbers
from legal_rag.llm import TextModel
from legal_rag.retrieval.retriever import LegalRetriever, Passage

# "Articles 5, 6, 7, and 9", "point (a)", "Passage [4]": numbers that name a place in the text.
_REFERENCE = re.compile(
    r"(?:articles?|annex|paragraphs?|passages?|regulation(?: \(\w+\))?|chapter|section)\s*"
    r"(?:[\[(]?\d[\w/]*[\])]*(?:\(\w+\))*(?:\s*(?:,|and|to|or|-)\s*)*)+|\[\d+\]",
    re.I,
)


@dataclass(frozen=True)
class NaiveAnswer:
    """`unproven` lists the figures of the answer that none of its passages contains."""

    text: str
    passages: list[Passage]
    unproven: list[str]


def naive_prompt(question: str, passages: Sequence[Passage]) -> str:
    listing = "\n\n".join(
        f"[{number}] {passage.chunk.citation}\n{passage.excerpt}"
        for number, passage in enumerate(passages, 1)
    )
    return f"""Answer the question using the passages.

{listing}

Question: {question}
Answer in a few sentences and cite the passages."""


def unproven_figures(answer: str, question: str, passages: Sequence[Passage]) -> list[str]:
    """Figures found neither in the passages nor in the question, as written in the answer."""
    figures = find_numbers(_REFERENCE.sub(" ", answer))
    return [
        figure
        for figure in dict.fromkeys(figures)
        if not numbers(figure) <= numbers(question)
        and all(unknown_numbers(figure, passage) for passage in passages)
    ]


def answer_naively(retriever: LegalRetriever, model: TextModel, question: str) -> NaiveAnswer:
    """Search once and let the model answer freely."""
    passages = retriever.search(question, mode=RetrievalMode.DENSE)
    text = model.write(naive_prompt(question, passages)).strip()
    return NaiveAnswer(text, passages, unproven_figures(text, question, passages))
