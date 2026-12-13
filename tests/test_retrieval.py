import re
from collections import Counter
from dataclasses import replace

import pytest
from langchain_core.embeddings import Embeddings
from langchain_ollama import OllamaEmbeddings
from langchain_qdrant import RetrievalMode
from langchain_qdrant.sparse_embeddings import SparseEmbeddings, SparseVector
from qdrant_client import QdrantClient

from legal_rag.config import Settings
from legal_rag.corpus.parse import Chunk
from legal_rag.eval.retrieval import Question, evaluate, recall, reciprocal_rank, report
from legal_rag.retrieval.embeddings import NomicEmbeddings
from legal_rag.retrieval.index import MAX_INDEXED_CHARS, build_index, open_client
from legal_rag.retrieval.retriever import Heading, IndexMissingError, LegalRetriever
from legal_rag.retrieval.units import MAX_UNIT_CHARS, index_units, split_points

VOCABULARY: dict[str, int] = {}


def words(text: str) -> list[int]:
    found = re.findall(r"\w+", text.lower())
    return [VOCABULARY.setdefault(word, len(VOCABULARY)) for word in found]


class FakeDense(Embeddings):
    """Two topics: erasure or not."""

    def embed_documents(self, texts):
        return [[1.0, 0.1] if re.search("eras|delete", t) else [0.1, 1.0] for t in texts]

    def embed_query(self, text):
        return self.embed_documents([text])[0]


class FakeSparse(SparseEmbeddings):
    """Plain word counts."""

    def embed_documents(self, texts):
        counts = [Counter(words(text)) for text in texts]
        return [
            SparseVector(indices=list(c), values=[float(v) for v in c.values()]) for c in counts
        ]

    def embed_query(self, text):
        return self.embed_documents([text])[0]


BASE = Chunk(
    chunk_id="gdpr:art17:par1",
    instrument="GDPR",
    celex="02016R0679-20160504",
    version_date="2016-05-04",
    chapter="Chapter III",
    chapter_title="Rights of the data subject",
    section=None,
    section_title=None,
    article="17",
    annex=None,
    title="Right to erasure",
    paragraph="1",
    point=None,
    text="1. The data subject may obtain the erasure of personal data.",
)
CHUNKS = [
    BASE,
    replace(BASE, chunk_id="gdpr:art33:par1", article="33", title="Breach", text="1. 72 hours."),
    replace(
        BASE,
        chunk_id="ai_act:anxIII:pt4",
        instrument="AI Act",
        article=None,
        annex="III",
        paragraph=None,
        point="4",
        title="High-risk AI systems",
        text="4. Recruitment systems.",
    ),
]


@pytest.fixture
def client():
    client = QdrantClient(":memory:")
    yield client
    client.close()


@pytest.fixture
def retriever(client):
    assert build_index(CHUNKS, client, "test", FakeDense(), FakeSparse()) == 3
    return LegalRetriever(client, "test", FakeDense(), FakeSparse(), k=2, candidates=3)


def ids(passages):
    return [passage.chunk.chunk_id for passage in passages]


def test_short_chunk_is_one_unit_with_reference_and_title():
    assert index_units(BASE) == [f"GDPR, Article 17(1) - Right to erasure\n{BASE.text}"]


def test_points_are_split_with_introduction_and_nested_list():
    letters = "abcdefg"
    text = "\n".join(
        ["1. Prohibited:", *(f"({x}) use {x};" for x in letters)]
        + [
            "(h) use h for:",
            "(i) victims;",
            "(ii) threats;",
            "(i) use i;",
            "(j) use j.",
            "Except x.",
        ]
    )
    units = split_points(text)
    assert units[0] == "1. Prohibited:\n(a) use a;"
    assert units[7] == "1. Prohibited:\n(h) use h for:\n(i) victims;\n(ii) threats;\n(i) use i;"
    assert units[8] == "1. Prohibited:\n(j) use j."
    assert units[9] == "Except x."


def test_letter_i_after_h_is_a_point_when_no_nested_list_is_open():
    assert split_points("1. All:\n(h) one;\n(i) two;\n(j) three.") == [
        "1. All:\n(h) one;",
        "1. All:\n(i) two;",
        "1. All:\n(j) three.",
    ]


def test_long_chunk_is_returned_once_and_whole(client):
    filler = "x" * MAX_UNIT_CHARS
    long = replace(BASE, text=f"1. Rights:\n(a) erasure {filler};\n(b) erasure of copies.")
    assert build_index([long, CHUNKS[1]], client, "units", FakeDense(), FakeSparse()) == 3
    retriever = LegalRetriever(client, "units", FakeDense(), FakeSparse())
    passages = retriever.search("erasure copies")
    assert ids(passages) == ["gdpr:art17:par1", "gdpr:art33:par1"]
    assert passages[0].chunk == long
    assert passages[0].excerpt == "1. Rights:\n(b) erasure of copies."


