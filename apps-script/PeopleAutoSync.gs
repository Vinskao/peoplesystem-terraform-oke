// PeopleAutoSync.gs: run syncPeople() automatically when memberMain changes.
// Lives in the Apps Script project "people-statistics" next to People.gs (source of truth: this file in
// peoplesystem-terraform-oke/apps-script/). Install once: run installPeopleAutoSync() from the editor.
//
// Why a timer and not onEdit/onChange: rows written through the Sheets API (AI agents) do not fire
// edit/change triggers. Every 10 minutes we hash memberMain and sync only when the hash changed, so
// any edit (by hand, by API, by another script) reaches the DB, and nothing is sent when nothing changed.
// syncPeople() is an upsert by name (no delete-all), so a repeated run is harmless.

const PEOPLE_AUTO_SYNC_HASH_KEY = "PEOPLE_AUTO_SYNC_HASH";
const PEOPLE_AUTO_SYNC_MINUTES = 10;

function autoSyncPeople() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;            // a previous run is still syncing
  try {
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(PEOPLE_SHEET_NAME);
    const values = sheet.getDataRange().getValues();
    const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, JSON.stringify(values),
      Utilities.Charset.UTF_8);
    const hash = Utilities.base64Encode(digest);
    const props = PropertiesService.getScriptProperties();
    if (props.getProperty(PEOPLE_AUTO_SYNC_HASH_KEY) === hash) return;
    syncPeople();                              // throws on any error: the hash is not saved, next run retries
    props.setProperty(PEOPLE_AUTO_SYNC_HASH_KEY, hash);
    Logger.log("autoSyncPeople: memberMain changed, synced " + (values.length - 1) + " rows");
  } finally {
    lock.releaseLock();
  }
}

// Run once from the editor. Safe to run again: it replaces its own trigger.
function installPeopleAutoSync() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === "autoSyncPeople"; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger("autoSyncPeople").timeBased().everyMinutes(PEOPLE_AUTO_SYNC_MINUTES).create();
  Logger.log("autoSyncPeople installed: every " + PEOPLE_AUTO_SYNC_MINUTES + " minutes");
}

function uninstallPeopleAutoSync() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === "autoSyncPeople"; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  PropertiesService.getScriptProperties().deleteProperty(PEOPLE_AUTO_SYNC_HASH_KEY);
}
