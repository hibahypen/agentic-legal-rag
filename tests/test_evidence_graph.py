import json

import pytest

from legal_rag.config import Settings
from legal_rag.corpus.parse import Chunk
from legal_rag.graph.evidence import NOT_FOUND, build_evidence_graph, interleave
from legal_rag.graph.prompts import Rewrite, grade_prompt
from legal_rag.graph.trace import describe
from legal_rag.llm import ask
from legal_rag.retrieval.retriever import Passage


def passage(article: str, instrument: str = "GDPR") -> Passage:
    chunk = Chunk(
        chunk_id=f"{instrument}:{article}",
        instrument=instrument,
        celex="",
        version_date="",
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


class FakeRetriever:
    """Results per query; records every search."""

    def __init__(self, results, similarity=0.9):
        self.results, self.score, self.calls = results, similarity, []

    def search(self, query, instrument=None, article=None, annex=None):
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


def run(retriever, model, question="q", **settings):
    return build_evidence_graph(retriever, model, Settings(**settings)).invoke(
        {"question": question}
    )


def articles(passages):
    return [p.chunk.article for p in passages]


REWRITE = {"legal_terms": "terms", "provision": "invented sentence"}


def test_search_uses_the_question_and_its_rewritten_form():
    retriever = FakeRetriever(
        {"q": [passage("1")], "invented sentence": [passage("1"), passage("17")]}
    )
    model = FakeModel(REWRITE, {"answering": [2]})
    state = run(retriever, model)
    assert state["outcome"] == "evidence_found"
    assert articles(state["passages"]) == ["1", "17"]
    assert articles(state["evidence"]) == ["17"]
    assert state["llm_calls"] == 2
    # The rewritten text may be false: it only serves to search and must not reach the grader.
    assert "invented sentence" not in model.prompts[1]


@pytest.mark.parametrize(
    "grade", [{"answering": []}, "not json", {"answering": ["x"]}, {"answering": [0, 7, -1]}]
)
def test_empty_or_unusable_grade_is_not_found(grade):
    state = run(FakeRetriever({"q": [passage("1")]}), FakeModel(REWRITE, grade))
    assert (state["outcome"], state["message"]) == ("not_found", NOT_FOUND)
    assert state["evidence"] == []


def test_no_passage_skips_the_grader():
    state = run(FakeRetriever({}), FakeModel(REWRITE))
    assert (state["outcome"], state["llm_calls"]) == ("not_found", 1)


@pytest.mark.parametrize("bad", ["oops", {"legal_terms": "terms", "provision": " "}])
def test_unusable_rewrite_falls_back_to_the_question(bad):
    retriever = FakeRetriever({"q": [passage("1")]})
    state = run(retriever, FakeModel(bad, {"answering": [1]}))
    assert state["queries"] == ["q"]
    assert state["outcome"] == "evidence_found"


def test_off_topic_questions_use_no_llm_and_no_search():
    retriever = FakeRetriever({}, similarity=0.5)
    state = run(retriever, FakeModel(), question="How do I bake bread?")
    assert (state["outcome"], state["llm_calls"], retriever.calls) == ("out_of_scope", 0, [])


def test_low_similarity_does_not_refuse_a_named_instrument():
    question = "GDPR bread?"
    retriever = FakeRetriever({question: [passage("1")]}, similarity=0.1)
    state = run(retriever, FakeModel(REWRITE, {"answering": [1]}), question=question)
    assert state["outcome"] == "evidence_found"


def test_both_instruments_are_searched_separately():
    question = "Compare the GDPR and the AI Act"
    found = [passage("1"), passage("2"), passage("3"), passage("9", "AI Act")]
    state = run(
        FakeRetriever({question: found}),
        FakeModel(REWRITE, {"answering": [2]}),
        question=question,
        retriever_k=3,
    )
    assert articles(state["passages"]) == ["1", "9", "2"]
    assert articles(state["evidence"]) == ["9"]


def test_named_article_is_searched_first_without_excluding_others():
    question = "What is the fine for breaching Article 5 of the GDPR?"
    retriever = FakeRetriever({question: [passage("83"), passage("5")]})
    state = run(retriever, FakeModel(REWRITE, {"answering": [2]}), question=question)
    assert (question, "GDPR", "5", None) in retriever.calls
    assert articles(state["passages"]) == ["5", "83"]


def test_interleave_removes_duplicates_and_respects_limit():
    first, second = [passage("1"), passage("2"), passage("4")], [passage("1"), passage("3")]
    assert articles(interleave([first, second], 10)) == ["1", "3", "2", "4"]
    assert articles(interleave([first, second], 2)) == ["1", "3"]
    assert interleave([], 3) == []


def test_prompt_numbers_passages_and_uses_excerpts():
    prompt = grade_prompt("Why?", [passage("1"), passage("2")])
    assert "[2] GDPR, Article 2 - Title 2\nExcerpt 2" in prompt
    assert "Question: Why?" in prompt


def test_ask_returns_none_on_invalid_output():
    assert ask(FakeModel("{"), "p", Rewrite) is None
    assert ask(FakeModel(REWRITE), "p", Rewrite) == Rewrite(**REWRITE)


def test_trace_describes_each_step():
    retriever = FakeRetriever({"q": [passage("1")]})
    graph = build_evidence_graph(retriever, FakeModel(REWRITE, {"answering": [1]}), Settings())
    steps = [
        (node, describe(node, update))
        for step in graph.stream({"question": "q"}, stream_mode="updates")
        for node, update in step.items()
    ]
    assert steps == [
        ("route", "search in all texts"),
        ("rewrite", "search with ['q', 'invented sentence']"),
        ("retrieve", "GDPR, Article 1"),
        ("grade", "evidence: GDPR, Article 1"),
    ]
