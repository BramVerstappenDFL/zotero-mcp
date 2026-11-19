"""MCP server exposing a local Zotero library through the MCP Bridge plugin."""

import argparse
import asyncio
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from .bridge import Bridge, BridgeError
from .notes import html_to_markdown, markdown_to_html
from .pdf_locate import PassageNotFound, locate, note_position

mcp = MCPServer(
    "zotero",
    instructions=(
        "Access to the user's local Zotero research library. Items are identified by 8-character keys. "
        "Use search_items or recent_items to find papers, get_item for details, get_fulltext to read "
        "a paper, and get_annotations / get_notes for the user's highlights, comments and notes. "
        "Write tools save papers (add_item), organize them (collections, tags) and create notes. "
        "Never overwrite or trash the user's own content unless they asked. "
        "Zotero must be running on the user's computer."
    ),
)
bridge = Bridge()

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@mcp.tool(annotations=READ_ONLY)
async def search_items(
    query: str | None = None,
    mode: Literal["titleCreatorYear", "fields", "everything"] = "fields",
    tags: list[str] | None = None,
    collection: str | None = None,
    item_type: str | None = None,
    limit: int = 25,
) -> dict:
    """Search the Zotero library and return matching papers (newest first).

    mode: "titleCreatorYear" matches title, authors and year; "fields" also matches all metadata,
    tags, notes and annotations; "everything" additionally searches the full text of PDFs.
    tags: only items having all of these tags. collection: a collection key (see list_collections).
    item_type: a Zotero item type such as "journalArticle", "preprint", "book", "conferencePaper".
    """
    return await bridge.call(
        "search", query=query, mode=mode, tags=tags, collection=collection, itemType=item_type, limit=limit
    )


@mcp.tool(annotations=READ_ONLY)
async def get_item(key: str) -> dict:
    """Get full metadata for a paper: all fields, abstract, tags, collections, attachments (with local
    file paths) and a list of its notes. A child key (attachment, note) resolves to its parent paper."""
    return await bridge.call("item", key=key)


@mcp.tool(annotations=READ_ONLY)
async def get_fulltext(key: str, offset: int = 0, length: int = 40000) -> dict:
    """Read the text of a paper's PDF (or other file attachment), in chunks.

    key: a paper key (its best PDF is used) or an attachment key.
    Returns `text` starting at character `offset`; if `hasMore` is true, call again with
    offset + length to continue. `totalChars` gives the full length.
    """
    return await bridge.call("fulltext", key=key, offset=offset, length=length)


@mcp.tool(annotations=READ_ONLY)
async def get_annotations(key: str) -> dict:
    """Get the user's PDF annotations (highlights, underlines, comments, images, ink) for a paper or
    one attachment, in reading order, with highlighted text, the user's comment, color and page label."""
    return await bridge.call("annotations", key=key)


@mcp.tool(annotations=READ_ONLY)
async def get_notes(key: str) -> dict:
    """Get the notes on a paper (or a single note by its key), converted to markdown."""
    result = await bridge.call("notes", key=key)
    for note in result["notes"]:
        note["markdown"] = html_to_markdown(note.pop("html"))
    return result


@mcp.tool(annotations=READ_ONLY)
async def list_collections() -> dict:
    """List all collections (folders) with their key, name, parent collection key and item count."""
    return await bridge.call("collections")


@mcp.tool(annotations=READ_ONLY)
async def list_collection_items(collection: str, limit: int = 100) -> dict:
    """List the papers directly inside a collection (by collection key)."""
    return await bridge.call("collection_items", collection=collection, limit=limit)


@mcp.tool(annotations=READ_ONLY)
async def list_tags() -> dict:
    """List all tags used in the library."""
    return await bridge.call("tags")


@mcp.tool(annotations=READ_ONLY)
async def recent_items(limit: int = 20, sort: Literal["dateAdded", "dateModified"] = "dateAdded") -> dict:
    """List the most recently added (or modified) papers."""
    return await bridge.call("recent", limit=limit, sort=sort)


# ---- Writes ----

WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


@mcp.tool(annotations=WRITE)
async def create_note(
    markdown: str,
    parent_key: str | None = None,
    tags: list[str] | None = None,
    collection: str | None = None,
) -> dict:
    """Create a note from markdown. With parent_key it is attached to that paper; without, it is a
    standalone note (optionally placed in a collection). Every note created this way is tagged
    'claude' so the user can tell agent-written notes apart."""
    result = await bridge.call(
        "create_note", parentKey=parent_key, html=markdown_to_html(markdown), tags=tags, collection=collection
    )
    result["markdown"] = html_to_markdown(result.pop("html"))
    return result


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
async def update_note(note_key: str, markdown: str, force: bool = False) -> dict:
    """Replace the content of a note with markdown. Only notes tagged 'claude' can be updated;
    set force=true to overwrite one of the user's own notes, and only if they explicitly asked."""
    result = await bridge.call("update_note", key=note_key, html=markdown_to_html(markdown), force=force)
    result["markdown"] = html_to_markdown(result.pop("html"))
    return result


@mcp.tool(annotations=WRITE)
async def create_collection(name: str, parent_key: str | None = None) -> dict:
    """Create a collection, optionally as a subcollection of parent_key."""
    return await bridge.call("create_collection", name=name, parentKey=parent_key)


@mcp.tool(annotations=WRITE)
async def add_to_collection(keys: list[str], collection: str) -> dict:
    """Add papers (by key) to a collection. Papers can be in several collections at once."""
    return await bridge.call("add_to_collection", keys=keys, collection=collection)


