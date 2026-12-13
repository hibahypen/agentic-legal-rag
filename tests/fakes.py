"""Retriever and model without index or network, shared by the graph and API tests."""

import json

from legal_rag.corpus.parse import Chunk
from legal_rag.retrieval.retriever import Heading, Passage


def passage(article: str, instrument: str = "GDPR") -> Passage:
    chunk = Chunk(
        chunk_id=f"{instrument}:{article}",
        instrument=instrument,
        celex="",
        version_date="2016-05-04",
        chapter=None,
        chapter_title=None,
        section=None,
        section_title=None,
        article=article,
        annex=None,
        title=f"Title {article}",
        paragraph=None,
        point=None,
        text=f"Text {article}",
    )
    return Passage(chunk, 1.0, f"Excerpt {article}")


HEADINGS = [
    Heading("GDPR", "4", None, "Definitions"),
    Heading("GDPR", "17", None, "Right to erasure"),
    Heading("AI Act", "3", None, "Definitions"),
    Heading("AI Act", None, "III", "High-risk AI systems"),
]


class FakeRetriever:
    """Results per query; records every search."""

    def __init__(self, results, similarity=0.9):
        self.results, self.score, self.calls = results, similarity, []

    def headings(self):
        return HEADINGS

    def search(self, query, k=None, mode=None, instrument=None, article=None, annex=None):
        self.calls.append((query, instrument, article, annex))
        found = self.results.get(query, [])
        return [
            p
            for p in found
            if instrument in (None, p.chunk.instrument) and article in (None, p.chunk.article)
        ]

    def similarity(self, query):
        return self.score


class FakeModel:
    """Returns the given outputs in order; records the prompts."""

    def __init__(self, *outputs):
        self.outputs, self.prompts = list(outputs), []

    def generate(self, prompt, schema):
        self.prompts.append(prompt)
        output = self.outputs.pop(0)
        return output if isinstance(output, str) else json.dumps(output)

    def write(self, prompt):
        return self.generate(prompt, None)


def articles(passages):
    return [p.chunk.article for p in passages]


def drafted(*sources):
    """A draft with one claim per source, 3 at most; the other fields are empty."""
    fields = {name: {"text": "", "source": 1} for name in ("answer", "conditions", "exceptions")}
    for number, (name, source) in enumerate(zip(fields, sources, strict=False), 1):
        fields[name] = {"text": "Claim " + "x" * number + ".", "source": source}
    return fields


def checked(article, verdict="supported"):
    return {"quote": f"Text {article}", "verdict": verdict}


REWRITE = {"titles": [], "provision": "invented sentence"}
NO_CLAIM = drafted()
