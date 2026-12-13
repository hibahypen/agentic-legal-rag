from datetime import date

from legal_rag.corpus.parse import MAX_UNSPLIT_CHARS, parse_document
from legal_rag.corpus.sources import Source

SOURCE = Source(
    key="test_act",
    instrument="Test Act",
    title="Regulation (EU) 2099/1",
    celex="32099R0001",
    consolidated_celex="02099R0001-20990102",
    version_date=date(2099, 1, 2),
)


def point(label: str, text: str) -> str:
    return (
        '<div class="grid-container grid-list">'
        f'<div class="list grid-list-column-1"><span>{label} </span></div>'
        f'<div class="grid-list-column-2"><p class="norm">{text}</p></div></div>'
    )


def paragraph(label: str, inner: str) -> str:
    return (
        f'<div class="norm"><span class="no-parag">{label}  </span>'
        f'<div class="norm inline-element">{inner}</div></div>'
    )


def article(number: str, title: str, body: str) -> str:
    return (
        f'<div class="eli-subdivision" id="art_{number}">'
        f'<p class="title-article-norm">Article {number}</p>'
        f'<div class="eli-title" id="art_{number}.tit_1">'
        f'<p class="stitle-article-norm">{title}</p></div>{body}</div>'
    )


MODREF = '<p class="modref"><a href="x" title="32099R0002: INSERTED">▼M1</a></p>'
LONG_DEFINITION = "a term defined at length " * (MAX_UNSPLIT_CHARS // 40)

DEFINITIONS = article(
    "1",
    "Definitions",
    '<p class="norm">For the purposes of this Regulation:</p>'
    + point("(1)", "‘alpha’ means " + LONG_DEFINITION)
    + point("(2)", "‘beta’ means " + LONG_DEFINITION),
)
SHORT = article("2", "Short article", '<p class="norm">This Regulation applies to everything.</p>')
PARAGRAPH_1 = paragraph(
    "1.",
    '<p class="norm inline-element">Providers shall:</p>'
    + point("(a)", "keep records;")
    + point("(b)", "report incidents."),
)
SUBPARAGRAPH = '<p class="norm">The first subparagraph also applies to deployers.</p>'
PARAGRAPH_1A = paragraph(  # inserted paragraph with a superscript and a footnote call
    "1a.",
    'Training above 10<span class="superscript">25</span> FLOPs is notified under '
    'Regulation (EU) 2099/9 (<a href="#E0001"><span class="superscript">1</span></a>).',
)
PARAGRAPH_2 = paragraph(  # corrigendum markers around corrected text
    "2.",
    '<span><a href="./AUTO/?uri=celex:x" title="R(02)"><span class="boldface">►C1</span>'
    '</a></span> Corrected text.<span class="boldface"> ◄ </span> Rest.',
)
DUTIES = article("3", "Duties", PARAGRAPH_1 + SUBPARAGRAPH + MODREF + PARAGRAPH_1A + PARAGRAPH_2)


def annex(number: str, title: str, body: str) -> str:
    return (
        f'<div id="anx_{number}"><p></p><hr class="separator-annex"/>'
        f'<p class="title-annex-1">ANNEX {number}</p>'
        f'<p class="title-annex-2">{title}</p>{body}</div>'
    )


def heading(inner: str) -> str:
    return f'<p class="title-gr-seq-level-1">{inner}</p>'


def item(label: str, text: str) -> str:
    return f'<div><p class="norm">{label}<span> </span>{text}</p></div>'


LONG_TEXT = "a requirement described at length " * (MAX_UNSPLIT_CHARS // 50)
ANNEX_POINTS = annex(
    "I",
    "Long list",
    '<p class="norm">The following uses are listed:</p>'
    + point("1.", "Biometrics: " + LONG_TEXT)
    + point("2.", "Employment: " + LONG_TEXT),
)
ANNEX_SECTIONS = annex(
    "II",
    "Registration",
    heading("Section A — Providers")
    + point("1.", "Provider name;")
    + heading("Section 2")
    + heading("Deployers")
    + point("1.", "Deployer name;"),
)
ANNEX_PARTS = annex(
    "III",
    "Procedure",
    heading("<span>1. </span><span>Introduction</span>")
    + '<p class="norm">Short part.</p>'
    + heading("2. Control")
    + item("2.1.", "The application shall include: " + LONG_TEXT)
    + point("(a)", "the name of the provider.")
    + item("2.2.", "The decision is notified. " + LONG_TEXT)
    + '<p class="list">It gives reasons.</p>'
    + heading("3. Codes")
    + "<table><tr><td><p>AIB 01</p></td><td><p>Emotion recognition</p></td></tr></table>",
)

DOCUMENT = f"""
<html><body>
<div id="cpt_I">
  <p class="title-division-1">CHAPTER I</p>
  <p class="title-division-2"><span class="boldface">General provisions</span></p>
  {DEFINITIONS}{SHORT}
</div>
<div id="cpt_II">
  <p class="title-division-1">CHAPTER II</p>
  <p class="title-division-2">Obligations</p>
  <div id="cpt_II.sct_1">
    <p class="title-division-1"><span class="italics">SECTION 1</span></p>
    <p class="title-division-2">Providers</p>
    {DUTIES}
  </div>
</div>
{ANNEX_POINTS}{ANNEX_SECTIONS}{ANNEX_PARTS}
</body></html>
"""

CHUNKS = {chunk.chunk_id: chunk for chunk in parse_document(DOCUMENT, SOURCE)}


def test_chunk_ids_follow_document_structure():
    assert list(CHUNKS) == [
        "test_act:art1:pt1",
        "test_act:art1:pt2",
        "test_act:art2",
        "test_act:art3:par1",
        "test_act:art3:par1a",
        "test_act:art3:par2",
        "test_act:anxI:pt1",
        "test_act:anxI:pt2",
        "test_act:anxII:secA",
        "test_act:anxII:sec2",
        "test_act:anxIII:pt1",
        "test_act:anxIII:pt2.1",
        "test_act:anxIII:pt2.2",
        "test_act:anxIII:pt3",
    ]


def test_paragraph_keeps_its_list_and_following_subparagraph():
    text = CHUNKS["test_act:art3:par1"].text
    assert text.splitlines() == [
        "1. Providers shall:",
        "(a) keep records;",
        "(b) report incidents.",
        "The first subparagraph also applies to deployers.",
    ]


def test_editorial_marks_and_footnote_calls_are_removed():
    assert CHUNKS["test_act:art3:par1a"].text == (
        "1a. Training above 10^25 FLOPs is notified under Regulation (EU) 2099/9."
    )
    assert CHUNKS["test_act:art3:par2"].text == "2. Corrected text. Rest."


def test_long_definition_article_is_split_by_point_with_intro():
    chunk = CHUNKS["test_act:art1:pt2"]
    assert chunk.paragraph is None
    assert chunk.point == "2"
    assert chunk.text.startswith("For the purposes of this Regulation:\n(2) ‘beta’ means")
    assert "alpha" not in chunk.text


def test_short_article_without_paragraphs_is_one_chunk():
    chunk = CHUNKS["test_act:art2"]
    assert (chunk.paragraph, chunk.point) == (None, None)
    assert chunk.text == "This Regulation applies to everything."


def test_metadata_and_citation():
    chunk = CHUNKS["test_act:art3:par1a"]
    assert chunk.instrument == "Test Act"
    assert chunk.celex == "02099R0001-20990102"
    assert chunk.version_date == "2099-01-02"
    assert (chunk.chapter, chunk.chapter_title) == ("Chapter II", "Obligations")
    assert (chunk.section, chunk.section_title) == ("Section 1", "Providers")
    assert chunk.title == "Duties"
    assert chunk.citation == "Test Act, Article 3(1a)"
    assert CHUNKS["test_act:art1:pt1"].citation == "Test Act, Article 1, point (1)"
    assert CHUNKS["test_act:art1:pt1"].section is None
    assert CHUNKS["test_act:art1:pt1"].to_dict()["citation"] == "Test Act, Article 1, point (1)"


def test_long_annex_is_split_by_point_with_intro():
    chunk = CHUNKS["test_act:anxI:pt2"]
    assert chunk.text.startswith("The following uses are listed:\n2. Employment:")
    assert "Biometrics" not in chunk.text
    assert (chunk.article, chunk.annex, chunk.chapter) == (None, "I", None)
    assert chunk.title == "Long list"
    assert chunk.citation == "Test Act, Annex I, point 2"


def test_annex_sections_with_title_in_same_or_next_heading():
    first, second = CHUNKS["test_act:anxII:secA"], CHUNKS["test_act:anxII:sec2"]
    assert (first.section, first.section_title) == ("Section A", "Providers")
    assert (second.section, second.section_title) == ("Section 2", "Deployers")
    assert first.text == "1. Provider name;"
    assert first.citation == "Test Act, Annex II, Section A"


def test_numbered_annex_parts_and_their_subpoints():
    assert CHUNKS["test_act:anxIII:pt1"].text == "1. Introduction\nShort part."
    lines = CHUNKS["test_act:anxIII:pt2.1"].text.splitlines()
    assert lines[0] == "2. Control"
    assert lines[1].startswith("2.1. The application")
    assert lines[2] == "(a) the name of the provider."
    assert CHUNKS["test_act:anxIII:pt2.2"].text.endswith("\nIt gives reasons.")


def test_table_rows_are_one_line_each():
    assert CHUNKS["test_act:anxIII:pt3"].text == "3. Codes\nAIB 01: Emotion recognition"
