// GreetingSync.gs: the greetings tab (name / kind / chinese / english) is where Maya's welcome and idle-reminder
// lines are edited. kind is welcome or saucy; a character picks one line at random.
// Same Apps Script project as People.gs; reuses peopleSyncAccessToken_().
// Install once: run installGreetingSync() from the editor. It fills an empty tab with the lines the site uses now,
// then sends the tab every 10 minutes whenever it changed.

const GREETING_SHEET = "greetings";
const GREETING_URL = "https://tymultiverse.cc/maya-sawa/qa/greetings";
const GREETING_HASH_KEY = "GREETING_HASH";
const GREETING_HEADER = ["name", "kind", "chinese", "english"];

function greetingRequest_(url, options) {
  options.headers = { Authorization: "Bearer " + peopleSyncAccessToken_() };
  options.muteHttpExceptions = true;
  const res = UrlFetchApp.fetch(url, options);
  if (res.getResponseCode() !== 200) throw new Error("greetings HTTP " + res.getResponseCode() + ": " + res.getContentText().slice(0, 200));
  return JSON.parse(res.getContentText());
}

function greetingSheet_() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  return book.getSheetByName(GREETING_SHEET) || book.insertSheet(GREETING_SHEET);
}

// Only fills an empty tab; typed lines are never replaced.
function fillGreetings() {
  const sheet = greetingSheet_();
  if (sheet.getLastRow() > 1) return;
  const items = greetingRequest_(GREETING_URL + "/all", { method: "get" }).items;
  const rows = [GREETING_HEADER].concat(items.map(function (item) {
    return GREETING_HEADER.map(function (key) { return item[key]; });
  }));
  sheet.getRange(1, 1, rows.length, GREETING_HEADER.length).setValues(rows);
  sheet.setFrozenRows(1);
}

function syncGreetings() {
  const items = greetingSheet_().getDataRange().getValues().slice(1).map(function (row) {
    return { name: row[0], kind: row[1], chinese: row[2], english: row[3] };
  });
  const hash = Utilities.base64Encode(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, JSON.stringify(items), Utilities.Charset.UTF_8));
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty(GREETING_HASH_KEY) === hash) return;
  const result = greetingRequest_(GREETING_URL, { method: "put", contentType: "application/json", payload: JSON.stringify({ items: items }) });
  props.setProperty(GREETING_HASH_KEY, hash);
  Logger.log("greetings saved " + result.saved + "; rejected: " + JSON.stringify(result.rejected));
}

function installGreetingSync() {
  fillGreetings();
  syncGreetings();
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === "syncGreetings"; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger("syncGreetings").timeBased().everyMinutes(10).create();
}
