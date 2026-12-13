import pytest
from fakes import REWRITE, FakeModel, FakeRetriever, checked, drafted, passage

from legal_rag.config import Settings
from legal_rag.graph.answer import format_answer
from legal_rag.graph.language import is_french, translate
from legal_rag.graph.trace import describe
from legal_rag.graph.workflow import UNTRANSLATED, build_graph

FRENCH = "Puis-je demander la suppression de mes données ?"


@pytest.mark.parametrize(
    "text",
    [
        FRENCH,
        "Puis-je demander a une entreprise de supprimer mes donnees ?",
        "Qu'est-ce que le consentement ?",
        "Quelle est l'amende maximale du RGPD ?",
    ],
)
def test_french_is_recognised(text):
    assert is_french(text)


@pytest.mark.parametrize(
    "text",
    [
        "Can I ask a company to delete my data?",
        "What does the AI Act say about deepfakes?",
        "Article 5 GDPR",
        "CNIL fines on Google",
        "q",
    ],
)
def test_english_is_not_translated(text):
    assert not is_french(text)


def test_names_are_translated_by_rule():
    model = FakeModel({"english": "What is the GDPR?"})
    assert translate(model, "Qu'est-ce que le RGPD ?") == "What is the GDPR?"
    assert "Question: Qu'est-ce que le GDPR ?" in model.prompts[0]


@pytest.mark.parametrize("output", ["oops", {"english": " "}, {"english": "What is Article 71?"}])
def test_unusable_translation_is_refused(output):
    question = "Que dit l'article 17 ?"
    state = build_graph(FakeRetriever({}), FakeModel(output), Settings()).invoke(
        {"question": question}
    )
    assert (state["outcome"], state["message"]) == ("out_of_scope", UNTRANSLATED)
    assert state["llm_calls"] == 1


def test_every_step_reads_the_translation():
    english = "Can I have my data erased?"
    retriever = FakeRetriever({english: [passage("17")]})
    model = FakeModel({"english": english}, REWRITE, {"answering": [1]}, drafted(1), checked(17))
    graph = build_graph(retriever, model, Settings())
    state = graph.invoke({"question": FRENCH})
    assert (state["outcome"], state["llm_calls"]) == ("answered", 5)
    assert (state["question"], state["english"]) == (FRENCH, english)
    assert not any(FRENCH in prompt for prompt in model.prompts[1:])
    assert describe("route", state).startswith(f"translated: {english}")


def test_relevant_passages_left_out_are_reported():
    model = FakeModel(REWRITE, {"answering": [1, 2]}, drafted(1), checked(1))
    retriever = FakeRetriever({"q": [passage("1"), passage("17")]})
    state = build_graph(retriever, model, Settings()).invoke({"question": "q"})
    assert "not used in this answer: GDPR, Article 17." in format_answer(state)
