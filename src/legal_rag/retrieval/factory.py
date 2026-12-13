"""Open the retriever described by the settings."""

from collections.abc import Iterator
from contextlib import contextmanager

from legal_rag.config import Settings
from legal_rag.retrieval.embeddings import make_dense_embeddings, make_sparse_embeddings
from legal_rag.retrieval.index import open_client
from legal_rag.retrieval.retriever import LegalRetriever


@contextmanager
def open_retriever(settings: Settings) -> Iterator[LegalRetriever]:
    """Yield a retriever and release the on-disk storage afterwards."""
    client = open_client(settings)
    try:
        yield LegalRetriever(
            client,
            settings.qdrant_collection,
            make_dense_embeddings(settings),
            make_sparse_embeddings(settings),
            k=settings.retriever_k,
            candidates=settings.retriever_candidates,
        )
    finally:
        client.close()
