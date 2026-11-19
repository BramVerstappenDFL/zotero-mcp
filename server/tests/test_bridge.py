import json

import httpx
import pytest

from zotero_mcp.bridge import Bridge, BridgeError
from zotero_mcp.notes import html_to_markdown, markdown_to_html


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("ZOTERO_MCP_TOKEN", "secret")


def bridge_with(handler):
    return Bridge(base_url="http://127.0.0.1:23119/mcp-bridge/", transport=httpx.MockTransport(handler))


async def test_sends_token_and_drops_none_values():
    seen = {}

    def handler(request):
        seen["token"] = request.headers["x-mcp-bridge-token"]
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    result = await bridge_with(handler).call("search", query="graph", tags=None)
    assert result == {"ok": True}
    assert seen == {"token": "secret", "path": "/mcp-bridge/search", "body": {"query": "graph"}}


async def test_plugin_error_message_is_surfaced():
    bridge = bridge_with(lambda r: httpx.Response(404, json={"error": "No item with key ABCD1234"}))
    with pytest.raises(BridgeError, match="No item with key ABCD1234"):
        await bridge.call("item", key="ABCD1234")


async def test_missing_plugin_detected():
    bridge = bridge_with(lambda r: httpx.Response(404, text="No endpoint found\n"))
    with pytest.raises(BridgeError, match="plugin isn't loaded"):
        await bridge.call("ping")


async def test_bad_token():
    bridge = bridge_with(lambda r: httpx.Response(403, json={"error": "Invalid token"}))
    with pytest.raises(BridgeError, match="rejected the bridge token"):
        await bridge.call("ping")


async def test_zotero_not_running():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(BridgeError, match="open the Zotero app"):
        await bridge_with(handler).call("ping")


def test_note_roundtrip():
    html = markdown_to_html("# Summary\n\n- one\n- **two**")
    assert html.startswith('<div data-schema-version="9">')
    md = html_to_markdown(html)
    assert "# Summary" in md and "**two**" in md
