// node --test apps-script/WeaponAutoSync.test.cjs
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function load() {
  const state = { values: [["weapon", "baseDamage"], ["Sword", 1]], props: {}, syncs: 0, fail: false,
    locked: false, triggers: [{ getHandlerFunction: () => "autoSyncPeople" }] };
  const context = {
    WEAPON_SHEET_NAME: "weaponMain",
    syncWeapons: () => { if (state.fail) throw new Error("boom"); state.syncs++; },
    Logger: { log() {} },
    LockService: { getScriptLock: () => ({ tryLock: () => !state.locked, releaseLock() {} }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({
      getSheetByName: (n) => n === "weaponMain" ? { getDataRange: () => ({ getValues: () => state.values }) } : null }) },
    Utilities: { DigestAlgorithm: {}, Charset: {}, computeDigest: (a, s) => s, base64Encode: (s) => s },
    PropertiesService: { getScriptProperties: () => ({
      getProperty: (k) => state.props[k] ?? null,
      setProperty: (k, v) => { state.props[k] = v; },
      deleteProperty: (k) => { delete state.props[k]; } }) },
    ScriptApp: {
      getProjectTriggers: () => [...state.triggers],
      deleteTrigger: (t) => { state.triggers.splice(state.triggers.indexOf(t), 1); },
      newTrigger: (name) => ({ timeBased: () => ({ everyMinutes: () => ({
        create: () => state.triggers.push({ getHandlerFunction: () => name }) }) }) }),
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "WeaponAutoSync.gs"), "utf8"), context);
  return { context, state, handlers: () => state.triggers.map((t) => t.getHandlerFunction()) };
}

test("syncs only when weaponMain changed", () => {
  const { context, state } = load();
  context.autoSyncWeapons();
  context.autoSyncWeapons();
  assert.strictEqual(state.syncs, 1);
  state.values = [["weapon", "baseDamage"], ["Sword", 2]];
  context.autoSyncWeapons();
  assert.strictEqual(state.syncs, 2);
});

test("a failed sync is retried on the next run", () => {
  const { context, state } = load();
  state.fail = true;
  assert.throws(() => context.autoSyncWeapons(), /boom/);
  state.fail = false;
  context.autoSyncWeapons();
  assert.strictEqual(state.syncs, 1);
});

test("skips while another run holds the lock", () => {
  const { context, state } = load();
  state.locked = true;
  context.autoSyncWeapons();
  assert.strictEqual(state.syncs, 0);
});

test("install and uninstall touch only the weapon trigger", () => {
  const { context, handlers } = load();
  context.installWeaponAutoSync();
  context.installWeaponAutoSync();
  assert.deepStrictEqual(handlers(), ["autoSyncPeople", "autoSyncWeapons"]);
  context.uninstallWeaponAutoSync();
  assert.deepStrictEqual(handlers(), ["autoSyncPeople"]);
});
