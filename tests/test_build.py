import re
from datetime import date

import pytest
from bs4 import BeautifulSoup

from legal_rag.corpus.build import RAW_DIR, build_chunks, read_chunks, write_chunks
from legal_rag.corpus.parse import _strip_editorial_marks
from legal_rag.corpus.sources import SOURCES, Source

SOURCE = Source(
    key="test_act",
    instrument="Test Act",
    title="Regulation (EU) 2099/1",
    celex="32099R0001",
    consolidated_celex="02099R0001-20990102",
    version_date=date(2099, 1, 2),
)
PAGE = (
    "<html><head><title>Consolidated TEXT: 32099R0001 &mdash; EN &mdash; 02.01.2099</title>"
    '</head><body><div id="cpt_I"><div class="eli-subdivision" id="art_1">'
    '<p class="title-article-norm">Article 1</p><p class="norm">Text.</p></div></div>'
    "</body></html>"
)


def letters(text: str) -> str:
    """Keep only letters and digits, so layout differences do not matter."""
    return re.sub(r"[\W_]+", "", text)


REAL_CORPUS = all((RAW_DIR / source.filename).exists() for source in SOURCES)


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="legal_rag.corpus.download"):
        build_chunks([SOURCE], raw_dir=tmp_path)


def test_wrong_version_is_rejected(tmp_path):
    (tmp_path / "test_act.html").write_text(PAGE.replace("2099</title>", "2098</title>"), "utf-8")
    with pytest.raises(ValueError, match="expected page title"):
        build_chunks([SOURCE], raw_dir=tmp_path)


def test_write_then_read_round_trip(tmp_path):
    (tmp_path / "test_act.html").write_text(PAGE, "utf-8")
    chunks = build_chunks([SOURCE], raw_dir=tmp_path)
    path = tmp_path / "chunks.jsonl"
    write_chunks(chunks, path)
    assert read_chunks(path) == chunks


@pytest.mark.skipif(not REAL_CORPUS, reason="corpus not downloaded")
class TestRealCorpus:
    chunks = {chunk.chunk_id: chunk for chunk in build_chunks()} if REAL_CORPUS else {}

    def test_all_articles_are_present(self):
        articles = {(chunk.instrument, chunk.article) for chunk in self.chunks.values()}
        articles = {(instrument, article) for instrument, article in articles if article}
        assert len({a for i, a in articles if i == "GDPR"}) == 99
        # 113 original articles + 6 inserted by Regulation (EU) 2026/1744.
        assert len({a for i, a in articles if i == "AI Act"}) == 119
        assert ("AI Act", "4a") in articles
        assert len({chunk.annex for chunk in self.chunks.values() if chunk.annex}) == 14

    def test_known_passages(self):
        assert "(f) processing is necessary for the purposes of the legitimate interests" in (
            self.chunks["gdpr:art6:par1"].text
        )
        assert self.chunks["gdpr:art4:pt11"].text.startswith(
            "For the purposes of this Regulation:\n(11) ‘consent’"
        )
        assert "greater than 10^25." in self.chunks["ai_act:art51:par2"].text
        assert "2 December 2027" in self.chunks["ai_act:art113"].text
        assert "4. Employment" in self.chunks["ai_act:anxIII:pt4"].text

    def test_every_chunk_has_text_and_location(self):
        for chunk in self.chunks.values():
            assert chunk.text, chunk.chunk_id
            assert bool(chunk.article) != bool(chunk.annex), chunk.chunk_id
            assert chunk.chapter or chunk.annex, chunk.chunk_id

    @pytest.mark.parametrize("source", SOURCES, ids=lambda source: source.key)
    def test_no_source_text_is_lost(self, source):
        soup = BeautifulSoup((RAW_DIR / source.filename).read_text("utf-8"), "html.parser")
        _strip_editorial_marks(soup)
        missing = []
        for unit in soup.select("div.eli-subdivision[id^=art_], div[id^=anx_]"):
            kind, number = unit["id"].split("_")
            own = [
                chunk
                for chunk in self.chunks.values()
                if chunk.instrument == source.instrument
                and number == (chunk.article if kind == "art" else chunk.annex)
            ]
            fields = [f"{c.title} {c.section} {c.section_title} {c.text}" for c in own]
            chunk_text = letters(" ".join(fields))
            for block in unit.find_all(recursive=False):
                label = letters(block.get_text()) in (f"Article{number}", f"ANNEX{number}")
                if not label and letters(block.get_text()) not in chunk_text:
                    missing.append((unit["id"], block.get_text()[:80]))
        assert missing == []
