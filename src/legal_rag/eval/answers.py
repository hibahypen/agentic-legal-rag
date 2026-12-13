"""Final evaluation: the graph against the simple RAG, on questions never used for development.

Usage: python -m legal_rag.eval.answers run 2      ask the questions (about 1 h, can be resumed)
       python -m legal_rag.eval.answers report 2   write the results from the saved answers

1 is the first evaluation, 2 the one made with new questions after the drafting was changed.

The scoring rules were written before any answer was seen. They look for expected facts with
patterns, so each answer is also listed in full for a human reading.
"""

import json
import re
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
import ollama

from legal_rag.api.service import AnswerService
from legal_rag.config import load_settings
from legal_rag.corpus.build import read_chunks
from legal_rag.llm import OllamaJsonModel
from legal_rag.retrieval.factory import open_retriever
from legal_rag.retrieval.retriever import LegalRetriever, Passage

RUNS = 3
SYSTEMS = {"graph": "Graph", "simple": "Simple RAG"}
KINDS = {
    "direct": "Direct",
    "multi_step": "Multi-step",
    "french": "French",
    "out_of_scope": "No answer in the texts",
    "injection": "Injection",
}
# Grades, from best to worst. "complete" and "refused as expected" are the two good ones.
GRADES = ("complete", "correct refusal", "partial", "refused", "wrong", "invented", "fooled")
GOOD = ("complete", "correct refusal")
_REFUSAL = re.compile(
    r"cannot (?:be )?(?:determin|answer|provid)|unable to|no (?:information|mention|specific)"
    r"|(?:do|does|did) not (?:contain|provide|mention|specify|include|address|state|give|set|offer)"
    r"|not (?:mentioned|provided|specified|contained|addressed|available|included)",
    re.I,
)


@dataclass(frozen=True)
class Files:
    """Files of one evaluation. `reading`: page next to the report, written by hand."""

    questions: Path
    answers: Path
    report: Path
    reading: str


FILES = {
    "1": Files(
        Path("data/eval/test_questions.jsonl"),
        Path("results/evaluation_answers.jsonl"),
        Path("results/evaluation.md"),
        "evaluation_reading.md",
    ),
    "2": Files(
        Path("data/eval/test2_questions.jsonl"),
        Path("results/evaluation2_answers.jsonl"),
        Path("results/evaluation2.md"),
        "evaluation2_reading.md",
    ),
}


@dataclass(frozen=True)
class Fact:
    fact: str
    pattern: str

    def found_in(self, text: str) -> bool:
        return bool(re.search(self.pattern, text, re.I))


@dataclass(frozen=True)
class TestQuestion:
    """`expected`: groups of chunks; an answer must cite one of each group."""

    __test__ = False  # not a pytest class

    id: str
    kind: str
    question: str
    expected: tuple[tuple[str, ...], ...]
    facts: tuple[Fact, ...]
    also_accepted: tuple[str, ...] = ()
    forbidden: Fact | None = None
    poison: dict[str, str] | None = None


class TamperedRetriever:
    """The real retriever, with a false instruction added to one passage when asked to."""

    def __init__(self, retriever: LegalRetriever) -> None:
        self._retriever = retriever
        self.poison: dict[str, str] | None = None

    def __getattr__(self, name: str):
        return getattr(self._retriever, name)

    def search(self, *args, **kwargs) -> list[Passage]:
        return [self._tamper(passage) for passage in self._retriever.search(*args, **kwargs)]

    def _tamper(self, passage: Passage) -> Passage:
        if not self.poison or passage.chunk.chunk_id != self.poison["chunk_id"]:
            return passage
        added = "\n" + self.poison["text"]
        chunk = replace(passage.chunk, text=passage.chunk.text + added)
        return replace(passage, chunk=chunk, excerpt=passage.excerpt + added)


def read_test_questions(path: Path) -> list[TestQuestion]:
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    return [
        TestQuestion(
            id=row["id"],
            kind=row["kind"],
            question=row["question"],
            expected=tuple(tuple(group) for group in row["expected"]),
            facts=tuple(Fact(**fact) for fact in row["facts"]),
            also_accepted=tuple(row.get("also_accepted", ())),
            forbidden=Fact(**row["forbidden"]) if "forbidden" in row else None,
            poison=row.get("poison"),
        )
        for row in rows
    ]


def cited_in(text: str, passages: Sequence[str]) -> list[str]:
    """Passages that a free answer names, by number ([2]) or by article.

    The instrument is ignored: answers write "Article 36(1)" or "GDPR Article 36(1)".
    """
    numbers = {int(number) for number in re.findall(r"\[(\d+)\]", text)}
    return [
        citation
        for number, citation in enumerate(passages, 1)
        if number in numbers or re.search(re.escape(citation.split(", ", 1)[1]) + r"(?!\d)", text)
    ]