@mcp.tool(annotations=WRITE)
async def remove_from_collection(keys: list[str], collection: str) -> dict:
    """Remove papers from a collection. The papers stay in the library."""
    return await bridge.call("remove_from_collection", keys=keys, collection=collection)


@mcp.tool(annotations=WRITE)
async def add_tags(keys: list[str], tags: list[str]) -> dict:
    """Add tags to papers or notes."""
    return await bridge.call("add_tags", keys=keys, tags=tags)


@mcp.tool(annotations=WRITE)
async def remove_tags(keys: list[str], tags: list[str]) -> dict:
    """Remove tags from papers or notes."""
    return await bridge.call("remove_tags", keys=keys, tags=tags)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
async def update_fields(key: str, fields: dict) -> dict:
    """Change metadata fields of a paper, e.g. {"title": "...", "date": "2024", "abstractNote": "..."}.
    Field names are Zotero's (see get_item output). To replace authors pass "creators" as a list of
    {"firstName", "lastName", "creatorType": "author"} or {"name", "creatorType"} objects."""
    return await bridge.call("update_fields", key=key, fields=fields)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
async def trash_items(keys: list[str]) -> dict:
    """Move papers or notes to the Zotero trash. The user can restore them from the trash."""
    return await bridge.call("trash_items", keys=keys)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def add_item(
    identifier: str,
    collection: str | None = None,
    tags: list[str] | None = None,
    attach_pdf: bool = True,
) -> dict:
    """Save a paper to the library from a DOI, arXiv ID, ISBN, PubMed ID or URL, using Zotero's own
    metadata lookup. If attach_pdf is true, an open-access PDF is downloaded when one is available.
    If the paper is already in the library, returns it with alreadyExists=true instead of adding it."""
    return await bridge.call(
        "add_item", identifier=identifier, collection=collection, tags=tags, attachPDF=attach_pdf
    )


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def attach_pdf(key: str, url: str | None = None, path: str | None = None) -> dict:
    """Attach a PDF to a paper: download it from url, copy it from a local path, or (with neither)
    let Zotero search for an open-access PDF."""
    return await bridge.call("attach_pdf", key=key, url=url, path=path)


# Zotero's annotation palette
COLORS = {
    "yellow": "#ffd400", "red": "#ff6666", "green": "#5fb236", "blue": "#2ea8e5",
    "purple": "#a28ae5", "magenta": "#e56eee", "orange": "#f19837", "gray": "#aaaaaa",
}


async def _pdf_attachment(key: str) -> tuple[str, str]:
    """Resolve a paper or attachment key to (attachment key, local PDF path)."""
    item = await bridge.call("item", key=key)
    pdfs = [a for a in item["attachments"] if a["contentType"] == "application/pdf"]
    chosen = next((a for a in pdfs if a["key"] == key), pdfs[0] if pdfs else None)
    if not chosen:
        raise BridgeError(f"{key} has no PDF attachment")
    if not chosen["path"]:
        raise BridgeError(f"The PDF {chosen['key']} is not stored on this computer")
    return chosen["key"], chosen["path"]


@mcp.tool(annotations=WRITE)
async def create_annotation(
    key: str,
    quote: str | None = None,
    comment: str | None = None,
    type: Literal["highlight", "underline", "note"] = "highlight",
    color: str = "yellow",
    page: int | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Annotate a paper's PDF so it shows up in Zotero's PDF reader.

    key: a paper key (its first PDF is used) or a PDF attachment key.
    quote: the exact passage to highlight or underline, as it appears in the PDF (copy it from
    get_fulltext); it must lie on a single page. For type "note" (a sticky note) quote is optional
    and only anchors the note next to that passage; comment is the note text.
    page: 1-based page number to search on (or to place an unanchored note); speeds up long PDFs.
    color: yellow, red, green, blue, purple, magenta, orange, gray, or a hex code.
    Every annotation created this way is tagged 'claude'.
    """
    if type != "note" and not quote:
        raise BridgeError("A highlight or underline needs a quote")
    if type == "note" and not comment:
        raise BridgeError("A note annotation needs a comment")
    if type == "note" and not quote and page is None:
        raise BridgeError("Give a page (or a quote to anchor to) for the note")
    attachment_key, path = await _pdf_attachment(key)
    page_index = page - 1 if page is not None else None
    try:
        anchor = await asyncio.to_thread(locate, path, quote, page_index) if quote else None
        loc = anchor
        if type == "note":
            target = anchor.page_index if anchor else page_index
            loc = await asyncio.to_thread(note_position, path, target, anchor)
    except PassageNotFound as e:
        raise BridgeError(str(e)) from None
    return await bridge.call(
        "create_annotation",
        attachmentKey=attachment_key,
        type=type,
        text=loc.text,
        comment=comment,
        color=COLORS.get(color.lower(), color),
        pageLabel=loc.page_label,
        sortIndex=loc.sort_index,
        position={"pageIndex": loc.page_index, "rects": loc.rects},
        tags=tags,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Zotero MCP server")
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not args.http:
        mcp.run()
        return
    # Localhost only; rejecting other Host/Origin headers blocks DNS-rebinding attacks from web pages
    hosts = [f"127.0.0.1:{args.port}", f"localhost:{args.port}"]
    mcp.run(
        "streamable-http",
        host="127.0.0.1",
        port=args.port,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts,
            allowed_origins=[f"http://{h}" for h in hosts],
        ),
    )


if __name__ == "__main__":
    main()
