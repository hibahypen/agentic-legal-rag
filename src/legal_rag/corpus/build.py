"""Build the chunk file from the downloaded corpus.

Usage: python -m legal_rag.corpus.build
"""

import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

from legal_rag.corpus.download import RAW_DIR, check_version
from legal_rag.corpus.parse import Chunk, parse_document
from legal_rag.corpus.sources import SOURCES, Source

CHUNKS_PATH = Path("data/processed/chunks.jsonl")
EDITORIAL_MARKS = re.compile("[►◄▼]")


def build_chunks(sources: Iterable[Source] = SOURCES, raw_dir: Path = RAW_DIR) -> list[Chunk]:
    """Parse every source file; fail clearly if a file is missing or is another version."""
    chunks: list[Chunk] = []
    for source in sources:
        path = raw_dir / source.filename
        if not path.exists():
            raise FileNotFoundError(
                f"{path} is missing: run `python -m legal_rag.corpus.download` first"
            )
        document = path.read_text("utf-8")
        check_version(document, source)
        chunks.extend(parse_document(document, source))

    marked = [chunk.chunk_id for chunk in chunks if EDITORIAL_MARKS.search(chunk.text)]
    if marked:
        raise ValueError(f"consolidation markers left in chunks: {marked[:10]}")
    ids = [chunk.chunk_id for chunk in chunks]
    duplicates = sorted({chunk_id for chunk_id in ids if ids.count(chunk_id) > 1})
    if duplicates:
        raise ValueError(f"duplicate chunk ids: {duplicates[:10]}")
    return chunks


def write_chunks(chunks: Iterable[Chunk], path: Path = CHUNKS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for chunk in chunks:
            file.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")


def read_chunks(path: Path = CHUNKS_PATH) -> list[Chunk]:
    """Load chunks written by write_chunks."""
    with path.open(encoding="utf-8") as file:
        rows = [json.loads(line) for line in file if line.strip()]
    for row in rows:
        row.pop("citation", None)
    return [Chunk(**row) for row in rows]


def main() -> int:
    try:
        chunks = build_chunks()
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_chunks(chunks)
    for source in SOURCES:
        own = [chunk for chunk in chunks if chunk.instrument == source.instrument]
        articles = {chunk.article for chunk in own if chunk.article}
        annexes = {chunk.annex for chunk in own if chunk.annex}
        lengths = sorted(len(chunk.text) for chunk in own)
        print(
            f"{source.instrument}: {len(articles)} articles, {len(annexes)} annexes, "
            f"{len(own)} chunks, "
            f"chars median {lengths[len(lengths) // 2]}, max {lengths[-1]}"
        )
    print(f"written to {CHUNKS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
