const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(require('node:path').join(__dirname, 'People.gs'), 'utf8');

function sync(rows) {
  const bodies = [];
  const context = vm.createContext({
    SpreadsheetApp: { getActiveSpreadsheet: () => ({
      getSheetByName: () => ({ getDataRange: () => ({ getValues: () => rows }) })
    }) },
    PropertiesService: { getScriptProperties: () => ({}) },
    Logger: { log() {} }
  });
  vm.runInContext(source, context);
  context.peopleSyncAccessToken_ = () => 'fixture-token';
  context.fetchWithRetry_ = (_, request) => {
    bodies.push(JSON.parse(request.payload));
    return { getResponseCode: () => 202 };
  };
  return { run: () => context.syncPeople(), bodies };
}

test('sync reads both trait values by header with a movable column', () => {
  for (const rows of [
    [['name', 'trait'], ['Alpha', 'dominant'], ['Beta', 'submissive']],
    [['trait', 'name'], ['dominant', 'Alpha'], ['submissive', 'Beta']]
  ]) {
    const syncRun = sync(rows);
    syncRun.run();
    assert.deepEqual(syncRun.bodies[0].map(p => p.trait), ['dominant', 'submissive']);
  }
});

test('sync omits blank trait and rejects other values before posting', () => {
  const blank = sync([['name', 'trait'], ['Alpha', '']]);
  blank.run();
  assert.equal(Object.hasOwn(blank.bodies[0][0], 'trait'), false);

  const invalid = sync([['name', 'trait'], ['Alpha', 'other']]);
  assert.throws(invalid.run, /Invalid trait/);
  assert.deepEqual(invalid.bodies, []);
});

test('confidential column pp never leaves the sheet, and a new column is not sent by itself', () => {
  const run = sync([['name', 'email', 'pp', 'somethingNew'], ['Alpha', 'alpha@example.test', 'invented secret', 'x']]);
  run.run();
  assert.equal(JSON.stringify(run.bodies).includes('invented secret'), false);
  assert.equal(Object.hasOwn(run.bodies[0][0], 'pp'), false);
  assert.equal(Object.hasOwn(run.bodies[0][0], 'somethingNew'), false);
});

test('every script talks to the current site, not the retired domain', () => {
  for (const file of fs.readdirSync(__dirname).filter(name => name.endsWith('.gs'))) {
    const hosts = [...fs.readFileSync(require('node:path').join(__dirname, file), 'utf8').matchAll(/https:\/\/([^/"]+)/g)].map(m => m[1]);
    assert.deepEqual(hosts.filter(host => host.includes('tatdvsonorth')), [], file);
  }
});
