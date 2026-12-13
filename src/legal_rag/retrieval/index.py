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
from legal_rag.retrieval.units import index_units

DENSE = "dense"
SPARSE = "sparse"
# nomic-embed-text reads 2048 tokens and Ollama silently truncates beyond that. The longest chunk
# (5,700 characters) is about 1,100 tokens, so this limit leaves a wide margin.
MAX_INDEXED_CHARS = 7000


def point_id(chunk_id: str, unit: int) -> str:
    """Qdrant ids must be integers or UUIDs: derive a stable UUID from the chunk and unit."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{chunk_id}#{unit}"))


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
    """Recreate the collection with the units of every chunk and return how many there are."""
    if not chunks:
        raise ValueError("no chunks to index")
    units = [
        (chunk, number, text) for chunk in chunks for number, text in enumerate(index_units(chunk))
    ]
    texts = [text for _, _, text in units]
    too_long = [chunk.chunk_id for chunk, _, text in units if len(text) > MAX_INDEXED_CHARS]
    if too_long:
        raise ValueError(f"chunks too long for the embedding model: {too_long}")

    size = len(dense.embed_query("dimension check"))
    if client.collection_exists(collection):
        # On Windows, local Qdrant cannot remove its open storage file and ignores the error: the
        # old points would come back in the new collection unless they are deleted first.
        client.delete(collection, models.FilterSelector(filter=models.Filter()))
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
        # The position gives the order of the document back, which the point ids do not.
        metadatas=[chunk.to_dict() | {"position": n} for n, (chunk, _, _) in enumerate(units)],
        ids=[point_id(chunk.chunk_id, number) for chunk, number, _ in units],
        batch_size=32,
    )
    count = client.count(collection).count
    if count != len(units):
        raise RuntimeError(f"index has {count} units instead of {len(units)}")
    return count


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
    print(f"indexed {len(chunks)} chunks as {count} units in {time.perf_counter() - start:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
