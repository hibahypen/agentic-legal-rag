"""The legal instruments in the corpus and the exact EUR-Lex versions used."""

from dataclasses import dataclass
from datetime import date

EURLEX_HTML_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:{celex}"


@dataclass(frozen=True)
class Source:
    """One legal instrument, pinned to a consolidated version."""

    key: str
    instrument: str
    title: str
    celex: str
    consolidated_celex: str
    version_date: date
    includes: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return EURLEX_HTML_URL.format(celex=self.consolidated_celex)

    @property
    def filename(self) -> str:
        return f"{self.key}.html"

    @property
    def expected_page_title(self) -> str:
        """Title EUR-Lex gives to the consolidated version page, used to check what we got."""
        return f"Consolidated TEXT: {self.celex} — EN — {self.version_date:%d.%m.%Y}"


SOURCES: tuple[Source, ...] = (
    Source(
        key="gdpr",
        instrument="GDPR",
        title="Regulation (EU) 2016/679 (General Data Protection Regulation)",
        celex="32016R0679",
        consolidated_celex="02016R0679-20160504",
        version_date=date(2016, 5, 4),
        includes=("Corrigendum, OJ L 127, 23.5.2018, p. 2",),
    ),
    Source(
        key="ai_act",
        instrument="AI Act",
        title="Regulation (EU) 2024/1689 (Artificial Intelligence Act)",
        celex="32024R1689",
        consolidated_celex="02024R1689-20260727",
        version_date=date(2026, 7, 27),
        includes=("Regulation (EU) 2026/1744 (Digital Omnibus on AI), OJ L, 24.7.2026",),
    ),
)
