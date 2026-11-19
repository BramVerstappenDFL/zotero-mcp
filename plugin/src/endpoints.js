/* global Zotero, IOUtils, PathUtils, Serialize */
"use strict";

const PREFIX = "/mcp-bridge/";
const TOKEN_PREF = "extensions.mcp-bridge.token";
const TOKEN_FILE = "mcp-bridge-token";
// Tag added to every note an agent creates; update_note only touches these by default
const AGENT_TAG = "claude";

class BridgeError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function libraryID() {
  return Zotero.Libraries.userLibraryID;
}

function getItem(key) {
  if (!key) throw new BridgeError(400, "Missing 'key'");
  const item = Zotero.Items.getByLibraryAndKey(libraryID(), key);
  if (!item || item.deleted) throw new BridgeError(404, `No item with key ${key}`);
  return item;
}

function getCollection(key) {
  const c = Zotero.Collections.getByLibraryAndKey(libraryID(), key);
  if (!c || c.deleted) throw new BridgeError(404, `No collection with key ${key}`);
  return c;
}

// Walk up from a note/attachment/annotation to its top-level item
function topLevel(item) {
  while (item.parentID) item = Zotero.Items.get(item.parentID);
  return item;
}

function clampLimit(limit, fallback = 25, max = 500) {
  const n = parseInt(limit ?? fallback);
  return Number.isFinite(n) && n > 0 ? Math.min(n, max) : fallback;
}

function getRegularItem(key) {
  const item = getItem(key);
  if (!item.isRegularItem()) throw new BridgeError(400, `${key} is not a regular item`);
  return item;
}

function getKeys(data) {
  const keys = data.keys;
  if (!Array.isArray(keys) || !keys.length) throw new BridgeError(400, "Provide a non-empty 'keys' list");
  return keys.map(getItem);
}

// Save several items in one transaction so a failure leaves nothing half-done
async function saveAll(items) {
  await Zotero.DB.executeTransaction(async () => {
    for (const item of items) await item.save();
  });
}

// Find an existing item with the same DOI, arXiv ID or ISBN as a looked-up identifier
async function findExisting(identifier) {
  let field;
  let values;
  if (identifier.DOI) {
    field = "DOI";
    values = [identifier.DOI];
  }
  else if (identifier.arXiv) {
    const id = identifier.arXiv.replace(/v\d+$/, "");
    field = "DOI";
    values = [`10.48550/arXiv.${id}`];
  }
  else if (identifier.ISBN) {
    field = "ISBN";
    values = [identifier.ISBN];
  }
  else {
    return null;
  }
  const sql = "SELECT itemID FROM items JOIN itemData USING (itemID) JOIN itemDataValues USING (valueID) "
    + "WHERE libraryID=? AND fieldID=? AND LOWER(value) LIKE ? "
    + "AND itemID NOT IN (SELECT itemID FROM deletedItems)";
  const fieldID = Zotero.ItemFields.getID(field);
  for (const value of values) {
    const pattern = field === "ISBN" ? `%${value.toLowerCase()}%` : value.toLowerCase();
    const id = await Zotero.DB.valueQueryAsync(sql, [libraryID(), fieldID, pattern]);
    if (id) return Zotero.Items.get(id);
  }
  return null;
}

async function translateIdentifier(identifier, options) {
  const translate = new Zotero.Translate.Search();
  translate.setIdentifier(identifier);
  const translators = await translate.getTranslators();
  if (!translators.length) throw new BridgeError(404, "No translator can look up this identifier");
  translate.setTranslator(translators);
  return translate.translate(options);
}

async function translateURL(url, options) {
  let items = [];
  await Zotero.HTTP.processDocuments(url, async (doc) => {
    const translate = new Zotero.Translate.Web();
    translate.setDocument(doc);
    // Pages listing several items (search results, tables of contents) are not supported
    translate.setHandler("select", (t, available, callback) => callback({}));
    const translators = await translate.getTranslators();
    if (translators.length) {
      translate.setTranslator(translators[0]);
      items = await translate.translate(options);
    }
    if (!items.length) {
      // No translator: save a plain web page item
      const item = new Zotero.Item("webpage");
      item.libraryID = options.libraryID;
      item.setField("title", doc.title || url);
      item.setField("url", url);
      item.setField("accessDate", "CURRENT_TIMESTAMP");
      if (options.collections) item.setCollections(options.collections);
      await item.saveTx();
      items = [item];
    }
  });
  return items;
}

async function summarize(items, limit) {
  const seen = new Set();
  const out = [];
  for (const item of items) {
    const top = topLevel(item);
    if (!top.isRegularItem() || top.deleted || seen.has(top.id)) continue;
    seen.add(top.id);
    out.push(await Serialize.summary(top));
    if (out.length >= limit) break;
  }
  return out;
}

