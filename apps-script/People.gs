const PEOPLE_SHEET_NAME = "memberMain";
const PEOPLE_POST_URL = "https://peoplesystem.tatdvsonorth.com/tymg/people/insert-multiple";

function syncPeople() {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(PEOPLE_SHEET_NAME);
  const data = sheet.getDataRange().getValues();
  const headers = data[0];
  const rows = data.slice(1);
  const now = new Date().toISOString();

  const props = PropertiesService.getScriptProperties();

  const payloads = rows
    .filter(row => row.join("").trim() !== "")
    .map(row => {
      const obj = {};
      row.forEach((cell, i) => { obj[headers[i]] = cell; });
      const trait = String(obj["trait"] ?? "").trim();
      if (trait && trait !== "dominant" && trait !== "submissive") {
        throw new Error("Invalid trait for " + obj["name"] + ": expected dominant or submissive.");
      }
      return {
        firstName:       String(obj["firstName"] ?? "").trim() || undefined,
        lastName:        String(obj["lastName"] ?? "").trim() || undefined,
        codeFirstName:   String(obj["codeFirstName"] ?? "").trim() || undefined,
        codeLastName:    String(obj["codeLastName"] ?? "").trim() || undefined,
        title:           String(obj["title"] ?? "").trim() || undefined,
        name:            obj["name"]            || "",
        physicPower:     parseInt(obj["physicPower"]  || 0),
        magicPower:      parseInt(obj["magicPower"]   || 0),
        utilityPower:    parseInt(obj["utilityPower"] || 0),
        dob:             obj["dob"]             || "",
        race:            obj["race"]            || "",
        attributes:      obj["attributes"]      || "",
        gender:          obj["gender"]          || "",
        assSize:         obj["assSize"]         || "",
        boobsSize:       obj["boobsSize"]       || "",
        heightCm:        parseInt(obj["heightCm"]  || 0),
        weightKg:        parseInt(obj["weightKg"]  || 0),
        profession:      obj["profession"]      || "",
        combat:          obj["combat"]          || "",
        favoriteFoods:   obj["favoriteFoods"]   || "",
        job:             obj["job"]             || "",
        trait:           trait || undefined,
        physics:         obj["physics"]         || "",

        personality:     obj["personality"]     || "",
        interest:        obj["interest"]        || "",
        likes:           obj["likes"]           || "",
        dislikes:        obj["dislikes"]        || "",
        concubine:       obj["concubine"]       || "",
        faction:         obj["faction"]         || "",
        armyId:          parseInt(obj["armyId"]       || 0),
        armyName:        obj["armyName"]        || "",
        deptId:          parseInt(obj["deptId"]       || 0),
        deptName:        obj["deptName"]        || "",
        originArmyId:    parseInt(obj["originArmyId"] || 0),
        originArmyName:  obj["originArmyName"]  || "",
        gaveBirth:       parseBoolean(obj["gaveBirth"]),
        email:           obj["email"]           || "",
        age:             parseInt(obj["age"]    || 0),
        proxy:           obj["proxy"]           || "",
        baseAttributes:  obj["baseAttributes"]  || "",
        bonusAttributes: obj["bonusAttributes"] || "",
        stateAttributes: obj["stateAttributes"] || "",
        embedding:       obj["embedding"]       || "",
        createdAt:       obj["createdAt"]       || now,
        updatedAt:       obj["updatedAt"]       || now
      };
    });

  if (!payloads.length) throw new Error("No data rows; sync aborted.");
  const seen = new Map();
  payloads.forEach(function(p, i) {
    p.name = String(p.name).trim();
    if (!p.name) throw new Error("Blank name at data row " + (i + 2));
    if (seen.has(p.name)) throw new Error("Duplicate name: " + p.name + "; resolve source rows before syncing.");
    seen.set(p.name, true);
  });
  const token = peopleSyncAccessToken_();
  const res = fetchWithRetry_(PEOPLE_POST_URL, {
    method: "post", contentType: "application/json",
    headers: { Authorization: "Bearer " + token },
    payload: JSON.stringify(payloads), muteHttpExceptions: true
  });
  const status = res.getResponseCode();
  if (status !== 200 && status !== 202) throw new Error("People upsert HTTP " + status);
  Logger.log("People upsert " + (status === 202 ? "accepted (processing pending)" : "completed") + ": " + payloads.length + " rows; HTTP " + status);
}
function parseBoolean(value) {
  return value === true || value === 1 || ["true", "1"].includes(String(value).trim().toLowerCase());
}
function peopleSyncAccessToken_() {
  const cache = CacheService.getScriptCache();
  const key = "people-sheet-sync-access-token-v1";
  let cached = cache.get(key);
  if (cached) return cached;
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) throw new Error("Token refresh busy; retry later.");
  try {
    cached = cache.get(key);
    if (cached) return cached;
    const props = PropertiesService.getScriptProperties();
    const clientId = props.getProperty("PEOPLE_SYNC_CLIENT_ID");
    const secret = props.getProperty("PEOPLE_SYNC_CLIENT_SECRET");
    if (!clientId || !secret) throw new Error("Missing sync credentials in Script Properties.");
    const res = UrlFetchApp.fetch("https://peoplesystem.tatdvsonorth.com/sso/realms/PeopleSystem/protocol/openid-connect/token", {
      method: "post", payload: { grant_type: "client_credentials", client_id: clientId, client_secret: secret },
      muteHttpExceptions: true
    });
    if (res.getResponseCode() !== 200) throw new Error("People sync token HTTP " + res.getResponseCode());
    const data = JSON.parse(res.getContentText());
    if (!data.access_token) throw new Error("Token response missing access_token.");
    const ttl = Math.floor(Number(data.expires_in)) - 30;
    if (ttl > 0) cache.put(key, data.access_token, Math.min(ttl, 21600));
    return data.access_token;
  } finally { lock.releaseLock(); }
}
// Empty list is rejected by backend validation before any records change.
function verifyPeopleSyncAuth() {
  const token = peopleSyncAccessToken_();
  const res = UrlFetchApp.fetch(PEOPLE_POST_URL.replace("/tymg/", "/tymb/"), {
    method: "post", contentType: "application/json",
    headers: { Authorization: "Bearer " + token }, payload: "[]", muteHttpExceptions: true
  });
  const status = res.getResponseCode();
  if (status !== 400) throw new Error("Expected authorized validation rejection HTTP 400; received HTTP " + status);
  Logger.log("People sync authentication verified: backend reached; empty list rejected (HTTP 400); no records changed.");
}
