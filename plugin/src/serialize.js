/* global Zotero */
"use strict";

// Converts Zotero items into plain JSON for the MCP server.
var Serialize = {
  creatorsString(item) {
    const creators = item.getCreators();
    if (!creators.length) return "";
    const names = creators.map((c) => c.lastName || c.name || c.firstName || "");
    if (names.length > 3) return `${names[0]} et al.`;
    return names.join(", ");
  },

  year(item) {
    const date = item.getField("date", true, true); // "YYYY-MM-DD original"
    const year = date ? date.substring(0, 4) : "";
    return year && year !== "0000" ? year : "";
  },

  collectionKeys(item) {
    return item.getCollections().map((id) => Zotero.Collections.get(id).key);
  },

  async summary(item) {
    const attachments = Zotero.Items.get(item.getAttachments());
    let numAnnotations = 0;
    let hasPDF = false;
    for (const att of attachments) {
      if (att.isPDFAttachment()) hasPDF = true;
      if (att.isFileAttachment()) numAnnotations += att.getAnnotations().length;
    }
    return {
      key: item.key,
      itemType: item.itemType,
      title: item.getDisplayTitle(),
      creators: this.creatorsString(item),
      year: this.year(item),
      publication: item.getField("publicationTitle", false, true) || "",
      DOI: item.getField("DOI", false, true) || "",
      tags: item.getTags().map((t) => t.tag),
      collections: this.collectionKeys(item),
      hasPDF,
      numNotes: item.getNotes().length,
      numAnnotations,
      dateAdded: item.dateAdded,
    };
  },

  async attachment(att) {
    return {
      key: att.key,
      title: att.getField("title"),
      contentType: att.attachmentContentType || "",
      linkMode: att.attachmentLinkMode,
      path: att.isFileAttachment() ? await att.getFilePathAsync() || null : null,
      url: att.getField("url") || "",
      numAnnotations: att.isFileAttachment() ? att.getAnnotations().length : 0,
    };
  },

  async full(item) {
    const json = item.toJSON();
    delete json.relations;
    json.key = item.key;
    json.collectionNames = item.getCollections().map((id) => Zotero.Collections.get(id).name);
    json.attachments = [];
    for (const att of Zotero.Items.get(item.getAttachments())) {
      json.attachments.push(await this.attachment(att));
    }
    json.notes = Zotero.Items.get(item.getNotes()).map((n) => ({
      key: n.key,
      title: n.getNoteTitle(),
      tags: n.getTags().map((t) => t.tag),
    }));
    return json;
  },

  note(note) {
    return {
      key: note.key,
      parentKey: note.parentKey || null,
      title: note.getNoteTitle(),
      html: note.getNote(),
      tags: note.getTags().map((t) => t.tag),
      dateAdded: note.dateAdded,
      dateModified: note.dateModified,
    };
  },

  annotation(ann, attachment) {
    let pageIndex = null;
    try {
      pageIndex = JSON.parse(ann.annotationPosition).pageIndex ?? null;
    }
    catch (e) {}
    return {
      key: ann.key,
      attachmentKey: attachment.key,
      type: ann.annotationType,
      text: ann.annotationText || "",
      comment: ann.annotationComment || "",
      color: ann.annotationColor || "",
      pageLabel: ann.annotationPageLabel || "",
      pageIndex,
      sortIndex: ann.annotationSortIndex,
      tags: ann.getTags().map((t) => t.tag),
      dateModified: ann.dateModified,
    };
  },

  collection(c) {
    const parent = c.parentID ? Zotero.Collections.get(c.parentID) : null;
    return {
      key: c.key,
      name: c.name,
      parentKey: parent ? parent.key : null,
      numItems: c.getChildItems(true).length,
    };
  },
};
