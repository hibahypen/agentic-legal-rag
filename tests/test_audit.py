import json
from pathlib import Path

import pytest

from legal_rag.corpus.parse import Chunk
from legal_rag.graph.audit import (
    audit_claim,
    misses_fine_alternative,
    numbers,
    unknown_numbers,
)
from legal_rag.graph.draft import DraftClaim, context_texts
from legal_rag.retrieval.retriever import Passage

FINE = (
    "5. Infringements shall be subject to administrative fines up to 20 000 000 EUR, or up to 4 % "
    "of the total worldwide annual turnover, whichever is higher."
)


def make_passage(text: str, excerpt: str = "") -> Passage:
    chunk = Chunk(
        chunk_id="gdpr:art83:par5",
        instrument="GDPR",
        celex="",
        version_date="2016-05-04",
        chapter=None,
        chapter_title=None,
        section=None,
        section_title=None,
        article="83",
        annex=None,
        title="Fines",
        paragraph="5",
        point=None,
        text=text,
    )
    return Passage(chunk, 1.0, excerpt)


class FakeModel:
    def __init__(self, output):
        self.output, self.calls = output, 0

    def generate(self, prompt, schema):
        self.calls += 1
        return self.output if isinstance(self.output, str) else json.dumps(self.output)


def audit(text, passage, output="unused"):
    model = FakeModel(output)
    result, calls = audit_claim(model, DraftClaim(text=text, source=1), passage)
    assert calls == model.calls
    return result, calls


def test_numbers_are_compared_by_value():
    assert numbers("20 000 000 EUR, 4 %") == {20_000_000, 4}
    assert numbers("EUR 20,000,000 or 20 million") == {20_000_000}
    assert numbers("7.5 % and 1 billion") == {7.5, 1_000_000_000}


def test_unknown_numbers():
    passage = make_passage("extended by two further months, within 30 days")
    assert unknown_numbers("Under Article 83(5), 2 months or 30 days", passage) == set()
    assert unknown_numbers("within 72 hours", passage) == {72}


def test_wrong_number_is_refused_without_llm():
    result, calls = audit("The fine is up to 40 million euros.", make_passage(FINE))
    assert (result.verdict, calls) == ("not_supported", 0)
    assert "40,000,000" in result.reason


@pytest.mark.parametrize(
    ("claim", "misses"),
    [
        ("The maximum fine is 20,000,000 EUR.", True),
        ("The fine is up to 4 % of turnover.", True),
        ("The fine is EUR 20 million or 4 % of turnover, whichever is lower.", True),
        ("The fine is EUR 20 million or 4 % of turnover, whichever is higher.", False),
        ("The fine is up to EUR 20 million or 4 % of turnover.", False),
        ("Infringements can lead to a fine.", False),
    ],
)
def test_fine_must_give_both_limits(claim, misses):
    assert misses_fine_alternative(claim, make_passage(FINE)) is misses


def test_incomplete_fine_is_partially_supported_without_llm():
    result, calls = audit("The maximum fine is 20,000,000 EUR.", make_passage(FINE))
    assert (result.verdict, calls) == ("partially_supported", 0)
    # The omitted limit is quoted, so that the reader sees it at once.
    assert result.quote.startswith("up to 20 000 000 EUR, or up to 4 %")
    assert result.quote.endswith("whichever is higher")


def test_verdict_needs_an_exact_quote():
    passage = make_passage("The controller shall notify the breach.")
    exact = {"quote": "controller shall notify", "verdict": "supported"}
    invented = {"quote": "controller must tell", "verdict": "supported"}
    assert audit("It must notify.", passage, exact)[0].verdict == "supported"
    assert audit("It must notify.", passage, invented)[0].verdict == "partially_supported"
    assert audit("It must notify.", passage, invented | {"quote": ""})[0].verdict != "supported"


def test_unusable_check_is_not_supported():
    result, calls = audit("It must notify.", make_passage("Text."), "oops")
    assert (result.verdict, calls) == ("not_supported", 1)


def test_long_context_keeps_short_passages_whole():
    long, short = make_passage("x" * 900, "matched"), make_passage("y" * 100, "other")
    assert context_texts([long, short], limit=2000) == ["x" * 900, "y" * 100]
    assert context_texts([long, short], limit=500) == ["matched", "y" * 100]


def test_labelled_claims_refer_to_distinct_pairs():
    rows = [
        json.loads(line)
        for line in Path("data/eval/audit_claims.jsonl").read_text("utf-8").splitlines()
    ]
    by_chunk: dict[str, list[bool]] = {}
    for row in rows:
        by_chunk.setdefault(row["chunk_id"], []).append(row["supported"])
    assert all(sorted(labels) == [False, True] for labels in by_chunk.values())
