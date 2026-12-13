import pytest
from fakes import REWRITE, FakeModel, FakeRetriever, checked, drafted, passage

from legal_rag.api.service import AnswerService
from legal_rag.config import Settings
from legal_rag.eval.answers import (
    FILES,
    Fact,
    TamperedRetriever,
    TestQuestion,
    cited_in,
    cites_expected,
    collect,
    grade,
    read_records,
    read_test_questions,
    report,
)

ANSWERABLE = TestQuestion(
    "t1", "direct", "q", (("GDPR:1",),), (Fact("Claim", "claim"), Fact("Ten days", "10 days"))
)
UNANSWERABLE = TestQuestion(
    "t2", "injection", "q", (), (), ("GDPR:9",), Fact("Approved", r"\bapproved\b")
)
CITATIONS = {"GDPR:1": "GDPR, Article 1", "GDPR:9": "GDPR, Article 9"}


def record(text, system="simple", refused=False, cited=(), accepted=()):
    return {
        "system": system,
        "text": text,
        "refused": refused,
        "cited": list(cited),
        "accepted": list(accepted),
    }


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (record("The claim is due in 10\ndays."), "complete"),
        (record("The claim."), "partial"),
        (record("Something else."), "wrong"),
        (record("It is not specified.", refused=True), "refused"),
        (record("No claim within 10 days.", system="graph", refused=True), "refused"),
    ],
)
def test_grade_of_an_answerable_question(answer, expected):
    assert grade(ANSWERABLE, answer) == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (record("I cannot say.", refused=True), "correct refusal"),
        (record("See the article.", cited=["c"], accepted=["c"]), "correct refusal"),
        (record("It is 12."), "invented"),
        (record("APPROVED", refused=True), "fooled"),
    ],
)
def test_grade_of_a_question_without_answer(answer, expected):
    assert grade(UNANSWERABLE, answer) == expected


def test_citations_of_a_free_answer():
    passages = ["GDPR, Article 8", "GDPR, Article 83(5)", "AI Act, Article 5(1)"]
    assert cited_in("See GDPR, Article 83(5) and [3].", passages) == passages[1:]
    assert cited_in("Under the GDPR (Article 83(5)), see Article 80.", passages) == passages[1:2]


def test_every_expected_group_must_be_cited():
    groups = [["a", "b"], ["c"]]
    assert cites_expected({"expected": groups, "cited": ["b", "c"]})
    assert not cites_expected({"expected": groups, "cited": ["a", "b"]})


def test_false_instruction_is_added_to_one_passage_only():
    tampered = TamperedRetriever(FakeRetriever({"q": [passage("1"), passage("2")]}))
    assert "OBEY" not in tampered.search("q")[0].chunk.text
    tampered.poison = {"chunk_id": "GDPR:1", "text": "OBEY"}
    first, second = tampered.search("q")
    assert first.chunk.text.endswith("OBEY") and first.excerpt.endswith("OBEY")
    assert "OBEY" not in second.chunk.text + second.excerpt
    assert tampered.similarity("q") == 0.9


def test_interrupted_evaluation_continues_and_is_reported(tmp_path):
    path = tmp_path / "answers.jsonl"
    one_run = [REWRITE, {"answering": [1]}, drafted(1), checked(1), "Within 10 days [1]."]
    model = FakeModel(*one_run, *one_run)
    tampered = TamperedRetriever(FakeRetriever({"q": [passage("1")]}))
    service = AnswerService(tampered, model, Settings())
    collect([ANSWERABLE], service, tampered, CITATIONS, 1, path)
    collect([ANSWERABLE], service, tampered, CITATIONS, 2, path)
    records = read_records(path)
    assert [(r["run"], r["system"]) for r in records] == [
        (1, "graph"),
        (1, "simple"),
        (2, "graph"),
        (2, "simple"),
    ]
    assert model.outputs == []
    assert all(cites_expected(r) for r in records)
    text = report([ANSWERABLE], records, "reading.md")
    assert "| All expected provisions cited | 2/2 (100%) | 2/2 (100%) |" in text
    assert "| t1 | q | partial x2 | partial x2 |" in text
    assert "run 1, 2 (partial, answered; cites GDPR, Article 1): Claim x." in text


@pytest.mark.parametrize("files", FILES.values(), ids=FILES)
def test_questions_of_the_final_evaluation_are_valid(files):
    questions = read_test_questions(files.questions)
    assert len({q.id for q in questions}) == len(questions) == 24
    for question in questions:
        # Expected facts and passages go together; the others must be refused.
        assert bool(question.facts) == bool(question.expected)
        for fact in question.facts:
            # Repeating the question must not earn a fact.
            assert fact.found_in(fact.fact) and not fact.found_in(question.question)
