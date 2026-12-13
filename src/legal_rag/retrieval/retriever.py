"""Dense, sparse and hybrid search over the indexed chunks."""

from dataclasses import dataclass, fields

from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from langchain_qdrant.sparse_embeddings import SparseEmbeddings
from qdrant_client import QdrantClient, models

from legal_rag.corpus.parse import Chunk
from legal_rag.retrieval.index import DENSE, SPARSE

_CHUNK_FIELDS = {field.name for field in fields(Chunk)}


class IndexMissingError(RuntimeError):
    """Raised when the collection has not been built."""


@dataclass(frozen=True)
class Passage:
    """A retrieved chunk. The score ranks results of one search; it is not a confidence."""

    chunk: Chunk
    score: float
    excerpt: str  # the part of the chunk that matched, with its introduction


@dataclass(frozen=True)
class Heading:
    """An article or annex and its title."""

    instrument: str
    article: str | None
    annex: str | None
    title: str


class LegalRetriever:
    """Search the collection, optionally restricted to an instrument, article or annex."""

    def __init__(
        self,
        client: QdrantClient,
        collection: str,
        dense: Embeddings,
        sparse: SparseEmbeddings,
        k: int = 6,
        candidates: int = 30,
    ) -> None:
        if not client.collection_exists(collection):
            raise IndexMissingError(
                f"collection {collection!r} not found: run `python -m legal_rag.retrieval.index`"
            )
        self._client, self._collection = client, collection
        self.k = k
        self.candidates = candidates
        self._stores = {
            mode: QdrantVectorStore(
                client=client,
                collection_name=collection,
                embedding=dense,
                sparse_embedding=sparse,
                retrieval_mode=mode,
                vector_name=DENSE,
                sparse_vector_name=SPARSE,
                validate_collection_config=False,
            )
            for mode in RetrievalMode
        }

    def search(
        self,
        query: str,
        k: int | None = None,
        mode: RetrievalMode = RetrievalMode.HYBRID,
        instrument: str | None = None,
        article: str | None = None,
        annex: str | None = None,
    ) -> list[Passage]:
        """Return the k best passages, best first."""
        k = k or self.k
        wanted = {"instrument": instrument, "article": article, "annex": annex}
        conditions = [
            models.FieldCondition(key=f"metadata.{key}", match=models.MatchValue(value=value))
            for key, value in wanted.items()
            if value
        ]
        # langchain-qdrant fuses only as many candidates as it returns, so ask for more and cut.
        results = self._stores[mode].similarity_search_with_score(
            query,
            k=max(k, self.candidates),
            filter=models.Filter(must=conditions) if conditions else None,
        )
        passages: dict[str, Passage] = {}
        for doc, score in results:
            # A long chunk is indexed as several units: keep its best one.
            if doc.metadata["chunk_id"] not in passages:
                chunk = Chunk(**{key: doc.metadata[key] for key in _CHUNK_FIELDS})
                passages[chunk.chunk_id] = Passage(
                    chunk, score, doc.page_content.partition("\n")[2]
                )
        return list(passages.values())[:k]

    def headings(self) -> list[Heading]:
        """Titles of all articles and annexes, in the order of the documents."""
        records, _ = self._client.scroll(
            self._collection, limit=self._client.count(self._collection).count
        )
        units = [record.payload["metadata"] for record in records]
        if any("position" not in unit for unit in units):
            raise IndexMissingError(
                "the index was built by an older version: run `python -m legal_rag.retrieval.index`"
            )
        units.sort(key=lambda unit: unit["position"])
        names = [field.name for field in fields(Heading)]
        headings = [Heading(**{name: unit[name] for name in names}) for unit in units]
        return [heading for heading in dict.fromkeys(headings) if heading.title]

    def similarity(self, query: str) -> float:
        """Cosine similarity between the query and the closest passage."""
        best = self._stores[RetrievalMode.DENSE].similarity_search_with_score(query, k=1)
        return best[0][1] if best else 0.0
