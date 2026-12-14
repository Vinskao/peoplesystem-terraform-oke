// ChatConfigSync.gs: the chatConfig tab (key / value / 說明) is where Maya's chat wording and settings are edited.
// Same Apps Script project as People.gs; reuses peopleSyncAccessToken_(). A blank value keeps the built-in default.
// Install once: run installChatConfigSync() from the editor. It fills blank cells with what the chat uses now,
// then sends the tab every 10 minutes whenever it changed.

const CHAT_CONFIG_SHEET = "chatConfig";
const CHAT_CONFIG_URL = "https://tymultiverse.cc/maya-sawa/qa/chat-config";
const CHAT_CONFIG_HASH_KEY = "CHAT_CONFIG_HASH";

function chatConfigRequest_(options) {
  options.headers = { Authorization: "Bearer " + peopleSyncAccessToken_() };
  options.muteHttpExceptions = true;
  const res = UrlFetchApp.fetch(CHAT_CONFIG_URL, options);
  if (res.getResponseCode() !== 200) throw new Error("chat-config HTTP " + res.getResponseCode() + ": " + res.getContentText().slice(0, 200));
  return JSON.parse(res.getContentText());
}

function chatConfigSheet_() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = book.getSheetByName(CHAT_CONFIG_SHEET) || book.insertSheet(CHAT_CONFIG_SHEET);
  if (!sheet.getLastRow()) sheet.appendRow(["key", "value", "說明"]);
  return sheet;
}

// Writes only into blank value cells and appends keys the tab does not have yet; typed values are never replaced.
function fillChatConfig() {
  const sheet = chatConfigSheet_();
  const rows = sheet.getDataRange().getValues();
  const at = {};
  rows.forEach(function (row, i) { if (i) at[String(row[0]).trim()] = i; });
  chatConfigRequest_({ method: "get" }).items.forEach(function (item) {
    if (!(item.key in at)) sheet.appendRow([item.key, item.value, ""]);
    else if (String(rows[at[item.key]][1]).trim() === "") sheet.getRange(at[item.key] + 1, 2).setValue(item.value);
  });
}

function syncChatConfig() {
  const items = {};
  chatConfigSheet_().getDataRange().getValues().slice(1).forEach(function (row) {
    const key = String(row[0]).trim();
    if (key) items[key] = String(row[1]);
  });
  const hash = Utilities.base64Encode(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, JSON.stringify(items), Utilities.Charset.UTF_8));
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty(CHAT_CONFIG_HASH_KEY) === hash) return;
  const result = chatConfigRequest_({ method: "put", contentType: "application/json", payload: JSON.stringify({ items: items }) });
  props.setProperty(CHAT_CONFIG_HASH_KEY, hash);
  Logger.log("chat-config saved " + result.saved + "; rejected: " + JSON.stringify(result.rejected));
}

function installChatConfigSync() {
  fillChatConfig();
  syncChatConfig();
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === "syncChatConfig"; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger("syncChatConfig").timeBased().everyMinutes(10).create();
}
