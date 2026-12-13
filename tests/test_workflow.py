import json

import pytest

from legal_rag.config import Settings
from legal_rag.corpus.parse import Chunk
from legal_rag.graph.answer import NOTICE, format_answer
from legal_rag.graph.headings import matching_headings
from legal_rag.graph.prompts import Rewrite, grade_prompt, rewrite_prompt
from legal_rag.graph.trace import describe
from legal_rag.graph.workflow import NOT_FOUND, build_graph, interleave
from legal_rag.llm import ask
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

    def search(self, query, k=None, instrument=None, article=None, annex=None):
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
    return build_graph(retriever, model, Settings(**settings)).invoke({"question": question})


def articles(passages):
    return [p.chunk.article for p in passages]


def drafted(*sources):
    return {
        "claims": [
            {"text": "Claim " + "x" * n + ".", "source": s} for n, s in enumerate(sources, 1)
        ]
    }


def checked(article, verdict="supported"):
    return {"quote": f"Text {article}", "verdict": verdict}


REWRITE = {"titles": [], "provision": "invented sentence"}
NO_CLAIM = {"claims": []}


def test_search_uses_the_question_and_its_rewritten_form():
    retriever = FakeRetriever(
        {"q": [passage("1")], "invented sentence": [passage("1"), passage("17")]}
    )
    model = FakeModel(REWRITE, {"answering": [2]}, drafted(1), checked(17))
    state = run(retriever, model)
    assert state["outcome"] == "answered"
    assert articles(state["passages"]) == ["1", "17"]
    assert articles(state["evidence"]) == ["17"]
    assert state["llm_calls"] == 4
    # The rewritten text may be false: it only serves to search and must not reach later prompts.
    assert not any("invented sentence" in prompt for prompt in model.prompts[1:])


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


@pytest.mark.parametrize("bad", ["oops", {"titles": ["Unknown"], "provision": " "}])
def test_unusable_rewrite_falls_back_to_the_question(bad):
    retriever = FakeRetriever({"q": [passage("1")]})
    state = run(retriever, FakeModel(bad, {"answering": [1]}, drafted(1), checked(1)))
    assert state["queries"] == ["q"]
    assert state["outcome"] == "answered"


def test_off_topic_questions_use_no_llm_and_no_search():
    retriever = FakeRetriever({}, similarity=0.5)
    state = run(retriever, FakeModel(), question="How do I bake bread?")
    assert (state["outcome"], state["llm_calls"], retriever.calls) == ("out_of_scope", 0, [])


def test_low_similarity_does_not_refuse_a_named_instrument():
    question = "GDPR bread?"
    retriever = FakeRetriever({question: [passage("1")]}, similarity=0.1)
    state = run(retriever, FakeModel(REWRITE, {"answering": [1]}, NO_CLAIM), question=question)
    assert articles(state["evidence"]) == ["1"]


def test_both_instruments_are_searched_separately():
    question = "Compare the GDPR and the AI Act"
    found = [passage("1"), passage("2"), passage("3"), passage("9", "AI Act")]
    state = run(
        FakeRetriever({question: found}),
        FakeModel(REWRITE, {"answering": [2]}, NO_CLAIM),
        question=question,
        retriever_k=3,
    )
    assert articles(state["passages"]) == ["1", "9", "2"]
    assert articles(state["evidence"]) == ["9"]


def test_named_article_is_searched_first_without_excluding_others():
    question = "What is the fine for breaching Article 5 of the GDPR?"
    retriever = FakeRetriever({question: [passage("83"), passage("5")]})
    state = run(retriever, FakeModel(REWRITE, {"answering": [2]}, NO_CLAIM), question=question)
    assert (question, "GDPR", "5", None) in retriever.calls
    assert articles(state["passages"]) == ["5", "83"]


def test_articles_with_a_chosen_title_are_searched():
    retriever = FakeRetriever({"q": [passage("1"), passage("2"), passage("17")]})
    rewrite = {"titles": ["Right to erasure"], "provision": ""}
    state = run(retriever, FakeModel(rewrite, {"answering": [2]}, NO_CLAIM), retriever_k=2)
    assert ("q", "GDPR", "17", None) in retriever.calls
    assert articles(state["passages"]) == ["1", "17"]


