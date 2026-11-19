"""Find a quoted passage in a PDF and express its position the way Zotero's reader stores annotations.

Zotero positions are {"pageIndex", "rects": [[x1, y1, x2, y2], ...]} in PDF user-space coordinates
(origin bottom-left), one rect per line. The sort index is "PPPPP|OOOOOO|TTTTT": page index,
character offset on the page, and distance from the top of the page.
"""

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

NOTE_SIZE = 22  # Zotero's sticky-note icon size, in points


@dataclass
class Location:
    page_index: int
    page_label: str
    rects: list[list[float]]
    sort_index: str
    text: str


class PassageNotFound(Exception):
    pass


def _key(text: str) -> str:
    """Normalize for matching: unfold ligatures, lowercase, keep only letters and digits.

    Dropping spaces and punctuation makes matching robust to line breaks, hyphenation and
    differences between Zotero's text extraction and PyMuPDF's.
    """
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).lower())


def _to_pdf_rect(page: pymupdf.Page, rect: pymupdf.Rect) -> list[float]:
    r = rect * ~page.transformation_matrix
    r.normalize()
    return [round(r.x0, 3), round(r.y0, 3), round(r.x1, 3), round(r.y1, 3)]


def _sort_index(page_index: int, offset: int, top: float) -> str:
    return f"{page_index:05d}|{min(offset, 999999):06d}|{max(0, int(top)):05d}"


def _label(page: pymupdf.Page) -> str:
    return page.get_label() or str(page.number + 1)


def _find_on_page(page: pymupdf.Page, quote_key: str) -> Location | None:
    flags = pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_PRESERVE_LIGATURES
    # Skip rotated text such as arXiv's vertical sidebar stamp, which would interleave with body lines
    vertical = {
        (b["number"], ln_no)
        for b in page.get_text("dict", flags=flags)["blocks"]
        for ln_no, ln in enumerate(b.get("lines", []))
        if abs(ln["dir"][1]) > 0.1
    }
    words = [w for w in page.get_text("words", flags=flags, sort=True) if (w[5], w[6]) not in vertical]
    # Concatenate word keys and remember which word each character came from
    chars: list[str] = []
    owner: list[int] = []
    for i, w in enumerate(words):
        k = _key(w[4])
        chars.append(k)
        owner.extend([i] * len(k))
    haystack = "".join(chars)
    start = haystack.find(quote_key)
    if start < 0:
        return None
    first, last = owner[start], owner[start + len(quote_key) - 1]
    matched = words[first:last + 1]

    # One rect per text line, as Zotero's reader does
    lines: dict[tuple[int, int], pymupdf.Rect] = {}
    for x0, y0, x1, y1, _text, block, line, _word in matched:
        r = pymupdf.Rect(x0, y0, x1, y1)
        lines[(block, line)] = lines[(block, line)] | r if (block, line) in lines else r
    ordered = sorted(lines.values(), key=lambda r: (r.y0, r.x0))

    page_text_offset = len(" ".join(w[4] for w in words[:first]))
    return Location(
        page_index=page.number,
        page_label=_label(page),
        rects=[_to_pdf_rect(page, r) for r in ordered],
        sort_index=_sort_index(page.number, page_text_offset, ordered[0].y0),
        text=" ".join(w[4] for w in matched),
    )


def locate(path: str, quote: str, page_index: int | None = None) -> Location:
    """Find the first occurrence of quote (on page_index, or anywhere) in the PDF at path."""
    quote_key = _key(quote)
    if len(quote_key) < 4:
        raise PassageNotFound("The quote is too short to locate reliably; use at least a few words.")
    with pymupdf.open(path) as doc:
        if page_index is not None and not 0 <= page_index < doc.page_count:
            raise PassageNotFound(f"The PDF has {doc.page_count} pages; page {page_index + 1} does not exist.")
        pages = [page_index] if page_index is not None else range(doc.page_count)
        for i in pages:
            if loc := _find_on_page(doc[i], quote_key):
                return loc
    where = f"page {page_index + 1}" if page_index is not None else "the PDF"
    raise PassageNotFound(
        f"Couldn't find that passage in {where}. Quote the text exactly as it appears, "
        "from a single page (get_fulltext shows the text)."
    )


def note_position(path: str, page_index: int, anchor: Location | None = None) -> Location:
    """Position for a sticky note: in the left margin next to anchor, or at the page's top-left."""
    with pymupdf.open(path) as doc:
        if not 0 <= page_index < doc.page_count:
            raise PassageNotFound(f"The PDF has {doc.page_count} pages; page {page_index + 1} does not exist.")
        page = doc[page_index]
        if anchor:
            first = pymupdf.Rect(anchor.rects[0]) * page.transformation_matrix
            first.normalize()
            x0 = max(page.rect.x0 + 2, first.x0 - NOTE_SIZE - 4)
            y0 = first.y0
        else:
            x0, y0 = page.rect.x0 + 10, page.rect.y0 + 10
        rect = pymupdf.Rect(x0, y0, x0 + NOTE_SIZE, y0 + NOTE_SIZE)
        return Location(
            page_index=page_index,
            page_label=_label(page),
            rects=[_to_pdf_rect(page, rect)],
            sort_index=anchor.sort_index if anchor else _sort_index(page_index, 0, y0),
            text="",
        )