const handlers = {
  async ping() {
    return {
      ok: true,
      zoteroVersion: Zotero.version,
      pluginVersion: MCPBridge.version,
      dataDir: Zotero.DataDirectory.dir,
    };
  },

  // { query?, mode?: "titleCreatorYear"|"fields"|"everything", tags?, collection?, itemType?, limit? }
  async search(data) {
    const s = new Zotero.Search();
    s.libraryID = libraryID();
    if (data.query) {
      const mode = data.mode || "fields";
      s.addCondition(`quicksearch-${mode}`, "contains", data.query);
    }
    for (const tag of data.tags || []) s.addCondition("tag", "is", tag);
    if (data.collection) s.addCondition("collection", "is", getCollection(data.collection).key);
    if (data.itemType) s.addCondition("itemType", "is", data.itemType);
    if (!data.query && !(data.tags || []).length && !data.collection && !data.itemType) {
      throw new BridgeError(400, "Provide at least one of query, tags, collection, itemType");
    }
    const ids = await s.search();
    const items = await Zotero.Items.getAsync(ids);
    items.sort((a, b) => (b.dateAdded > a.dateAdded ? 1 : -1));
    const results = await summarize(items, clampLimit(data.limit));
    return { count: results.length, results };
  },

  async item(data) {
    const item = topLevel(getItem(data.key));
    if (!item.isRegularItem()) throw new BridgeError(400, `${data.key} is not a regular item`);
    return Serialize.full(item);
  },

  async collections() {
    const cols = Zotero.Collections.getByLibrary(libraryID(), true);
    return { collections: cols.map((c) => Serialize.collection(c)) };
  },

  async collection_items(data) {
    const c = getCollection(data.collection);
    const results = await summarize(c.getChildItems(false), clampLimit(data.limit, 100));
    return { collection: Serialize.collection(c), count: results.length, results };
  },

  async tags() {
    const tags = await Zotero.Tags.getAll(libraryID());
    // Manual and automatic tags with the same name are separate entries
    const names = [...new Set(tags.map((t) => t.tag))];
    return { tags: names.sort((a, b) => a.localeCompare(b)) };
  },

  // { limit?, sort?: "dateAdded"|"dateModified" }
  async recent(data) {
    const field = data.sort === "dateModified" ? "dateModified" : "dateAdded";
    const items = (await Zotero.Items.getAll(libraryID(), true, false))
      .filter((i) => i.isRegularItem());
    items.sort((a, b) => (b[field] > a[field] ? 1 : -1));
    const results = await summarize(items, clampLimit(data.limit, 20));
    return { count: results.length, results };
  },

  // key may be a regular item (returns its child notes) or a note
  async notes(data) {
    const item = getItem(data.key);
    if (item.isNote()) return { notes: [Serialize.note(item)] };
    const top = topLevel(item);
    if (!top.isRegularItem()) throw new BridgeError(400, `${data.key} has no notes`);
    return { notes: Zotero.Items.get(top.getNotes()).map((n) => Serialize.note(n)) };
  },

  // key may be a regular item (all its file attachments) or an attachment
  async annotations(data) {
    const item = getItem(data.key);
    let attachments;
    if (item.isFileAttachment()) {
      attachments = [item];
    }
    else {
      const top = topLevel(item);
      if (!top.isRegularItem()) throw new BridgeError(400, `${data.key} has no annotations`);
      attachments = Zotero.Items.get(top.getAttachments()).filter((a) => a.isFileAttachment());
    }
    const annotations = [];
    for (const att of attachments) {
      const anns = att.getAnnotations();
      anns.sort((a, b) => (a.annotationSortIndex > b.annotationSortIndex ? 1 : -1));
      for (const ann of anns) annotations.push(Serialize.annotation(ann, att));
    }
    return { count: annotations.length, annotations };
  },

  // { key, offset?, length? } -- key may be a regular item or an attachment
  async fulltext(data) {
    const item = getItem(data.key);
    let att = item;
    if (!item.isFileAttachment()) {
      att = await topLevel(item).getBestAttachment();
      if (!att) throw new BridgeError(404, `${data.key} has no file attachment`);
    }

    let text = null;
    let source = null;
    const cachePath = Zotero.FullText.getItemCacheFile(att).path;
    if (await IOUtils.exists(cachePath)) {
      text = await IOUtils.readUTF8(cachePath);
      source = "index";
    }
    if (!text && att.isPDFAttachment()) {
      const path = await att.getFilePathAsync();
      if (!path) throw new BridgeError(404, `PDF for ${att.key} is not on this computer`);
      const result = await Zotero.PDFWorker.getFullText(att.id, null, true);
      text = result.text;
      source = "pdf";
    }
    if (!text) throw new BridgeError(404, `No text available for ${att.key}`);

    const offset = Math.max(0, parseInt(data.offset || 0));
    const length = clampLimit(data.length, 40000, 200000);
    return {
      attachmentKey: att.key,
      source,
      totalChars: text.length,
      offset,
      text: text.substring(offset, offset + length),
      hasMore: offset + length < text.length,
    };
  },

  // ---- Writes ----

  // { parentKey?, html, tags?, collection? } -- without parentKey, creates a standalone note
  async create_note(data) {
    if (!data.html) throw new BridgeError(400, "Missing 'html'");
    const note = new Zotero.Item("note");
    note.libraryID = libraryID();
    if (data.parentKey) {
      note.parentKey = topLevel(getRegularItem(data.parentKey)).key;
    }
    else if (data.collection) {
      note.setCollections([getCollection(data.collection).key]);
    }
    note.setNote(data.html);
    for (const tag of new Set([AGENT_TAG, ...(data.tags || [])])) note.addTag(tag);
    await note.saveTx();
    return Serialize.note(note);
  },

  // { key, html, force? } -- only notes tagged AGENT_TAG unless force is set
  async update_note(data) {
    const note = getItem(data.key);
    if (!note.isNote()) throw new BridgeError(400, `${data.key} is not a note`);
    if (!data.html) throw new BridgeError(400, "Missing 'html'");
    if (!data.force && !note.hasTag(AGENT_TAG)) {
      throw new BridgeError(409, `Note ${data.key} was not written by an agent (no '${AGENT_TAG}' tag); `
        + "only overwrite it if the user explicitly asked, by passing force");
    }
    note.setNote(data.html);
    await note.saveTx();
    return Serialize.note(note);
  },

  // { name, parentKey? }
  async create_collection(data) {
    if (!data.name) throw new BridgeError(400, "Missing 'name'");
    const c = new Zotero.Collection();
    c.libraryID = libraryID();
    c.name = data.name;
    if (data.parentKey) c.parentKey = getCollection(data.parentKey).key;
    await c.saveTx();
    return Serialize.collection(c);
  },

  // { keys, collection }
  async add_to_collection(data) {
    const c = getCollection(data.collection);
    const items = getKeys(data).map(topLevel);
    for (const item of items) item.addToCollection(c.key);
    await saveAll(items);
    return { collection: Serialize.collection(c), keys: items.map((i) => i.key) };
  },

  async remove_from_collection(data) {
    const c = getCollection(data.collection);
    const items = getKeys(data).map(topLevel);
    for (const item of items) item.removeFromCollection(c.key);
    await saveAll(items);
    return { collection: Serialize.collection(c), keys: items.map((i) => i.key) };
  },

  // { keys, tags }
  async add_tags(data) {
    const items = getKeys(data);
    for (const item of items) {
      for (const tag of data.tags || []) item.addTag(tag);
    }
    await saveAll(items);
    return { keys: items.map((i) => i.key), tags: data.tags };
  },

  async remove_tags(data) {
    const items = getKeys(data);
    for (const item of items) {
      for (const tag of data.tags || []) item.removeTag(tag);
    }
    await saveAll(items);
    return { keys: items.map((i) => i.key), tags: data.tags };
  },

  // { key, fields: { fieldName: value, ..., creators?: [{firstName,lastName,creatorType}|{name,creatorType}] } }
  async update_fields(data) {
    const item = getRegularItem(data.key);
    const fields = { ...(data.fields || {}) };
    if (fields.creators) {
      item.setCreators(fields.creators);
      delete fields.creators;
    }
    for (const [field, value] of Object.entries(fields)) {
      const fieldID = Zotero.ItemFields.getID(field);
      if (!fieldID || !Zotero.ItemFields.isValidForType(fieldID, item.itemTypeID)) {
        throw new BridgeError(400, `'${field}' is not a valid field for ${item.itemType}`);
      }
      item.setField(field, value);
    }
    await item.saveTx();
    return Serialize.full(item);
  },

  // { keys } -- moves to the Zotero trash, never deletes
  async trash_items(data) {
    const items = getKeys(data);
    await Zotero.Items.trashTx(items.map((i) => i.id));
    return { trashed: items.map((i) => i.key) };
  },

  // { identifier, collection?, tags?, attachPDF? } -- DOI, arXiv ID, ISBN, PMID or URL
  async add_item(data) {
    const text = (data.identifier || "").trim();
    if (!text) throw new BridgeError(400, "Missing 'identifier'");
    const collections = data.collection ? [getCollection(data.collection).id] : false;
    const options = { libraryID: libraryID(), collections, saveAttachments: data.attachPDF !== false };

    let items;
    const identifiers = Zotero.Utilities.extractIdentifiers(text);
    if (identifiers.length) {
      const existing = await findExisting(identifiers[0]);
      if (existing) {
        return { alreadyExists: true, items: [await Serialize.summary(topLevel(existing))] };
      }
      items = await translateIdentifier(identifiers[0], options);
    }
    else if (/^https?:\/\//i.test(text)) {
      items = await translateURL(text, options);
    }
    else {
      throw new BridgeError(400, `No DOI, arXiv ID, ISBN, PMID or URL found in '${text}'`);
    }
    if (!items.length) throw new BridgeError(404, `Lookup found nothing for '${text}'`);

    if ((data.tags || []).length) {
      for (const item of items) {
        for (const tag of data.tags) item.addTag(tag);
      }
      await saveAll(items);
    }
    const results = [];
    for (const item of items) results.push(await Serialize.summary(item));
    return { alreadyExists: false, items: results };
  },

  // { attachmentKey, type, position: {pageIndex, rects}, sortIndex, pageLabel, text?, comment?, color?, tags? }
  // The caller locates the text in the PDF; positions use PDF coordinates like Zotero's reader.
  async create_annotation(data) {
    const att = getItem(data.attachmentKey);
    if (!att.isPDFAttachment()) throw new BridgeError(400, `${data.attachmentKey} is not a PDF attachment`);
    if (!["highlight", "underline", "note"].includes(data.type)) {
      throw new BridgeError(400, "type must be highlight, underline or note");
    }
    const position = data.position || {};
    if (!Number.isInteger(position.pageIndex) || !Array.isArray(position.rects) || !position.rects.length) {
      throw new BridgeError(400, "position needs an integer pageIndex and a non-empty rects list");
    }
    const tags = [...new Set([AGENT_TAG, ...(data.tags || [])])].map((name) => ({ name }));
    const ann = await Zotero.Annotations.saveFromJSON(att, {
      key: Zotero.DataObjectUtilities.generateKey(),
      type: data.type,
      text: data.text || "",
      comment: data.comment || "",
      color: data.color || "#ffd400",
      pageLabel: data.pageLabel || String(position.pageIndex + 1),
      sortIndex: data.sortIndex,
      position: { pageIndex: position.pageIndex, rects: position.rects },
      tags,
    });
    return Serialize.annotation(ann, att);
  },

  // { key, url? | path? } -- with neither, uses Zotero's "Find Available PDF"
  async attach_pdf(data) {
    const item = topLevel(getRegularItem(data.key));
    let attachment;
    if (data.url) {
      attachment = await Zotero.Attachments.importFromURL({
        libraryID: libraryID(), url: data.url, parentItemID: item.id,
      });
    }
    else if (data.path) {
      if (!(await IOUtils.exists(data.path))) throw new BridgeError(404, `No file at ${data.path}`);
      attachment = await Zotero.Attachments.importFromFile({ file: data.path, parentItemID: item.id });
    }
    else {
      attachment = await Zotero.Attachments.addAvailableFile(item);
      if (!attachment) throw new BridgeError(404, `No open-access PDF found for ${item.key}`);
    }
    return Serialize.attachment(attachment);
  },
};

