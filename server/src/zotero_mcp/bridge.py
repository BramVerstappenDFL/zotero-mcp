"""HTTP client for the MCP Bridge plugin running inside Zotero."""

import os
from pathlib import Path

import httpx
from mcp.server.mcpserver.exceptions import ToolError

DEFAULT_URL = "http://127.0.0.1:23119/mcp-bridge/"
TOKEN_FILE = "mcp-bridge-token"


class BridgeError(ToolError):
    """An error with a message that is safe and useful to show the agent."""


def data_dir() -> Path:
    return Path(os.environ.get("ZOTERO_DATA_DIR", Path.home() / "Zotero")).expanduser()


def load_token() -> str:
    if token := os.environ.get("ZOTERO_MCP_TOKEN"):
        return token
    path = data_dir() / TOKEN_FILE
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        raise BridgeError(
            f"No bridge token at {path}. Is the MCP Bridge plugin installed in Zotero? "
            "It writes this file when Zotero starts."
        ) from None


class Bridge:
    def __init__(self, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url or os.environ.get("ZOTERO_MCP_URL", DEFAULT_URL)
        self._client = httpx.AsyncClient(base_url=self.base_url, transport=transport, timeout=120)

    async def call(self, endpoint: str, **data) -> dict:
        # Read the token on every call so a regenerated token is picked up without a restart
        headers = {"X-MCP-Bridge-Token": load_token()}
        payload = {k: v for k, v in data.items() if v is not None}
        try:
            resp = await self._client.post(endpoint, json=payload, headers=headers)
        except httpx.ConnectError:
            raise BridgeError("Can't reach Zotero. Please open the Zotero app and try again.") from None
        except httpx.TimeoutException:
            raise BridgeError(f"Zotero took too long to answer '{endpoint}'.") from None

        if resp.status_code == 404 and not resp.headers.get("content-type", "").startswith("application/json"):
            raise BridgeError(
                "Zotero is running but the MCP Bridge plugin isn't loaded. "
                "Install it via Tools → Plugins and restart Zotero."
            )
        try:
            body = resp.json()
        except ValueError:
            raise BridgeError(f"Unexpected response from Zotero ({resp.status_code}): {resp.text[:200]}") from None
        if resp.status_code == 403:
            raise BridgeError("Zotero rejected the bridge token. Restart Zotero so it rewrites the token file.")
        if resp.status_code >= 400:
            raise BridgeError(body.get("error", f"Zotero returned {resp.status_code}"))
        return body
