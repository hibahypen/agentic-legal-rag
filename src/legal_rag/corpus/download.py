"""Download the consolidated texts from EUR-Lex and record what was downloaded.

Usage: python -m legal_rag.corpus.download [--force]
"""

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.request
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

from legal_rag.corpus.sources import SOURCES, Source

RAW_DIR = Path("data/raw")
MANIFEST_NAME = "manifest.json"
USER_AGENT = "agentic-legal-rag/0.1 (research project)"
LEGAL_NOTE = (
    "Consolidated versions from EUR-Lex. They are documentation tools with no legal effect; "
    "only the texts published in the Official Journal of the European Union are authentic. "
    "Reuse is authorised provided the source is acknowledged (EUR-Lex legal notice)."
)

Fetcher = Callable[[str], bytes]


def fetch(url: str, timeout: float = 60.0) -> bytes:
    """Return the body of an HTTP GET request."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def page_title(document: str) -> str:
    """Return the text of the first <title> element, or an empty string."""
    match = re.search(r"<title>(.*?)</title>", document, flags=re.IGNORECASE | re.DOTALL)
    return html.unescape(match.group(1)).strip() if match else ""


def check_version(document: str, source: Source) -> None:
    """Raise ValueError if the page is not the consolidated version we pinned."""
    title = page_title(document)
    if title != source.expected_page_title:
        raise ValueError(
            f"{source.key}: expected page title {source.expected_page_title!r}, got {title!r}"
        )


def _load_manifest(path: Path) -> dict:
    if not path.exists():
        return {}
    return {entry["key"]: entry for entry in json.loads(path.read_text("utf-8"))["sources"]}


def download_all(
    sources: Iterable[Source] = SOURCES,
    raw_dir: Path = RAW_DIR,
    fetcher: Fetcher = fetch,
    force: bool = False,
) -> dict:
    """Download each source (unless already present), check its version, write the manifest."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_dir / MANIFEST_NAME
    previous = _load_manifest(manifest_path)
    entries = []

    for source in sources:
        path = raw_dir / source.filename
        downloaded = force or not path.exists()
        if downloaded:
            body = fetcher(source.url)
            check_version(body.decode("utf-8"), source)
            path.write_bytes(body)
        else:
            body = path.read_bytes()
            check_version(body.decode("utf-8"), source)

        sha256 = hashlib.sha256(body).hexdigest()
        old = previous.get(source.key, {})
        if not downloaded and old.get("sha256") == sha256:
            retrieved_at = old["retrieved_at"]
        else:
            retrieved_at = datetime.now(UTC).isoformat(timespec="seconds")

        entries.append(
            {
                "key": source.key,
                "instrument": source.instrument,
                "title": source.title,
                "celex": source.celex,
                "consolidated_celex": source.consolidated_celex,
                "version_date": source.version_date.isoformat(),
                "includes": list(source.includes),
                "url": source.url,
                "file": source.filename,
                "bytes": len(body),
                "sha256": sha256,
                "retrieved_at": retrieved_at,
            }
        )

    manifest = {"note": LEGAL_NOTE, "sources": entries}
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="download again even if present")
    args = parser.parse_args(argv)
    try:
        manifest = download_all(force=args.force)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for entry in manifest["sources"]:
        print(
            f"{entry['instrument']}: version {entry['version_date']}, "
            f"{entry['bytes']:,} bytes, sha256 {entry['sha256'][:12]}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
