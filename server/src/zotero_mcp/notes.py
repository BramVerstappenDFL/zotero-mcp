"""Conversion between Zotero note HTML and markdown."""

import markdown
from markdownify import markdownify


def html_to_markdown(html: str) -> str:
    return markdownify(html, heading_style="ATX").strip()


def markdown_to_html(text: str) -> str:
    # Zotero wraps note bodies in this div; the note editor expects it
    body = markdown.markdown(text, extensions=["extra", "sane_lists"])
    return f'<div data-schema-version="9">{body}</div>'
