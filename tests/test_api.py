import json

import pytest
from fakes import REWRITE, FakeModel, FakeRetriever, checked, drafted, passage
from fastapi.testclient import TestClient

from legal_rag.api import service as service_module
from legal_rag.api.app import create_app
from legal_rag.api.service import AnswerService
from legal_rag.config import Settings
from legal_rag.graph.answer import NOTICE

SURE = (REWRITE, {"answering": [1]}, drafted(1), checked(1))
UNSURE = (REWRITE, {"answering": [1]}, drafted(1), checked(1, "partially_supported"))
WRONG = (REWRITE, {"answering": [1]}, drafted(1), checked(1, "not_supported"))


class BrokenModel:
    def generate(self, prompt, schema):
        raise ConnectionError("Ollama is not running")


def make_client(*outputs, model=None, check=lambda: None):
    retriever = FakeRetriever({"q": [passage("1")]})
    service = AnswerService(retriever, model or FakeModel(*outputs), Settings())
    client = TestClient(create_app(service, check))
    client.service = service
    return client


def ask(client, question="q"):
    response = client.post("/ask", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


def events(client):
    text = client.post("/ask/stream", json={"question": "q"}).text
    blocks = [block.split("\n") for block in text.strip().split("\n\n")]
    return [
        (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for name, data in blocks
    ]


def stored(client):
    return len(client.service._memory.storage)


def test_supported_answer():
    client = make_client(*SURE)
    answer = ask(client)
    assert (answer["outcome"], answer["llm_calls"], answer["notice"]) == ("answered", 4, NOTICE)
    assert answer["claims"][0]["citation"] == "GDPR, Article 1"
    assert answer["sources"][0]["text"] == "Text 1"
    assert "02016R0679-20160504" in answer["sources"][0]["url"]
    assert [step["node"] for step in answer["steps"]][-2:] == ["draft", "audit"]
    assert answer["markdown"].rstrip().endswith(NOTICE)
    # A finished question leaves nothing in memory.
    assert stored(client) == 0


def test_rewritten_sentence_is_never_returned():
    assert REWRITE["provision"] not in json.dumps(ask(make_client(*UNSURE)))


def test_unsupported_claims_are_not_returned():
    answer = ask(make_client(*WRONG))
    assert (answer["outcome"], answer["claims"]) == ("not_found", [])
    assert "Claim" not in answer["markdown"]


def test_out_of_scope_question():
    answer = ask(make_client(), "What does recital 4 say?")
    assert (answer["outcome"], answer["llm_calls"], answer["sources"]) == ("out_of_scope", 0, [])


def test_review_then_second_review_is_refused():
    client = make_client(*UNSURE)
    answer = ask(client)
    assert (answer["outcome"], stored(client)) == ("needs_review", 1)
    request = {"id": answer["id"], "decision": "approve", "comment": "ok"}
    final = client.post("/resume", json=request).json()
    assert (final["outcome"], final["comment"]) == ("answered", "ok")
    assert final["claims"][0]["review"] == "approved"
    assert [step["node"] for step in final["steps"]][-2:] == ["audit", "review"]
    assert client.post("/resume", json=request).status_code == 404
    assert stored(client) == 0


def test_wrong_review_leaves_the_answer_pending():
    client = make_client(*UNSURE)
    request = {"id": ask(client)["id"], "decision": "edit", "claims": [{"number": 5}]}
    assert client.post("/resume", json=request).status_code == 422
    request["claims"] = [{"number": 1, "text": "Better."}]
    assert client.post("/resume", json=request).json()["claims"][0]["text"] == "Better."


def test_oldest_pending_answer_is_dropped(monkeypatch):
    monkeypatch.setattr(service_module, "MAX_PENDING", 1)
    client = make_client(*UNSURE, *UNSURE)
    first, second = ask(client)["id"], ask(client)["id"]
    codes = [
        client.post("/resume", json={"id": i, "decision": "reject"}).status_code
        for i in (first, second)
    ]
    assert codes == [404, 200]


def test_stream_sends_steps_then_the_answer():
    received = events(make_client(*SURE))
    # The sources are known before the answer is written.
    assert [name for name, _ in received] == ["step"] * 4 + ["evidence"] + ["step"] * 2 + ["answer"]
    steps = [data for name, data in received if name == "step"]
    assert [(step["node"], step["summary"]) for step in steps] == [
        ("route", "GDPR and AI Act"),
        ("rewrite", "Legal terms"),
        ("retrieve", "1 passage read"),
        ("grade", "1 kept"),
        ("draft", "1 statement"),
        ("audit", "1 of 1 proven"),
    ]
    assert steps[2]["found"] == ["GDPR, Article 1"]
    assert received[4][1]["sources"][0]["citation"] == "GDPR, Article 1"
    assert received[-1][1]["outcome"] == "answered"


def test_model_failure_is_reported_and_frees_the_service():
    client = make_client(model=BrokenModel())
    for _ in range(2):
        response = client.post("/ask", json={"question": "q"})
        assert (response.status_code, stored(client)) == (503, 0)
        assert "Ollama is not running" in response.json()["detail"]
    name, data = events(client)[-1]
    assert (name, "Ollama is not running" in data["detail"]) == ("error", True)


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_invalid_questions_are_refused(question):
    assert make_client().post("/ask", json={"question": question}).status_code == 422


def test_health():
    def down():
        raise ConnectionError("refused")

    assert make_client().get("/health").json()["status"] == "ok"
    assert make_client(check=down).get("/health").json() == {
        "status": "unavailable",
        "detail": "Ollama: refused",
    }


def test_baseline_reports_figures_without_proof():
    client = make_client("You have 72 hours under Article 33.")
    answer = client.post("/baseline", json={"question": "q"}).json()
    assert answer == {
        "text": "You have 72 hours under Article 33.",
        "sources": ["GDPR, Article 1"],
        "unproven": ["72"],
    }
