import json
import re
from dataclasses import replace

import pytest
from fakes import FakeModel, drafted, passage

from legal_rag.corpus.build import CHUNKS_PATH, read_chunks
from legal_rag.eval.answers import Fact
from legal_rag.eval.drafts import QUESTIONS, measure
from legal_rag.graph.draft import DraftClaim, closest_source, draft_claims


def texts(output):
    return [c.text for c in draft_claims(FakeModel(output), "q", [passage("1")])]


def test_claims_follow_the_order_of_the_fields():
    assert texts(drafted(1, 1, 1)) == ["Claim x.", "Claim xx.", "Claim xxx."]
    assert texts(drafted(1)) == ["Claim x."]


def test_repeated_claims_and_remarks_on_the_passages_are_dropped():
    output = drafted(1, 1, 1)
    output["conditions"]["text"] = output["answer"]["text"]
    output["exceptions"]["text"] = "There are no exceptions mentioned in the passage."
    assert texts(output) == ["Claim x."]


def test_conditions_without_an_answer_are_not_an_answer():
    output = drafted(1, 1)
    output["answer"]["text"] = " "
    assert texts(output) == []


def test_claim_close_to_another_passage_is_attached_to_it():
    rule, exception = passage("1"), passage("2")
    evidence = [
        replace(rule, chunk=replace(rule.chunk, text="The controller shall erase the data.")),
        replace(exception, chunk=replace(exception.chunk, text="Public bodies are exempt.")),
    ]

    def source(text, cited):
        return closest_source(DraftClaim(text=text, source=cited), evidence).source

    assert source("Public bodies are exempt from it.", 1) == 2
    assert source("The controller must erase the data.", 1) == 1
    assert source("Nothing in common.", 1) == 1
    # A passage that does not exist is not corrected: the audit refuses the claim.
    assert source("Public bodies are exempt.", 9) == 9


def test_measure_counts_written_and_supported_facts():
    row = {
        "id": "w1",
        "question": "q",
        "evidence": ["GDPR:1"],
        "facts": [{"fact": f, "pattern": p} for f, p in (("a", "x\\."), ("b", "xx"), ("c", "z"))],
    }
    unsure = {"quote": "Text 1", "verdict": "partially_supported"}
    model = FakeModel(drafted(1, 1), {"quote": "Text 1", "verdict": "supported"}, unsure)
    assert measure(model, [row], {"GDPR:1": passage("1").chunk}) == {
        "facts": 3,
        "written": 2,
        "supported": 1,
        "claims": 2,
        "claims_supported": 1,
    }


@pytest.mark.skipif(not CHUNKS_PATH.exists(), reason="the corpus is not built")
def test_expected_facts_are_in_the_law_and_not_in_the_question():
    chunks = {chunk.chunk_id: chunk.text for chunk in read_chunks()}
    for line in QUESTIONS.read_text("utf-8").splitlines():
        row = json.loads(line)
        law = re.sub(r"\s+", " ", " ".join(chunks[i] for i in row["evidence"]))
        for fact in (Fact(**fact) for fact in row["facts"]):
            assert fact.found_in(law), (row["id"], fact.fact)
            assert not fact.found_in(row["question"]), (row["id"], fact.fact)
