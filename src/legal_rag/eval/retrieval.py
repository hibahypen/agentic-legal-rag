"""Compare dense, sparse and hybrid retrieval on questions with known relevant chunks.

Usage: python -m legal_rag.eval.retrieval
"""

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from langchain_qdrant import RetrievalMode

from legal_rag.config import load_settings
from legal_rag.retrieval.factory import open_retriever
from legal_rag.retrieval.retriever import LegalRetriever

QUESTIONS_DIR = Path("data/eval")
RESULTS_DIR = Path("results")
# "dev" questions are used to find and fix problems, "check" questions to confirm a change.
QUESTION_SETS = ("dev", "check")


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    relevant: tuple[str, ...]


def read_questions(path: Path) -> list[Question]:
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    return [Question(row["id"], row["question"], tuple(row["relevant"])) for row in rows]


def recall(found: Sequence[str], relevant: Sequence[str]) -> float:
    """Share of the relevant chunks that were found."""
    return len(set(found) & set(relevant)) / len(relevant)


def reciprocal_rank(found: Sequence[str], relevant: Sequence[str]) -> float:
    """1 / rank of the first relevant chunk, 0 if none was found."""
    return next((1 / rank for rank, item in enumerate(found, 1) if item in relevant), 0.0)


def evaluate(
    retriever: LegalRetriever, questions: Sequence[Question], mode: RetrievalMode
) -> dict[str, tuple[float, float]]:
    """Return {question id: (recall, reciprocal rank)} for one retrieval mode."""
    scores = {}
    for question in questions:
        found = [p.chunk.chunk_id for p in retriever.search(question.question, mode=mode)]
        scores[question.id] = (
            recall(found, question.relevant),
            reciprocal_rank(found, question.relevant),
        )
    return scores


def report(
    name: str,
    questions: Sequence[Question],
    scores: dict[str, dict[str, tuple[float, float]]],
    k: int,
) -> str:
    """Markdown summary, then the recall of each question."""
    lines = [
        f"# Retrieval on the {name} questions",
        "",
        f"{len(questions)} questions, {k} passages retrieved. These questions guide "
        "development, so the figures are not a final evaluation.",
        "",
        f"| Mode | Recall@{k} | MRR | Questions with everything found |",
        "|---|---|---|---|",
    ]
    for mode, by_question in scores.items():
        recalls = [score[0] for score in by_question.values()]
        ranks = [score[1] for score in by_question.values()]
        complete = sum(value == 1 for value in recalls)
        lines.append(
            f"| {mode} | {sum(recalls) / len(recalls):.2f} | {sum(ranks) / len(ranks):.2f} "
            f"| {complete}/{len(recalls)} |"
        )
    lines += ["", f"| Question | {' | '.join(scores)} |", "|---|" + "---|" * len(scores)]
    for question in questions:
        cells = " | ".join(f"{by_question[question.id][0]:.1f}" for by_question in scores.values())
        lines.append(f"| {question.question} | {cells} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    try:
        settings = load_settings()
        sets = {
            name: read_questions(QUESTIONS_DIR / f"retrieval_{name}.jsonl")
            for name in QUESTION_SETS
        }
        reports = {}
        with open_retriever(settings) as retriever:
            for name, questions in sets.items():
                scores = {
                    mode.value: evaluate(retriever, questions, mode) for mode in RetrievalMode
                }
                reports[name] = report(name, questions, scores, settings.retriever_k)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in reports.items():
        (RESULTS_DIR / f"retrieval_{name}.md").write_text(text, "utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
