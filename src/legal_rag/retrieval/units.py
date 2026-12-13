"""Divide long chunks into smaller units for the index.

A long paragraph covers many subjects and its embedding represents none of them well. Each of its
points is therefore indexed on its own; a search still returns the whole chunk.
"""

import re

from legal_rag.corpus.parse import Chunk

# Chunks up to this length are indexed as one unit.
MAX_UNIT_CHARS = 1000

_LABEL = re.compile(r"^\((\w+)\)\s|^(\d+(?:\.\d+)*)\.\s|^(—)\s")


def _label(line: str) -> str | None:
    match = _LABEL.match(line)
    return next(group for group in match.groups() if group) if match else None


def split_points(text: str) -> list[str]:
    """Return one text per top-level point (with the introduction) and per other subparagraph."""
    lines = text.split("\n")
    # The first line is the introduction or the paragraph itself, even when it has a number.
    labels = [None, *(_label(line) for line in lines[1:])]
    first = next((i for i, label in enumerate(labels) if label), None)
    if first is None:
        return lines

    intro, units = lines[:first], []
    nested = False
    for i in range(first, len(lines)):
        label = labels[i]
        following = labels[i + 1] if i + 1 < len(lines) else None
        if label is None:
            units.append([lines[i]])
            nested = False
            continue
        # "(i)" followed by "(ii)" opens a nested list; otherwise it is the letter after "(h)".
        if label == "i" and following == "ii":
            nested = True
        elif nested and not re.fullmatch(r"[ivx]+", label):
            nested = False
        if nested and units:
            units[-1].append(lines[i])
        else:
            units.append([*intro, lines[i]])
    return ["\n".join(unit) for unit in units]


def index_units(chunk: Chunk, max_chars: int = MAX_UNIT_CHARS) -> list[str]:
    """Texts to embed for one chunk, each headed by its reference, title and section."""
    headings = [chunk.citation, chunk.title, chunk.section_title]
    header = " - ".join(heading for heading in headings if heading)
    bodies = [chunk.text] if len(chunk.text) <= max_chars else split_points(chunk.text)
    return [f"{header}\n{body}" for body in bodies]
