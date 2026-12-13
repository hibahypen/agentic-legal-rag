from dataclasses import replace

from fakes import FakeModel, FakeRetriever, passage

from legal_rag.baseline.naive import answer_naively, unproven_figures


def with_text(text):
    found = passage("83")
    return replace(found, chunk=replace(found.chunk, text=text))


FINE = with_text("Fines up to 20 000 000 EUR or up to 4 % of the turnover.")


def test_one_search_and_one_free_answer():
    model = FakeModel(" Text 1 says so. ")
    answer = answer_naively(FakeRetriever({"q": [passage("1")]}), model, "q")
    assert (answer.text, answer.unproven) == ("Text 1 says so.", [])
    assert "[1] GDPR, Article 1\nExcerpt 1" in model.prompts[0]
    assert len(model.prompts) == 1


def test_invented_figure_is_reported():
    answer = "Google was fined €2,000,000 in 2019 under Article 83(5) (Articles 5, 6, 7, and 9)."
    assert unproven_figures(answer, "How much in 2019?", [FINE]) == ["2,000,000"]


def test_figures_of_the_passages_and_references_are_not_reported():
    answer = "Up to EUR 20 million or 4% [4], see Articles 12 to 22 and Regulation 2016/679."
    assert unproven_figures(answer, "", [FINE]) == []
