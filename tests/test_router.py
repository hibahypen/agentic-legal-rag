import pytest

from legal_rag.graph.router import Reference, route_question


@pytest.mark.parametrize(
    ("question", "instruments"),
    [
        ("What does consent mean under the GDPR?", ("GDPR",)),
        ("Does Regulation (EU) 2024/1689 ban social scoring?", ("AI Act",)),
        ("How do the AI Act and the GDPR treat sensitive data?", ("GDPR", "AI Act")),
        ("Do deepfakes have to be labelled?", ()),
        ("How does the AI Act relate to the Digital Services Act?", ("AI Act",)),
    ],
)
def test_instruments(question, instruments):
    route = route_question(question)
    assert route.refusal is None
    assert route.instruments == instruments


def test_references():
    route = route_question("Do Article 6(1) and art. 4a apply to annex iii? See Article 6.")
    assert route.references == (
        Reference(article="6"),
        Reference(article="4a"),
        Reference(annex="III"),
    )


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("  ", "empty"),
        ("What does recital 47 of the GDPR say?", "Recitals"),
        ("Does the CCPA allow opting out?", "CCPA is not in the corpus"),
    ],
)
def test_refusals(question, reason):
    assert reason in route_question(question).refusal
