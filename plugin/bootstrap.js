/* global Zotero, Services */
"use strict";

var MCPBridge;

function install() {}

async function startup({ id, version, rootURI }) {
  await Zotero.initializationPromise;

  // Load our modules into a shared scope so they can see each other
  const scope = { Zotero, Services, IOUtils, PathUtils };
  Services.scriptloader.loadSubScript(rootURI + "src/serialize.js", scope);
  Services.scriptloader.loadSubScript(rootURI + "src/endpoints.js", scope);

  MCPBridge = scope.MCPBridge;
  await MCPBridge.startup({ id, version });
}

function shutdown() {
  if (MCPBridge) {
    MCPBridge.shutdown();
    MCPBridge = null;
  }
}

function uninstall() {}
