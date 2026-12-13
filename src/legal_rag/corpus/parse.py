"""Split EUR-Lex consolidated HTML into citable chunks of articles and annexes.

A chunk is one numbered paragraph of an article, including its subparagraphs and lists.
Articles without numbered paragraphs are one chunk, except long ones made of a list of points
(the definition articles), which give one chunk per point, prefixed with the introductory text.

Annexes follow the same idea. They are first divided by section ("Section A") or numbered part
("3. Quality management system"); each division is one chunk, or one chunk per point when long.
"""

import re
from dataclasses import asdict, dataclass, field

from bs4 import BeautifulSoup, NavigableString, Tag

from legal_rag.corpus.sources import Source

# Above this length, an article without numbered paragraphs or an annex division is split by point.
MAX_UNSPLIT_CHARS = 2000

_PARAGRAPH_LABEL = re.compile(r"^(\d+[a-z]*)\.$")
_POINT_LABEL = re.compile(r"^\((\w+)\)$|^(\d+[a-z]*)\.$")
_ANNEX_SECTION = re.compile(r"^Section (\w+)(?:\s*[.—–-]\s*(.+))?$")
_ANNEX_PART = re.compile(r"^(\d+)\.\s")
_ANNEX_ITEM = re.compile(r"^(\d+(?:\.\d+)*)\.\s")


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
    article: str | None
    annex: str | None
    title: str
    paragraph: str | None
    point: str | None
    text: str

    @property
    def citation(self) -> str:
        """Human-readable reference.

        Examples: 'GDPR, Article 6(1)', 'GDPR, Article 4, point (11)', 'AI Act, Annex III, point 5'.
        """
        if self.annex:
            parts = [self.instrument, f"Annex {self.annex}", self.section]
            parts.append(f"point {self.point}" if self.point else None)
            return ", ".join(part for part in parts if part)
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
    if any(name.startswith("title-gr-seq") for name in classes):
        return f"\n{_clean(node.get_text())}\n"  # number and title may sit in separate blocks
    if node.name == "tr":
        cells = (_clean(cell.get_text()) for cell in node.find_all(["td", "th"], recursive=False))
        return f"\n{': '.join(cell for cell in cells if cell)}\n"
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
    text = re.sub(r"\n([;.,]+)(?=\n|$)", r"\1", text)  # punctuation left alone on its line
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


def parse_document(document: str, source: Source) -> list[Chunk]:
    """Parse a consolidated EUR-Lex HTML document: articles, then annexes, in document order."""
    soup = BeautifulSoup(document, "html.parser")
    _strip_editorial_marks(soup)
    return _parse_articles(soup, source) + _parse_annexes(soup, source)


def _parse_articles(soup: BeautifulSoup, source: Source) -> list[Chunk]:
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
                    annex=None,
                    # The source has a stray quote: "Subject matter'" (AI Act, Article 1).
                    title=_clean(title_tag.get_text()).rstrip("'") if title_tag else "",
                    paragraph=paragraph,
                    point=point,
                    text=text,
                )
            )
    return chunks


@dataclass
class _AnnexDivision:
    """A section or numbered part of an annex, or the text that comes before any heading."""

    section: str | None = None
    section_title: str | None = None
    part: str | None = None
    blocks: list[Tag] = field(default_factory=list)


def _divide_annex(blocks: list[Tag]) -> list[_AnnexDivision]:
    divisions = [_AnnexDivision()]
    for block in blocks:
        current = divisions[-1]
        if "title-gr-seq-level-1" not in (block.get("class") or []):
            current.blocks.append(block)
            continue
        heading = _clean(block.get_text())
        if section := _ANNEX_SECTION.match(heading):
            divisions.append(_AnnexDivision(f"Section {section.group(1)}", section.group(2)))
        elif part := _ANNEX_PART.match(heading):
            divisions.append(_AnnexDivision(part=part.group(1), blocks=[block]))
        elif current.section and not current.section_title and not current.blocks:
            current.section_title = heading  # "Section 1" with its title in a second heading
        else:
            current.blocks.append(block)
    return [division for division in divisions if division.blocks]


def _split_division(division: _AnnexDivision) -> list[tuple[str | None, str]]:
    """Return (point, text) units for one annex division."""
    whole = _flatten("".join(_render(block) for block in division.blocks))
    if len(whole) <= MAX_UNSPLIT_CHARS:
        return [(division.part, whole)]

    intro: list[str] = []
    items: list[tuple[str, list[str]]] = []
    for block in division.blocks:
        text = _flatten(_render(block))
        label = _ANNEX_ITEM.match(text) if block.name == "div" else None
        if label:
            items.append((label.group(1), [text]))
        elif items:
            items[-1][1].append(text)
        else:
            intro.append(text)
    if not items:
        return [(division.part, whole)]
    return [(point, "\n".join(intro + lines)) for point, lines in items]


def _parse_annexes(soup: BeautifulSoup, source: Source) -> list[Chunk]:
    chunks: list[Chunk] = []
    for annex in soup.select("div[id^=anx_]"):
        number = annex["id"].removeprefix("anx_")
        # The first heading is "ANNEX X"; the title uses either heading class.
        headings = annex.select(":scope > p.title-annex-1, :scope > p.title-annex-2")
        title = " ".join(_clean(heading.get_text()) for heading in headings[1:])
        blocks = [
            child
            for child in annex.find_all(recursive=False)
            if child not in headings and _clean(child.get_text())
        ]
        for division in _divide_annex(blocks):
            for point, text in _split_division(division):
                chunk_id = f"{source.key}:anx{number}"
                if division.section:
                    chunk_id += f":sec{division.section.removeprefix('Section ')}"
                if point:
                    chunk_id += f":pt{point}"
                chunks.append(
                    Chunk(
                        chunk_id=chunk_id,
                        instrument=source.instrument,
                        celex=source.consolidated_celex,
                        version_date=source.version_date.isoformat(),
                        chapter=None,
                        chapter_title=None,
                        section=division.section,
                        section_title=division.section_title,
                        article=None,
                        annex=number,
                        title=title,
                        paragraph=None,
                        point=point,
                        text=text,
                    )
                )
    return chunks
