"""Split EUR-Lex consolidated HTML into article-level chunks.

A chunk is one numbered paragraph of an article, including its subparagraphs and lists.
Articles without numbered paragraphs are one chunk, except long ones made of a list of points
(the definition articles), which give one chunk per point, prefixed with the introductory text.
"""

import re
from dataclasses import asdict, dataclass

from bs4 import BeautifulSoup, NavigableString, Tag

from legal_rag.corpus.sources import Source

# Above this length, an article without numbered paragraphs is split by list point.
MAX_UNSPLIT_CHARS = 2000

_PARAGRAPH_LABEL = re.compile(r"^(\d+[a-z]*)\.$")
_POINT_LABEL = re.compile(r"^\((\w+)\)$|^(\d+[a-z]*)\.$")


@dataclass(frozen=True)
class Chunk:
    """One citable unit of legal text with its position in the instrument."""

    chunk_id: str
    instrument: str
    celex: str
    version_date: str
    chapter: str | None
    chapter_title: str | None
    section: str | None
    section_title: str | None
    article: str
    article_title: str
    paragraph: str | None
    point: str | None
    text: str

    @property
    def citation(self) -> str:
        """Human-readable reference, e.g. 'GDPR, Article 6(1)' or 'GDPR, Article 4, point (11)'."""
        ref = f"{self.instrument}, Article {self.article}"
        if self.paragraph:
            ref += f"({self.paragraph})"
        if self.point:
            ref += f", point ({self.point})"
        return ref

    def to_dict(self) -> dict:
        return asdict(self) | {"citation": self.citation}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _strip_editorial_marks(soup: BeautifulSoup) -> None:
    """Remove consolidation markers and footnote calls; keep superscripts as '^'."""
    for marker in soup.select("p.modref"):
        marker.decompose()
    # Inline corrigendum markers: a link "►C1" before the corrected text and a bare "◄" after it.
    for marker in soup.select('a[href*="/AUTO/"]'):
        marker.decompose()
    for marker in soup.find_all(string=re.compile(r"^\s*◄\s*$")):
        marker.extract()
    for call in soup.select('a[href^="#E"]'):
        call.decompose()
    for sup in soup.select("span.superscript"):
        sup.replace_with(f"^{sup.get_text(strip=True)}")


def _render(node: Tag | NavigableString) -> str:
    """Return the text of a node, one line per paragraph or list item."""
    if isinstance(node, NavigableString):
        return str(node)
    classes = node.get("class") or []
    if "grid-list" in classes:
        label_cell = node.select_one(":scope > div.grid-list-column-1")
        body_cell = node.select_one(":scope > div.grid-list-column-2")
        label = _clean(label_cell.get_text()) if label_cell else ""
        body = _render(body_cell) if body_cell else ""
        return f"\n{label} {_flatten(body)}\n"
    label = node.select_one(":scope > span.no-parag")
    if node.name == "div" and label is not None:
        rest = "".join(_render(child) for child in node.children if child is not label)
        return f"\n{_clean(label.get_text())} {_flatten(rest)}\n"
    inner = "".join(_render(child) for child in node.children)
    return f"\n{inner}\n" if node.name in ("p", "div") else inner


def _flatten(rendered: str) -> str:
    """Normalise rendered text: one item per line, no empty lines, single spaces."""
    lines = (_clean(line) for line in rendered.split("\n"))
    text = "\n".join(line for line in lines if line)
    return re.sub(r"\(\s*\)", "", text).replace(" ,", ",").replace(" .", ".")


def _division_label(raw: str) -> str:
    """'CHAPTER III' -> 'Chapter III' (the numeral keeps its case)."""
    kind, _, number = _clean(raw).partition(" ")
    return f"{kind.capitalize()} {number}".strip()


def _division(article: Tag, depth: int) -> tuple[str | None, str | None]:
    """Return (label, title) of the enclosing chapter (depth 0) or section (depth 1)."""
    for parent in article.parents:
        div_id = parent.get("id", "") if isinstance(parent, Tag) else ""
        if div_id.startswith("cpt_") and div_id.count(".") == depth:
            label = parent.select_one(":scope > p.title-division-1")
            title = parent.select_one(":scope > p.title-division-2")
            return (
                _division_label(label.get_text()) if label else None,
                _clean(title.get_text()) if title else None,
            )
    return None, None


def _content_blocks(article: Tag) -> list[Tag]:
    skip = {"title-article-norm", "eli-title"}
    return [
        child
        for child in article.find_all(recursive=False)
        if not skip.intersection(child.get("class") or [])
    ]


def _paragraph_label(block: Tag) -> str | None:
    label = block.select_one(":scope > span.no-parag")
    if block.name != "div" or label is None:
        return None
    match = _PARAGRAPH_LABEL.match(_clean(label.get_text()))
    return match.group(1) if match else None


def _point_label(block: Tag) -> str | None:
    cell = block.select_one(":scope > div.grid-list-column-1")
    if cell is None:
        return None
    match = _POINT_LABEL.match(_clean(cell.get_text()))
    return (match.group(1) or match.group(2)) if match else None


def _split_article(blocks: list[Tag]) -> list[tuple[str | None, str | None, str]]:
    """Return (paragraph, point, text) units for one article."""
    units: list[tuple[str | None, str | None, list[Tag]]] = []
    for block in blocks:
        label = _paragraph_label(block)
        if label is not None:
            units.append((label, None, [block]))
        elif units:
            units[-1][2].append(block)
        else:
            units.append((None, None, [block]))

    numbered = any(paragraph for paragraph, _, _ in units)
    whole = _flatten("".join(_render(block) for block in blocks))
    if not numbered and len(whole) > MAX_UNSPLIT_CHARS:
        intro = [block for block in blocks if _point_label(block) is None]
        points = [block for block in blocks if _point_label(block) is not None]
        if points and all(blocks.index(b) < blocks.index(points[0]) for b in intro):
            intro_text = _flatten("".join(_render(block) for block in intro))
            return [
                (None, _point_label(point), _flatten(f"{intro_text}\n{_render(point)}"))
                for point in points
            ]

    return [
        (paragraph, point, _flatten("".join(_render(block) for block in group)))
        for paragraph, point, group in units
    ]


def parse_articles(document: str, source: Source) -> list[Chunk]:
    """Parse a consolidated EUR-Lex HTML document into article chunks, in document order."""
    soup = BeautifulSoup(document, "html.parser")
    _strip_editorial_marks(soup)
    chunks: list[Chunk] = []

    for article in soup.select("div.eli-subdivision[id^=art_]"):
        number = article["id"].removeprefix("art_")
        title_tag = article.select_one(":scope > div.eli-title p.stitle-article-norm")
        chapter, chapter_title = _division(article, depth=0)
        section, section_title = _division(article, depth=1)

        for paragraph, point, text in _split_article(_content_blocks(article)):
            suffix = f":par{paragraph}" if paragraph else f":pt{point}" if point else ""
            chunks.append(
                Chunk(
                    chunk_id=f"{source.key}:art{number}{suffix}",
                    instrument=source.instrument,
                    celex=source.consolidated_celex,
                    version_date=source.version_date.isoformat(),
                    chapter=chapter,
                    chapter_title=chapter_title,
                    section=section,
                    section_title=section_title,
                    article=number,
                    article_title=_clean(title_tag.get_text()) if title_tag else "",
                    paragraph=paragraph,
                    point=point,
                    text=text,
                )
            )
    return chunks