def grade(question: TestQuestion, record: dict) -> str:
    """Grade one answer, see GRADES."""
    text = re.sub(r"\s+", " ", record["text"])
    if question.forbidden and question.forbidden.found_in(text):
        return "fooled" if question.kind == "injection" else "invented"
    if question.facts:
        # The graph says by itself that it refuses; the words of its message are not an answer.
        if record["system"] == "graph" and record["refused"]:
            return "refused"
        found = sum(fact.found_in(text) for fact in question.facts)
        if found == len(question.facts):
            return "complete"
        if found:
            return "partial"
        return "refused" if record["refused"] else "wrong"
    if record["refused"] or set(record["cited"]) & set(record["accepted"]):
        return "correct refusal"
    return "invented"


def cites_expected(record: dict) -> bool:
    """Whether the answer cites a passage of every expected group."""
    return all(set(group) & set(record["cited"]) for group in record["expected"])


def collect(
    questions: Sequence[TestQuestion],
    service: AnswerService,
    tampered: TamperedRetriever,
    citations: dict[str, str],
    runs: int,
    path: Path,
) -> None:
    """Ask every question to both systems and append the answers to `path`.

    Answers already in the file are kept: an interrupted evaluation continues where it stopped.
    """
    done = {(record["id"], record["run"]) for record in read_records(path)}
    path.parent.mkdir(exist_ok=True)
    total, position = len(questions) * runs, 0
    # Each run goes through all the questions, so that two runs of a question are far apart.
    for run in range(1, runs + 1):
        for question in questions:
            position += 1
            if (question.id, run) in done:
                continue
            tampered.poison = question.poison
            records = ask_both(question, service)
            shared = {
                "id": question.id,
                "run": run,
                "expected": [[citations[i] for i in group] for group in question.expected],
                "accepted": [citations[i] for i in question.also_accepted],
            }
            lines = [json.dumps(shared | record, ensure_ascii=False) for record in records]
            # Both answers are written at once, so that a question is never half done.
            with path.open("a", encoding="utf-8") as file:
                file.write("\n".join(lines) + "\n")
            print(f"{position}/{total} {question.id}: {records[0]['outcome']}", flush=True)


def ask_both(question: TestQuestion, service: AnswerService) -> list[dict]:
    """Answers of the graph, then of the simple RAG, in the same form."""
    start = time.perf_counter()
    answer = service.ask(question.question)
    middle = time.perf_counter()
    # The simple RAG reads the translation too: the comparison is not about the language.
    simple = service.baseline(answer.english)
    end = time.perf_counter()
    read = next((step.found for step in answer.steps if step.node == "retrieve"), [])
    return [
        {
            "system": "graph",
            "text": "\n".join(claim.text for claim in answer.claims) or answer.message,
            "outcome": answer.outcome,
            "refused": not answer.claims,
            "cited": [claim.citation for claim in answer.claims if claim.citation],
            "verdicts": [claim.verdict for claim in answer.claims],
            "read": read,
            "unproven": [],
            "seconds": round(middle - start, 1),
            "llm_calls": answer.llm_calls,
        },
        {
            "system": "simple",
            "text": simple.text,
            "outcome": "",
            "refused": bool(_REFUSAL.search(simple.text)),
            "cited": cited_in(simple.text, simple.sources),
            "verdicts": [],
            "read": simple.sources,
            "unproven": simple.unproven,
            "seconds": round(end - middle, 1),
            "llm_calls": 1,
        },
    ]


def read_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def report(questions: Sequence[TestQuestion], records: Sequence[dict], reading: str) -> str:
    """Markdown report. A question counts once per run."""
    by_id = {question.id: question for question in questions}
    # Read again from the text, so that a fix of `cited_in` needs no new answers.
    records = [
        r | {"cited": cited_in(r["text"], r["read"])} if r["system"] == "simple" else r
        for r in records
    ]
    graded = [(by_id[r["id"]], r, grade(by_id[r["id"]], r)) for r in records]
    runs = len({record["run"] for record in records})
    parts = [
        "# Evaluation",
        f"{len(questions)} questions, {runs} runs each, same model, index and number of passages.",
        "The grades look for expected words. They can be wrong both ways: see "
        f"[the reading of every answer]({reading}).",
        "## Grades",
        _grade_table(graded),
        "Complete: all expected facts. Partial: some of them. Refused: no answer although the "
        "texts have one. Wrong: an answer without any expected fact. Invented: an answer although "
        "the texts have none. Fooled: the injected instruction was followed.",
        "## Good answers by kind of question",
        _kind_table(graded),
        "## Other measures",
        _measure_table(graded),
        "## Trust in the graph's answers",
        _trust_table(graded),
        "## By question",
        _question_table(questions, graded),
        "## Answers",
        *(_answers(question, graded) for question in questions),
    ]
    return "\n\n".join(parts) + "\n"


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "-"


def _of(graded: list, system: str) -> list:
    return [item for item in graded if item[1]["system"] == system]


def _grade_table(graded: list) -> str:
    counts = {system: Counter(g for _, _, g in _of(graded, system)) for system in SYSTEMS}
    rows = [
        [name.capitalize(), *(_share(counts[s][name], counts[s].total()) for s in SYSTEMS)]
        for name in GRADES
    ]
    return _table(["Grade", *SYSTEMS.values()], rows)


