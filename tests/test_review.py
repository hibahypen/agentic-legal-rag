import pytest
from fakes import REWRITE, FakeModel, FakeRetriever, checked, drafted, passage
from langgraph.types import Command
from pydantic import ValidationError

from legal_rag.config import Settings
from legal_rag.graph.answer import format_answer
from legal_rag.graph.review import EDITED, Review, apply_review, make_checkpointer
from legal_rag.graph.workflow import build_graph

CONFIG = {"configurable": {"thread_id": "1"}}


def paused_graph():
    """Graph stopped on an answer with a supported claim and a partially supported one."""
    model = FakeModel(
        REWRITE, {"answering": [1]}, drafted(1, 1), checked(1), checked(1, "partially_supported")
    )
    retriever = FakeRetriever({"q": [passage("1")]})
    graph = build_graph(retriever, model, Settings(), make_checkpointer())
    graph.invoke({"question": "q"}, CONFIG)
    return graph, model


def resume(review):
    graph, model = paused_graph()
    state = graph.invoke(Command(resume=review), CONFIG)
    assert graph.get_state(CONFIG).next == ()
    assert model.outputs == []  # a review costs no LLM call
    return state


def test_graph_pauses_and_keeps_its_state(recwarn):
    graph, _ = paused_graph()
    snapshot = graph.get_state(CONFIG)
    assert snapshot.next == ("review",)
    assert snapshot.values["outcome"] == "needs_review"
    # The types must survive the checkpoint, otherwise they come back as plain dicts.
    assert snapshot.values["evidence"] == [passage("1")]
    assert snapshot.values["claims"][0].passage == passage("1")
    assert not recwarn


def test_supported_answer_does_not_pause():
    model = FakeModel(REWRITE, {"answering": [1]}, drafted(1), checked(1))
    graph = build_graph(
        FakeRetriever({"q": [passage("1")]}), model, Settings(), make_checkpointer()
    )
    assert graph.invoke({"question": "q"}, CONFIG)["outcome"] == "answered"
    assert graph.get_state(CONFIG).next == ()


def test_approval_keeps_the_automatic_verdict_visible():
    state = resume({"decision": "approve", "comment": "fine"})
    assert (state["outcome"], state["comment"]) == ("answered", "fine")
    assert [claim.verdict for claim in state["claims"]] == ["supported", "partially_supported"]
    text = format_answer(state)
    assert "[supported Approved" not in text
    assert "Approved by a reviewer" in text


def test_edit_drops_unlisted_claims_and_the_verdict_of_changed_ones():
    state = resume({"decision": "edit", "claims": [{"number": 2, "text": "New text."}]})
    (claim,) = state["claims"]
    assert (claim.text, claim.review, claim.quote) == ("New text.", "edited", "")
    assert claim.verdict == "not_checked"
    text = format_answer(state)
    assert f"New text. (GDPR, Article 1) [{EDITED}]" in text
    assert "written by a reviewer" in text
    assert "supported" not in text


def test_unchanged_text_counts_as_approved():
    graph, _ = paused_graph()
    claims = graph.get_state(CONFIG).values["claims"]
    review = Review(decision="edit", claims=[{"number": 1, "text": claims[0].text}])
    (kept,) = apply_review(claims, review)
    assert (kept.review, kept.verdict) == ("approved", "supported")


def test_rejection_gives_no_answer():
    state = resume({"decision": "reject"})
    assert (state["outcome"], state["claims"]) == ("rejected", [])
    assert "Claim" not in format_answer(state)


@pytest.mark.parametrize(
    "review",
    [
        {"decision": "maybe"},
        {"decision": "edit"},
        {"decision": "approve", "claims": [{"number": 1}]},
        {"decision": "edit", "claims": [{"number": 1}, {"number": 1}]},
        {"decision": "edit", "claims": [{"number": 0}]},
        {"decision": "edit", "claims": [{"number": 1, "text": "  "}]},
    ],
)
def test_inconsistent_reviews_are_refused(review):
    with pytest.raises(ValidationError):
        Review.model_validate(review)


def test_unknown_claim_number_is_refused():
    with pytest.raises(ValueError, match="unknown claim number: 3"):
        apply_review([], Review(decision="edit", claims=[{"number": 3}]))
