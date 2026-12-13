"""Dense (Ollama) and sparse (BM25) embedding models."""

from langchain_core.embeddings import Embeddings
from langchain_ollama import OllamaEmbeddings
from langchain_qdrant import FastEmbedSparse
from langchain_qdrant.sparse_embeddings import SparseEmbeddings

from legal_rag.config import Settings


class NomicEmbeddings(OllamaEmbeddings):
    """nomic-embed-text with the task prefixes it was trained with."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return super().embed_documents([f"search_document: {text}" for text in texts])

    def embed_query(self, text: str) -> list[float]:
        # OllamaEmbeddings.embed_query calls embed_documents, which would add the wrong prefix.
        return super().embed_documents([f"search_query: {text}"])[0]


def make_dense_embeddings(settings: Settings) -> Embeddings:
    return NomicEmbeddings(model=settings.embeddings_model, base_url=settings.ollama_base_url)


def make_sparse_embeddings(settings: Settings) -> SparseEmbeddings:
    """BM25 term weights; the first call downloads a small stop-word file."""
    return FastEmbedSparse(model_name="Qdrant/bm25", cache_dir=str(settings.sparse_cache_dir))
