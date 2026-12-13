"""Rules that decide, without the LLM, whether and where to search."""

import re
from dataclasses import dataclass

_INSTRUMENTS = {
    "GDPR": re.compile(r"\bGDPR\b|\b2016/679\b|general data protection regulation", re.I),
    "AI Act": re.compile(r"\bAI Act\b|\b2024/1689\b|artificial intelligence act", re.I),
}
_OTHER_LAWS = re.compile(
    r"digital services act|digital markets act|\bData Act\b|\be-?privacy\b|\bNIS ?2\b|\bDORA\b"
    r"|\bCCPA\b|\bHIPAA\b|\bDSA\b",
    re.I,
)
_RECITAL = re.compile(r"\brecitals?\b", re.I)
_ARTICLE = re.compile(r"\b(?:article|art\.)\s*(\d+[a-z]{0,2})\b", re.I)
_ANNEX = re.compile(r"\bannex\s+([IVX]+)\b", re.I)


@dataclass(frozen=True)
class Reference:
    """An article or annex named in the question."""

    article: str | None = None
    annex: str | None = None


@dataclass(frozen=True)
class Route:
    """Where to search, or why the question cannot be answered from the corpus."""

    instruments: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    refusal: str | None = None


def route_question(question: str) -> Route:
    """Read the instruments and provisions named in the question."""
    if not question.strip():
        return Route(refusal="The question is empty.")
    instruments = tuple(name for name, pattern in _INSTRUMENTS.items() if pattern.search(question))
    if _RECITAL.search(question):
        return Route(refusal="Recitals are not in the corpus, only articles and annexes.")
    if not instruments and (law := _OTHER_LAWS.search(question)):
        return Route(refusal=f"{law.group(0)} is not in the corpus (GDPR and AI Act only).")

    articles = [Reference(article=number.lower()) for number in _ARTICLE.findall(question)]
    annexes = [Reference(annex=number.upper()) for number in _ANNEX.findall(question)]
    return Route(instruments, tuple(dict.fromkeys(articles + annexes)))
