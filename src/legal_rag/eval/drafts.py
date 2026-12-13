"""Measure how complete the drafted answers are when the right provisions are given.

Usage: python -m legal_rag.eval.drafts   (at most 4 LLM calls per question)

`data/eval/draft_dev.jsonl` guides development: never report it as the final evaluation.
"""

import json
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx
import ollama

from legal_rag.config import load_settings
from legal_rag.corpus.build import read_chunks
from legal_rag.corpus.parse import Chunk
from legal_rag.eval.answers import Fact
from legal_rag.graph.audit import audit_claim, cited_passage
from legal_rag.graph.draft import draft_claims
from legal_rag.llm import JsonModel, OllamaJsonModel
from legal_rag.retrieval.retriever import Passage

QUESTIONS = Path("data/eval/draft_dev.jsonl")


def measure(model: JsonModel, rows: Sequence[dict], chunks: dict[str, Chunk]) -> dict[str, int]:
    """Count the expected facts written, and those written in a claim judged as supported."""
    total = {"facts": 0, "written": 0, "supported": 0, "claims": 0, "claims_supported": 0}
    for row in rows:
        evidence = [Passage(chunks[i], 1.0, chunks[i].text) for i in row["evidence"]]
        facts = [Fact(**fact) for fact in row["facts"]]
        print(f"\n{row['id']} {row['question']}", flush=True)
        texts, proven = [], []
        for claim in draft_claims(model, row["question"], evidence):
            passage = cited_passage(claim, evidence)
            verdict = audit_claim(model, claim, passage)[0].verdict if passage else "no source"
            print(f"  [{verdict}] {claim.text}", flush=True)
            texts.append(claim.text)
            if verdict == "supported":
                proven.append(claim.text)
        missing = [fact.fact for fact in facts if not fact.found_in(" ".join(texts))]
        if missing:
            print(f"  missing: {'; '.join(missing)}")
        total["facts"] += len(facts)
        total["written"] += len(facts) - len(missing)
        total["supported"] += sum(fact.found_in(" ".join(proven)) for fact in facts)
        total["claims"] += len(texts)
        total["claims_supported"] += len(proven)
    return total


def main() -> int:
    try:
        lines = QUESTIONS.read_text("utf-8").splitlines()
        chunks = {chunk.chunk_id: chunk for chunk in read_chunks()}
        rows = [json.loads(line) for line in lines if line.strip()]
        total = measure(OllamaJsonModel(load_settings()), rows, chunks)
    except (OSError, ValueError, httpx.HTTPError, ollama.ResponseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"\nexpected facts written: {total['written']}/{total['facts']}")
    print(f"expected facts in a supported claim: {total['supported']}/{total['facts']}")
    print(f"claims supported: {total['claims_supported']}/{total['claims']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