def test_titles_are_matched_despite_small_copying_mistakes():
    definitions = [HEADINGS[0], HEADINGS[2]]
    assert matching_headings(["right to erasure ", "Definition"], HEADINGS) == [
        HEADINGS[1],
        *definitions,
    ]
    assert matching_headings(["Definitions"], HEADINGS, ["AI Act"]) == [HEADINGS[2]]
    assert matching_headings(["AI Act 60", ""], HEADINGS) == []


def test_rewrite_prompt_lists_titles_by_instrument():
    prompt = rewrite_prompt("Why?", HEADINGS)
    assert "GDPR:\nDefinitions\nRight to erasure\n\nAI Act:\nDefinitions\nHigh-risk" in prompt


def test_answer_is_refused_when_no_claim_is_supported():
    retriever = FakeRetriever({"q": [passage("1")]})
    model = FakeModel(REWRITE, {"answering": [1]}, drafted(1), checked(1, "not_supported"))
    state = run(retriever, model)
    assert (state["outcome"], len(state["claims"])) == ("not_found", 1)
    assert "Claim" not in format_answer(state)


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


def test_every_claim_is_audited_against_its_own_source():
    retriever = FakeRetriever({"q": [passage("1"), passage("2")]})
    model = FakeModel(
        REWRITE,
        {"answering": [1, 2]},
        drafted(2, 1, 9),
        checked(2),
        checked(1, "partially_supported"),
    )
    state = run(retriever, model)
    assert [claim.verdict for claim in state["claims"]] == [
        "supported",
        "partially_supported",
        "not_supported",
    ]
    assert "Text 2" in model.prompts[3] and "Text 1" not in model.prompts[3]
    assert state["claims"][2].passage is None
    assert state["outcome"] == "needs_review"
    # The claim with an invented source is refused by a rule, without an LLM call.
    assert (state["llm_calls"], model.outputs) == (5, [])


def test_at_most_six_llm_calls():
    retriever = FakeRetriever({"q": [passage("1")]})
    model = FakeModel(REWRITE, {"answering": [1]}, drafted(1, 1, 1, 1, 1), *[checked(1)] * 3)
    state = run(retriever, model)
    assert (len(state["claims"]), state["llm_calls"]) == (3, 6)


@pytest.mark.parametrize("draft", [NO_CLAIM, "oops", {"claims": [{"text": " ", "source": 1}]}])
def test_no_usable_claim_is_not_found(draft):
    retriever = FakeRetriever({"q": [passage("1")]})
    state = run(retriever, FakeModel(REWRITE, {"answering": [1]}, draft))
    assert (state["outcome"], state["message"], state["claims"]) == ("not_found", NOT_FOUND, [])


def test_formatted_answer():
    retriever = FakeRetriever({"q": [passage("1")]})
    model = FakeModel(
        REWRITE, {"answering": [1]}, drafted(1, 1), checked(1), checked(1, "not_supported")
    )
    text = format_answer(run(retriever, model))
    assert "## Conclusion\n\nClaim x. (GDPR, Article 1) [supported]" in text
    assert "- Claim xx. (GDPR, Article 1) [not supported: " in text
    assert '- GDPR, Article 1, Title 1: "Text 1"' in text
    assert "GDPR as of 2016-05-04" in text
    assert "not fully supported" in text
    assert text.rstrip().endswith(NOTICE)


def test_formatted_refusal():
    state = run(FakeRetriever({}), FakeModel(), question="What does recital 4 say?")
    assert format_answer(state) == (
        f"Recitals are not in the corpus, only articles and annexes.\n\n{NOTICE}"
    )


def test_trace_describes_each_step():
    retriever = FakeRetriever({"q": [passage("1")]})
    graph = build_graph(
        retriever, FakeModel(REWRITE, {"answering": [1]}, drafted(1), checked(1)), Settings()
    )
    steps = [
        (node, describe(node, update))
        for step in graph.stream({"question": "q"}, stream_mode="updates")
        for node, update in step.items()
    ]
    assert steps == [
        ("route", "search in all texts"),
        ("rewrite", "search with ['invented sentence'], in articles []"),
        ("retrieve", "GDPR, Article 1"),
        ("grade", "evidence: GDPR, Article 1"),
        ("draft", "claims: 1"),
        ("audit", "answered (supported)"),
    ]
