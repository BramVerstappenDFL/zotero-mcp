import pymupdf
import pytest

from zotero_mcp.pdf_locate import PassageNotFound, locate, note_position


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "paper.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 100), "Retrieval augmented generation helps long video", fontsize=11)
    page.insert_text((72, 114), "understanding by adding visually-aligned compre-", fontsize=11)
    page.insert_text((72, 128), "hension aids to the prompt.", fontsize=11)
    page.insert_text((30, 600), "arXiv:2411.13093v3 [cs.CV]", fontsize=11, rotate=90)
    doc.new_page(width=612, height=792).insert_text((72, 100), "Second page text here.", fontsize=11)
    doc.save(path)
    return str(path)


def test_locates_multiline_passage_in_pdf_coordinates(pdf):
    loc = locate(pdf, "long video understanding by adding")
    assert loc.page_index == 0
    assert loc.page_label == "1"
    assert len(loc.rects) == 2  # one rect per line
    first, second = loc.rects
    # PDF coordinates: origin bottom-left, so the first line is higher up
    assert first[1] > second[1]
    assert 792 - 100 - 12 < first[1] < 792 - 100 + 4
    assert loc.sort_index.startswith("00000|")
    assert loc.text.startswith("long video")


def test_matches_across_hyphenation_and_ignores_punctuation(pdf):
    loc = locate(pdf, "visually aligned comprehension aids")
    assert len(loc.rects) == 2


def test_page_restriction(pdf):
    assert locate(pdf, "Second page text").page_index == 1
    with pytest.raises(PassageNotFound):
        locate(pdf, "Second page text", page_index=0)
    with pytest.raises(PassageNotFound, match="2 pages"):
        locate(pdf, "anything here", page_index=5)


def test_rejects_missing_and_too_short_quotes(pdf):
    with pytest.raises(PassageNotFound):
        locate(pdf, "this sentence is not in the document")
    with pytest.raises(PassageNotFound, match="too short"):
        locate(pdf, "a b")


def test_note_position_next_to_anchor(pdf):
    anchor = locate(pdf, "Retrieval augmented generation")
    note = note_position(pdf, 0, anchor)
    (x0, y0, x1, y1), = note.rects
    assert x1 - x0 == pytest.approx(22)
    assert x1 <= anchor.rects[0][0]  # in the margin, left of the text
    assert note.sort_index == anchor.sort_index
