"""Match the article titles chosen by the LLM with the headings of the corpus.

The LLM copies titles, not numbers: asked for numbers, it often gave a wrong one for the right idea.
"""

from collections.abc import Sequence
from difflib import get_close_matches

from legal_rag.retrieval.retriever import Heading

MAX_TITLES = 3
MAX_HEADINGS = 4  # a title can belong to both instruments ("Scope", "Definitions")


def matching_headings(
    titles: Sequence[str], headings: Sequence[Heading], instruments: Sequence[str] = ()
) -> list[Heading]:
    """Headings whose title is one of `titles`, small copying mistakes aside."""
    known = list({heading.title: None for heading in headings})
    found: dict[Heading, None] = {}
    for title in titles[:MAX_TITLES]:
        for match in get_close_matches(title.strip(), known, n=1, cutoff=0.8):
            for heading in headings:
                if heading.title == match and (
                    not instruments or heading.instrument in instruments
                ):
                    found[heading] = None
    return list(found)[:MAX_HEADINGS]
