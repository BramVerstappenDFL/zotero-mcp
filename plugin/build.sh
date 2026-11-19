#!/bin/sh
# Package the plugin as an .xpi you can install via Zotero → Tools → Plugins
set -e
cd "$(dirname "$0")"
version=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' manifest.json)
mkdir -p dist
rm -f "dist/zotero-mcp-bridge-$version.xpi"
zip -qr "dist/zotero-mcp-bridge-$version.xpi" manifest.json bootstrap.js src
echo "dist/zotero-mcp-bridge-$version.xpi"