function makeEndpoint(name, handler) {
  const Endpoint = function () {};
  Endpoint.prototype = {
    supportedMethods: ["POST"],
    supportedDataTypes: ["application/json"],
    async init(req) {
      const json = (status, body) => [status, "application/json", JSON.stringify(body)];
      if (req.headers["x-mcp-bridge-token"] !== MCPBridge.token) {
        return json(403, { error: "Invalid or missing X-MCP-Bridge-Token" });
      }
      try {
        return json(200, await handler(req.data || {}));
      }
      catch (e) {
        if (e instanceof BridgeError) return json(e.status, { error: e.message });
        Zotero.logError(e);
        return json(500, { error: String(e && e.message || e) });
      }
    },
  };
  return Endpoint;
}

var MCPBridge = {
  version: null,
  token: null,

  async startup({ version }) {
    this.version = version;
    await this.ensureToken();
    for (const [name, handler] of Object.entries(handlers)) {
      Zotero.Server.Endpoints[PREFIX + name] = makeEndpoint(name, handler);
    }
    Zotero.debug(`MCP Bridge ${version}: registered ${Object.keys(handlers).length} endpoints`);
  },

  shutdown() {
    for (const name of Object.keys(handlers)) {
      delete Zotero.Server.Endpoints[PREFIX + name];
    }
  },

  // The token lives in prefs and is mirrored to a file the MCP server can read
  async ensureToken() {
    let token = Zotero.Prefs.get(TOKEN_PREF, true);
    if (!token) {
      token = Zotero.Utilities.randomString(40);
      Zotero.Prefs.set(TOKEN_PREF, token, true);
    }
    this.token = token;
    const path = PathUtils.join(Zotero.DataDirectory.dir, TOKEN_FILE);
    await IOUtils.writeUTF8(path, token);
    await IOUtils.setPermissions(path, 0o600);
  },
};
