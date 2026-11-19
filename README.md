# Zotero MCP

An [MCP](https://modelcontextprotocol.io) server that gives Claude and other AI agents access to your
**local** Zotero library: search and read papers, read your annotations and notes, save new papers,
organize them into collections and tags, write notes, and highlight passages in PDFs.

Everything stays on your computer. Writes go through Zotero itself, not the zotero.org Web API, so
it works offline, needs no API key, and doesn't use your Zotero file storage quota.

## How it works

```
Claude / agents ──MCP (stdio or HTTP)──► server/  (Python)
                                            │
                                            │ HTTP on 127.0.0.1:23119 + secret token
                                            ▼
                                         plugin/  (runs inside Zotero, uses Zotero's own API)
```

- **`plugin/`** is a small Zotero plugin ("MCP Bridge"). It adds endpoints under `/mcp-bridge/` to
  the HTTP server Zotero already runs on localhost. Because it uses Zotero's internal API, changes
  appear in the Zotero window right away and sync like any edit you make yourself.
- **`server/`** is the MCP server. Your MCP client (Claude Code, Claude Desktop, …) starts it
  automatically and passes tool calls on to the plugin.

Zotero must be open for the tools to work.

## Requirements

- Zotero 7 or newer (tested on Zotero 10)
- [uv](https://docs.astral.sh/uv/) (`brew install uv` on macOS). uv installs a suitable Python by itself.
- `zip` (preinstalled on macOS and most Linux distributions), to build the plugin

## Installation

### 1. Get the code

```sh
git clone https://github.com/<you>/zotero-mcp.git
cd zotero-mcp
```

### 2. Build and install the Zotero plugin

```sh
plugin/build.sh
```

This creates `plugin/dist/zotero-mcp-bridge-<version>.xpi`. Then in Zotero:

1. **Tools → Plugins**
2. Click the ⚙ gear icon → **Install Plugin From File…** and choose the `.xpi`
3. Restart Zotero

On startup the plugin generates a random access token and writes it to `mcp-bridge-token` in your
Zotero data directory (usually `~/Zotero`). Only programs that can read that file can use the
endpoints.

To update the plugin later, run `plugin/build.sh` again and install the new `.xpi` the same way.

### 3. Install the server

```sh
cd server
uv sync
```

### 4. Check that the plugin is running

With Zotero open:

```sh
curl -s -X POST -H "Content-Type: application/json" \
  -H "X-MCP-Bridge-Token: $(cat ~/Zotero/mcp-bridge-token)" \
  -d '{}' http://127.0.0.1:23119/mcp-bridge/ping
```

You should see something like `{"ok":true,"zoteroVersion":"…","pluginVersion":"…"}`.

### 5. Connect your MCP client

Replace `/path/to/zotero-mcp` with where you cloned the repo.

**Claude Code**

```sh
claude mcp add --scope user zotero -- uv --directory /path/to/zotero-mcp/server run zotero-mcp
```

**Claude Desktop**: add this to `claude_desktop_config.json`
(macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`), then quit and
reopen Claude Desktop:

```json
{
  "mcpServers": {
    "zotero": {
      "command": "/opt/homebrew/bin/uv",
      "args": ["--directory", "/path/to/zotero-mcp/server", "run", "zotero-mcp"]
    }
  }
}
```

Desktop apps don't see your shell's `PATH`, so use the full path to `uv` (find it with `which uv`).

**Other clients**: use the same command, `uv --directory /path/to/zotero-mcp/server run zotero-mcp`,
or the HTTP mode below.

## Tools

| Tool | What it does |
|---|---|
| `search_items` | Search by title/author/year, all fields, or full text; filter by tags, collection, type |
| `recent_items` | Most recently added or modified papers |
| `get_item` | Full metadata, attachments (with local file paths), list of notes |
| `get_fulltext` | A paper's text from Zotero's index or the PDF, in chunks |
| `get_annotations` | Your highlights and comments, in reading order |
| `get_notes` | Notes, as markdown |
| `list_collections`, `list_collection_items`, `list_tags` | Browse the library |
| `add_item` | Save a paper from a DOI, arXiv ID, ISBN, PubMed ID or URL; skips duplicates, fetches an open-access PDF |
| `attach_pdf` | Attach a PDF from a URL, a local file, or Zotero's "Find Available PDF" |
| `create_note`, `update_note` | Write notes in markdown |
| `create_annotation` | Highlight, underline or add a sticky note to a quoted passage in a PDF |
| `create_collection`, `add_to_collection`, `remove_from_collection` | Organize into collections |
| `add_tags`, `remove_tags`, `update_fields` | Edit tags and metadata |
| `trash_items` | Move items, notes or annotations to the Zotero trash |

Example requests to an agent:

- "What did I add to Zotero this week?"
- "Add arXiv 2411.13093 to my *Video* collection and write a summary note on it."
- "Summarize my annotations on the Video-RAG paper."
- "Highlight the paper's main contribution in green."

## Safety

- **Localhost only.** The plugin only answers on 127.0.0.1, and every request must carry the token.
  Zotero also refuses requests that come from web browsers.
- **Agent content is labeled.** Notes and annotations created through MCP get the tag `claude`.
- **Your notes are protected.** `update_note` only changes notes tagged `claude`, unless the agent
  passes `force` (which it is told to do only when you explicitly ask).
- **Nothing is permanently deleted.** `trash_items` moves things to the Zotero trash, where you can
  restore them. There is no tool to delete collections.
- **Back up first.** Before trying write tools for the first time, quit Zotero and copy your Zotero
  data directory somewhere safe.

## HTTP mode

For agents that can't start a local process, run the server as a long-lived HTTP endpoint:

```sh
uv --directory /path/to/zotero-mcp/server run zotero-mcp --http --port 8765
```

and connect the agent to `http://127.0.0.1:8765/mcp`. It only listens on localhost and rejects
requests whose `Host` or `Origin` header isn't localhost, which blocks DNS-rebinding attacks from
web pages. Any program on your computer can use it, so only run it when you need it.

To keep it running in the background on macOS, save this as
`~/Library/LaunchAgents/local.zotero-mcp.plist` (with your paths) and run
`launchctl load ~/Library/LaunchAgents/local.zotero-mcp.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.zotero-mcp</string>
  <key>ProgramArguments</key>
  <array>
    <string>/opt/homebrew/bin/uv</string>
    <string>--directory</string><string>/path/to/zotero-mcp/server</string>
    <string>run</string><string>zotero-mcp</string><string>--http</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
```

## Configuration

Environment variables for the server (all optional):

| Variable | Default | Purpose |
|---|---|---|
| `ZOTERO_DATA_DIR` | `~/Zotero` | Where to find the `mcp-bridge-token` file |
| `ZOTERO_MCP_URL` | `http://127.0.0.1:23119/mcp-bridge/` | Plugin endpoint base URL |
| `ZOTERO_MCP_TOKEN` | (read from file) | Token, if you'd rather pass it directly |

## Troubleshooting

| Message | Fix |
|---|---|
| "Can't reach Zotero" | Open Zotero. |
| "Zotero is running but the MCP Bridge plugin isn't loaded" | Install the plugin (step 2) and restart Zotero. |
| "No bridge token at …" | The plugin hasn't started yet, or your data directory isn't `~/Zotero`: set `ZOTERO_DATA_DIR`. |
| "Zotero rejected the bridge token" | Restart Zotero so it rewrites the token file. |
| Tools don't show up in Claude | Start a new session (Claude Code) or fully quit and reopen Claude Desktop. In Claude Code, `/mcp` shows the server status. |

For plugin errors, enable **Help → Debug Output Logging** in Zotero and look for lines mentioning
"MCP Bridge".

## Development

```
plugin/
  manifest.json      plugin metadata (bump "version" for each release)
  bootstrap.js       loads the modules on Zotero startup
  src/endpoints.js   HTTP endpoints, token handling
  src/serialize.js   converts Zotero items to JSON
  build.sh           packages plugin/dist/*.xpi
server/
  src/zotero_mcp/
    server.py        MCP tool definitions, HTTP mode
    bridge.py        HTTP client for the plugin, error messages
    notes.py         markdown ↔ Zotero note HTML
    pdf_locate.py    finds a quoted passage in a PDF for annotations
  tests/
```

Run the tests:

```sh
cd server && uv run pytest
```

To iterate on the plugin without reinstalling the `.xpi`, create a text file named
`mcp-bridge@zotero-mcp.local` in your Zotero profile's `extensions/` folder containing the absolute
path to `plugin/`, then restart Zotero after each change. Profiles live in
`~/Library/Application Support/Zotero/Profiles/` on macOS.

Limitations: only your personal library is accessible (not group libraries), and `add_item` can't
save from pages that list several papers (search results, tables of contents).
