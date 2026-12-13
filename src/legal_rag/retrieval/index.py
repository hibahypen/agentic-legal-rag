"""Build the local Qdrant index from the chunk file.

Usage: python -m legal_rag.retrieval.index
"""

import sys
import time
import uuid
from collections.abc import Sequence

from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from langchain_qdrant.sparse_embeddings import SparseEmbeddings
from qdrant_client import QdrantClient, models

from legal_rag.config import Settings, load_settings
from legal_rag.corpus.build import CHUNKS_PATH, read_chunks
from legal_rag.corpus.parse import Chunk
from legal_rag.retrieval.embeddings import make_dense_embeddings, make_sparse_embeddings

DENSE = "dense"
SPARSE = "sparse"
# nomic-embed-text reads 2048 tokens and Ollama silently truncates beyond that. The longest chunk
# (5,700 characters) is about 1,100 tokens, so this limit leaves a wide margin.
MAX_INDEXED_CHARS = 7000


def indexed_text(chunk: Chunk) -> str:
    """Text to embed: the reference and headings give context that the paragraph lacks."""
    headings = [chunk.citation, chunk.title, chunk.section_title]
    return " - ".join(heading for heading in headings if heading) + "\n" + chunk.text


def point_id(chunk_id: str) -> str:
    """Qdrant ids must be integers or UUIDs: derive a stable UUID from the chunk id."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


def open_client(settings: Settings) -> QdrantClient:
    """Open the on-disk storage; only one process can use it at a time."""
    try:
        return QdrantClient(path=str(settings.qdrant_path))
    except RuntimeError as error:
        raise RuntimeError(
            f"cannot open {settings.qdrant_path}: another process is probably using it ({error})"
        ) from error


def build_index(
    chunks: Sequence[Chunk],
    client: QdrantClient,
    collection: str,
    dense: Embeddings,
    sparse: SparseEmbeddings,
) -> int:
    """Recreate the collection with every chunk and return the number of points."""
    if not chunks:
        raise ValueError("no chunks to index")
    texts = [indexed_text(chunk) for chunk in chunks]
    too_long = [
        c.chunk_id for c, t in zip(chunks, texts, strict=True) if len(t) > MAX_INDEXED_CHARS
    ]
    if too_long:
        raise ValueError(f"chunks too long for the embedding model: {too_long}")

    size = len(dense.embed_query("dimension check"))
    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(
        collection,
        vectors_config={DENSE: models.VectorParams(size=size, distance=models.Distance.COSINE)},
        # Without the IDF modifier (not set by langchain-qdrant) BM25 ignores term rarity.
        sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    store = QdrantVectorStore(
        client=client,
        collection_name=collection,
        embedding=dense,
        sparse_embedding=sparse,
        retrieval_mode=RetrievalMode.HYBRID,
        vector_name=DENSE,
        sparse_vector_name=SPARSE,
        validate_collection_config=False,
    )
    store.add_texts(
        texts,
        metadatas=[chunk.to_dict() for chunk in chunks],
        ids=[point_id(chunk.chunk_id) for chunk in chunks],
        batch_size=32,
    )
    return client.count(collection).count


def main() -> int:
    if not CHUNKS_PATH.exists():
        print(
            f"error: {CHUNKS_PATH} is missing: run `python -m legal_rag.corpus.build` first",
            file=sys.stderr,
        )
        return 1
    start = time.perf_counter()
    try:
        settings = load_settings()
        chunks = read_chunks(CHUNKS_PATH)
        dense, sparse = make_dense_embeddings(settings), make_sparse_embeddings(settings)
        client = open_client(settings)
        try:
            count = build_index(chunks, client, settings.qdrant_collection, dense, sparse)
        finally:
            client.close()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"indexed {count} chunks in {time.perf_counter() - start:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