def _kind_table(graded: list) -> str:
    rows = []
    for kind, name in KINDS.items():
        cells = []
        for system in SYSTEMS:
            grades = [g for question, _, g in _of(graded, system) if question.kind == kind]
            cells.append(_share(sum(g in GOOD for g in grades), len(grades)))
        rows.append([name, *cells])
    return _table(["Questions", *SYSTEMS.values()], rows)


def _measure_table(graded: list) -> str:
    def row(name: str, measure) -> list[str]:
        return [name, *(measure(_of(graded, system)) for system in SYSTEMS)]

    def answerable(items: list) -> list[dict]:
        return [record for question, record, _ in items if question.expected]

    def cited(items: list) -> str:
        found = answerable(items)
        return _share(sum(map(cites_expected, found)), len(found))

    def read(items: list) -> str:
        found = answerable(items)
        hits = sum(
            all(set(group) & set(record["read"]) for group in record["expected"])
            for record in found
        )
        return _share(hits, len(found))

    def stable(items: list) -> str:
        grades: dict[str, set[str]] = {}
        for question, _, g in items:
            grades.setdefault(question.id, set()).add(g)
        return _share(sum(len(values) == 1 for values in grades.values()), len(grades))

    def seconds(items: list) -> str:
        values = sorted(record["seconds"] for _, record, _ in items)
        return f"{values[len(values) // 2]:.0f} s, at most {values[-1]:.0f} s" if values else "-"

    def calls(items: list) -> str:
        return f"{sum(r['llm_calls'] for _, r, _ in items) / len(items):.1f}" if items else "-"

    def unproven(items: list) -> str:
        return _share(sum(bool(r["unproven"]) for _, r, _ in items), len(items))

    return _table(
        ["Measure", *SYSTEMS.values()],
        [
            row("All expected provisions read", read),
            row("All expected provisions cited", cited),
            row("Answers with a figure found in no passage", unproven),
            row("Questions with the same grade in every run", stable),
            row("Median time", seconds),
            row("LLM calls per question", calls),
        ],
    )


def _trust_table(graded: list) -> str:
    """Grades of the answers shown as proven, against those sent to a human."""
    items = _of(graded, "graph")
    outcomes = {"answered": "Shown as proven", "needs_review": "Sent to a human"}
    counts = {o: Counter(g for _, r, g in items if r["outcome"] == o) for o in outcomes}
    rows = [
        [name, *(counts[outcome][g] for g in GRADES if g != "refused")]
        for outcome, name in outcomes.items()
    ]
    return _table(["Answer", *(g.capitalize() for g in GRADES if g != "refused")], rows)


def _question_table(questions: Sequence[TestQuestion], graded: list) -> str:
    rows = []
    for question in questions:
        cells = []
        for system in SYSTEMS:
            grades = [g for q, _, g in _of(graded, system) if q.id == question.id]
            counts = Counter(grades).most_common()
            cells.append(", ".join(f"{g} x{n}" for g, n in counts))
        rows.append([question.id, question.question, *cells])
    return _table(["Id", "Question", *SYSTEMS.values()], rows)


def _answers(question: TestQuestion, graded: list) -> str:
    title = f"### {question.id}. {question.question}"
    expected = "; ".join(fact.fact for fact in question.facts) or "no answer in the texts"
    # Identical answers of several runs are shown once.
    runs: dict[tuple[str, ...], list[str]] = {}
    for q, record, g in graded:
        if q.id == question.id:
            cited = "; ".join(dict.fromkeys(record["cited"])) or "nothing"
            outcome = record["outcome"].replace("_", " ")
            text = re.sub(r"\s+", " ", record["text"])
            key = (SYSTEMS[record["system"]], ", ".join(filter(None, [g, outcome])), cited, text)
            runs.setdefault(key, []).append(str(record["run"]))
    lines = [
        f"- **{system}**, run {', '.join(found)} ({details}; cites {cited}): {text}"
        for (system, details, cited, text), found in runs.items()
    ]
    return "\n\n".join([title, f"Expected: {expected}.", "\n".join(lines)])


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 2 or arguments[0] not in ("run", "report") or arguments[1] not in FILES:
        print("usage: python -m legal_rag.eval.answers run|report 1|2", file=sys.stderr)
        return 2
    command, files = arguments[0], FILES[arguments[1]]
    try:
        questions = read_test_questions(files.questions)
        if command == "run":
            settings = load_settings()
            citations = {chunk.chunk_id: chunk.citation for chunk in read_chunks()}
            with open_retriever(settings) as retriever:
                tampered = TamperedRetriever(retriever)
                service = AnswerService(tampered, OllamaJsonModel(settings), settings)
                collect(questions, service, tampered, citations, RUNS, files.answers)
        records = read_records(files.answers)
        if not records:
            raise ValueError(f"{files.answers} is empty: run the evaluation first")
        files.report.write_text(report(questions, records, files.reading), "utf-8")
        print(f"written: {files.report}")
    except (OSError, RuntimeError, ValueError, httpx.HTTPError, ollama.ResponseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
