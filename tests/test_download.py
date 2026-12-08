import json
from datetime import date

import pytest

from legal_rag.corpus.download import check_version, download_all, page_title
from legal_rag.corpus.sources import SOURCES, Source

SOURCE = Source(
    key="test_act",
    instrument="Test Act",
    title="Regulation (EU) 2099/1",
    celex="32099R0001",
    consolidated_celex="02099R0001-20990102",
    version_date=date(2099, 1, 2),
)
GOOD_PAGE = (
    b"<html><head><title>Consolidated TEXT: 32099R0001 &mdash; EN &mdash; 02.01.2099</title>"
    b"</head><body>Article 1</body></html>"
)
OLD_PAGE = GOOD_PAGE.replace(b"02.01.2099", b"01.01.2098")


class FakeFetcher:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        return self.body


def test_page_title_unescapes_entities():
    assert page_title(GOOD_PAGE.decode()) == "Consolidated TEXT: 32099R0001 — EN — 02.01.2099"


def test_check_version_rejects_other_version():
    check_version(GOOD_PAGE.decode(), SOURCE)
    with pytest.raises(ValueError, match="expected page title"):
        check_version(OLD_PAGE.decode(), SOURCE)


def test_download_writes_file_and_manifest(tmp_path):
    fetcher = FakeFetcher(GOOD_PAGE)
    manifest = download_all([SOURCE], raw_dir=tmp_path, fetcher=fetcher)

    assert fetcher.urls == [SOURCE.url]
    assert (tmp_path / "test_act.html").read_bytes() == GOOD_PAGE
    saved = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
    assert saved == manifest
    entry = saved["sources"][0]
    assert entry["version_date"] == "2099-01-02"
    assert entry["consolidated_celex"] == "02099R0001-20990102"
    assert len(entry["sha256"]) == 64
    assert "Official Journal" in saved["note"]


def test_existing_file_is_not_downloaded_again(tmp_path):
    first = download_all([SOURCE], raw_dir=tmp_path, fetcher=FakeFetcher(GOOD_PAGE))
    fetcher = FakeFetcher(GOOD_PAGE)
    second = download_all([SOURCE], raw_dir=tmp_path, fetcher=fetcher)

    assert fetcher.urls == []
    assert second["sources"][0]["retrieved_at"] == first["sources"][0]["retrieved_at"]


def test_wrong_version_is_not_saved(tmp_path):
    with pytest.raises(ValueError):
        download_all([SOURCE], raw_dir=tmp_path, fetcher=FakeFetcher(OLD_PAGE))
    assert not (tmp_path / "test_act.html").exists()


def test_pinned_sources_are_consistent():
    for source in SOURCES:
        assert source.consolidated_celex.startswith("0" + source.celex[1:])
        assert source.consolidated_celex.endswith(f"{source.version_date:%Y%m%d}")
