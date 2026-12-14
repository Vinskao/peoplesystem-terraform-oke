// WeaponAutoSync.gs: run syncWeapons() automatically when weaponMain changes.
// Lives in the Apps Script project "people-statistics" next to Weapon.gs (which defines syncWeapons and
// WEAPON_SHEET_NAME). Install once: run installWeaponAutoSync() from the editor.
//
// Same design as PeopleAutoSync.gs: a timer plus a content hash, because Sheets API writes do not fire
// edit/change triggers. syncWeapons() is an upsert by weapon name, so a repeated run is harmless.
// HTTP 202 (accepted, still processing) counts as success: if the backend fails afterwards, run
// syncWeapons() by hand.

const WEAPON_AUTO_SYNC_HASH_KEY = "WEAPON_AUTO_SYNC_HASH";
const WEAPON_AUTO_SYNC_MINUTES = 10;

function autoSyncWeapons() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;            // another sync is still running
  try {
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(WEAPON_SHEET_NAME);
    const values = sheet.getDataRange().getValues();
    const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, JSON.stringify(values),
      Utilities.Charset.UTF_8);
    const hash = Utilities.base64Encode(digest);
    const props = PropertiesService.getScriptProperties();
    if (props.getProperty(WEAPON_AUTO_SYNC_HASH_KEY) === hash) return;
    syncWeapons();                            // throws on any error: the hash is not saved, next run retries
    props.setProperty(WEAPON_AUTO_SYNC_HASH_KEY, hash);
    Logger.log("autoSyncWeapons: weaponMain changed, synced " + (values.length - 1) + " rows");
  } finally {
    lock.releaseLock();
  }
}

// Run once from the editor. Safe to run again: it replaces its own trigger.
function installWeaponAutoSync() {
  uninstallWeaponAutoSync();
  ScriptApp.newTrigger("autoSyncWeapons").timeBased().everyMinutes(WEAPON_AUTO_SYNC_MINUTES).create();
  Logger.log("autoSyncWeapons installed: every " + WEAPON_AUTO_SYNC_MINUTES + " minutes");
}

function uninstallWeaponAutoSync() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === "autoSyncWeapons"; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  PropertiesService.getScriptProperties().deleteProperty(WEAPON_AUTO_SYNC_HASH_KEY);
}