def test_similarity_is_the_cosine_of_the_closest_passage(retriever):
    assert retriever.similarity("delete") == pytest.approx(1.0)


def test_headings_follow_the_order_of_the_documents(retriever):
    assert retriever.headings() == [
        Heading("GDPR", "17", None, "Right to erasure"),
        Heading("GDPR", "33", None, "Breach"),
        Heading("AI Act", None, "III", "High-risk AI systems"),
    ]


def test_chunks_come_back_unchanged(retriever):
    assert retriever.search("delete", mode=RetrievalMode.DENSE)[0].chunk == BASE


def test_modes_use_their_own_vectors(retriever):
    # "delete" appears in no text: only the dense search can match it to erasure.
    assert ids(retriever.search("delete", mode=RetrievalMode.DENSE))[0] == "gdpr:art17:par1"
    assert retriever.search("delete", mode=RetrievalMode.SPARSE) == []
    assert ids(retriever.search("72", mode=RetrievalMode.SPARSE)) == ["gdpr:art33:par1"]


def test_hybrid_returns_k_results_and_fuses_candidates_beyond_k(retriever):
    assert len(retriever.search("delete 72 hours")) == 2
    # The chunk is not the first dense result, so it needs the wider candidate list.
    assert ids(retriever.search("delete 72 hours", k=1)) == ["gdpr:art33:par1"]


def test_filters(retriever):
    assert ids(retriever.search("personal data", instrument="AI Act")) == ["ai_act:anxIII:pt4"]
    assert ids(retriever.search("personal data", instrument="GDPR", article="33")) == [
        "gdpr:art33:par1"
    ]
    assert ids(retriever.search("personal data", annex="III")) == ["ai_act:anxIII:pt4"]


def test_sparse_search_favours_rare_words(client):
    texts = ["common common common", "common rare", "common", "common"]
    chunks = [replace(BASE, chunk_id=str(i), text=text) for i, text in enumerate(texts)]
    build_index(chunks, client, "idf", FakeDense(), FakeSparse())
    retriever = LegalRetriever(client, "idf", FakeDense(), FakeSparse())
    assert ids(retriever.search("common rare", mode=RetrievalMode.SPARSE))[0] == "1"


def test_rebuilding_replaces_the_collection(client, retriever):
    assert build_index(CHUNKS[:1], client, "test", FakeDense(), FakeSparse()) == 1


def test_rebuilding_on_disk_leaves_no_old_points(tmp_path):
    settings = Settings(qdrant_path=tmp_path / "qdrant")
    for chunks in (CHUNKS, CHUNKS[1:]):
        client = open_client(settings)
        try:
            assert build_index(chunks, client, "test", FakeDense(), FakeSparse()) == len(chunks)
        finally:
            client.close()


def test_unusable_input_is_rejected(client):
    with pytest.raises(ValueError, match="no chunks"):
        build_index([], client, "test", FakeDense(), FakeSparse())
    with pytest.raises(ValueError, match="too long"):
        long = replace(BASE, text="x" * MAX_INDEXED_CHARS)
        build_index([long], client, "test", FakeDense(), FakeSparse())
    with pytest.raises(IndexMissingError, match="legal_rag.retrieval.index"):
        LegalRetriever(client, "absent", FakeDense(), FakeSparse())


def test_storage_in_use_gives_clear_error(tmp_path):
    settings = Settings(qdrant_path=tmp_path / "qdrant")
    client = open_client(settings)
    try:
        with pytest.raises(RuntimeError, match="another process"):
            open_client(settings)
    finally:
        client.close()


def test_nomic_prefixes(monkeypatch):
    sent = []
    monkeypatch.setattr(
        OllamaEmbeddings, "embed_documents", lambda self, texts: sent.extend(texts) or [[0.0]]
    )
    embeddings = NomicEmbeddings(model="any")
    embeddings.embed_documents(["a"])
    embeddings.embed_query("b")
    assert sent == ["search_document: a", "search_query: b"]


def test_retrieval_metrics(retriever):
    assert recall(["a", "b"], ["b", "c"]) == 0.5
    assert reciprocal_rank(["a", "b"], ["b", "c"]) == 0.5
    assert reciprocal_rank(["a"], ["c"]) == 0
    questions = [Question("q1", "delete", ("gdpr:art17:par1",))]
    scores = {"dense": evaluate(retriever, questions, RetrievalMode.DENSE)}
    assert scores == {"dense": {"q1": (1.0, 1.0)}}
    assert "| dense | 1.00 | 1.00 | 1/1 |" in report("dev", questions, scores, 2)
