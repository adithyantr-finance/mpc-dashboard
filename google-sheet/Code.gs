/**
 * MPC Dashboard - Google Sheet data hub
 * ------------------------------------------------------------------
 * Paste this whole file into your Google Sheet: Extensions > Apps Script,
 * replace everything in Code.gs, click Save, then reload the Sheet and use
 * the "MPC Dashboard" menu. Full steps: google-sheet/SETUP.md in the repository.
 *
 * Tabs it manages:
 *   Entry       - YOU type new values here (or use "Add value" on the dashboard)
 *   Latest      - one row per indicator: latest value, status, next release
 *   History     - every observation since 2000 (date, indicator, value, source)
 *   Monthly     - one row per month since 2000, one column per indicator (good for charts)
 *   Indicators  - list of indicators, units, frequency and source links
 *   How to use  - short guide
 * Latest, History, Monthly and Indicators are rebuilt from the dashboard every 6 hours:
 * do not type in them (add your own tabs for your own analysis instead).
 */

const HISTORY_URL = "https://adithyantr-finance.github.io/mpc-dashboard/data/history.json";
const DASHBOARD_LINK = "https://adithyantr-finance.github.io/mpc-dashboard/";
const ENTRY_HEADERS = ["Date", "Indicator", "Value", "Note", "Added via", "Added at"];
const ORIGIN_NAMES = {
  yahoo: "Yahoo Finance", fred: "FRED", fred_diff: "FRED (computed)", rbi_home: "RBI website", worldbank: "World Bank", imf: "IMF",
  rbi_press: "RBI press release", rbi_iesh: "RBI household survey", nsdl_fpi: "NSDL", cwc: "CWC bulletin",
  manual: "Typed in (GitHub file)", sheet: "Typed in (this Sheet)", seed: "Typed in (RBI announcements)", computed: "Computed",
};
const FILL_TEXT = "✎ Fill manually";   // same red label as on the dashboard cards
const STATUS_NAMES = { good: "✔ Good", watch: "▲ Watch", bad: "✖ Bad", info: "● Info", nodata: "○ No data" };
const LEAN_NAMES = { hike: "Hike", hold: "Hold", cut: "Cut" };
const FREQ_NAMES = { D: "Daily", W: "Weekly", F: "Fortnightly", M: "Monthly", Q: "Quarterly", H: "Half-yearly", A: "Annual", E: "Per event", S: "Seasonal" };

// ================================================================ pure helpers (no Sheet access)
function pickLabel_(ind) { return ind.id + " · " + ind.name; }

function toDate_(iso) {               // "2026-12-31" -> Date at local midnight
  const p = String(iso).split("-").map(Number);
  return new Date(p[0], (p[1] || 1) - 1, p[2] || 1);
}

// how the latest figure arrives: you type it in, it is fetched, or it is computed from others
function updatesBy_(i) {
  if (i.derived) return "Computed";
  return (i.by_hand != null ? i.by_hand : i.manual) ? FILL_TEXT : "Automatic";
}

function buildIndicatorRows_(h) {
  return h.indicators.map((i) => [
    i.id, pickLabel_(i), i.name, i.group, (i.unit || "").trim(), FREQ_NAMES[i.freq] || i.freq,
    updatesBy_(i),
    i.first_date ? toDate_(i.first_date) : "", i.series.length, i.release || "", i.source_name, i.source_url,
  ]);
}

function buildLatestRows_(h) {
  return h.indicators.map((i) => {
    const change = i.last != null && i.prev != null ? Math.round((i.last - i.prev) * 10000) / 10000 : "";
    return [
      i.name, i.id, i.group, i.last == null ? "" : i.last, (i.unit || "").trim(),
      i.last_date ? toDate_(i.last_date) : "", i.prev == null ? "" : i.prev, change,
      STATUS_NAMES[i.status] || "", LEAN_NAMES[i.signal] || "", i.status_text || "",
      i.next_release || "", DASHBOARD_LINK + "#" + i.id, i.source_url, updatesBy_(i),
    ];
  });
}

function buildHistoryRows_(h) {
  const rows = [];
  h.indicators.forEach((i) => {
    i.series.forEach((p) => {
      rows.push([toDate_(p[0]), i.id, i.name, p[1], (i.unit || "").trim(), ORIGIN_NAMES[p[2]] || p[2] || "", (i.notes || {})[p[0]] || ""]);
    });
  });
  return rows;
}

// one row per month from h.start, value = last observation in that month
function buildMonthlyRows_(h) {
  const keyOf = (iso) => +iso.slice(0, 4) * 12 + (+iso.slice(5, 7) - 1);
  const now = new Date(), nowKey = now.getFullYear() * 12 + now.getMonth();
  const first = keyOf(h.start);
  let last = first;
  h.indicators.forEach((i) => i.series.forEach((p) => { const k = keyOf(p[0]); if (k > last && k <= nowKey) last = k; }));
  const keys = [];
  for (let k = first; k <= last; k++) keys.push(k);
  const header = ["Month"].concat(h.indicators.map((i) => i.name + ((i.unit || "").trim() ? " (" + i.unit.trim() + ")" : "")));
  const idx = {};
  keys.forEach((k, r) => (idx[k] = r));
  const grid = keys.map((k) => [new Date(Math.floor(k / 12), k % 12, 1)].concat(h.indicators.map(() => "")));
  h.indicators.forEach((i, c) => i.series.forEach((p) => {
    const k = +p[0].slice(0, 4) * 12 + (+p[0].slice(5, 7) - 1);
    if (idx[k] != null) grid[idx[k]][c + 1] = p[1];   // series is in date order, so the last one in a month wins
  }));
  return [header].concat(grid);
}

// checks one entry; returns {ok, row:[date,label,value,note], error}
function validateEntry_(e, indicators) {
  const ind = indicators.find((i) => i.id === String(e.id || "").trim());
  if (!ind) return { ok: false, error: "Unknown indicator: " + e.id };
  if (ind.derived) return { ok: false, error: ind.name + " is computed automatically - no need to add it." };
  const dt = String(e.date || "").trim();
  if (!/^\d{4}-\d{2}(-\d{2})?$/.test(dt)) return { ok: false, error: "Date must look like 2026-12 or 2026-12-31." };
  const y = +dt.slice(0, 4), m = +dt.slice(5, 7);
  if (y < 1990 || y > 2100 || m < 1 || m > 12) return { ok: false, error: "That date doesn't look right: " + dt };
  const val = Number(String(e.value).replace(/,/g, "").trim());
  if (String(e.value).trim() === "" || !isFinite(val)) return { ok: false, error: "Value must be a number, e.g. 6.21" };
  const note = String(e.note || "").slice(0, 200);
  return { ok: true, row: [dt, pickLabel_(ind), val, note], ind: ind };
}

// ================================================================ Sheet helpers
function sheet_(name) {
  const ss = SpreadsheetApp.getActive();
  return ss.getSheetByName(name) || ss.insertSheet(name);
}

function writeTable_(sh, header, rows, formats) {
  sh.clearContents();
  const all = [header].concat(rows);
  if (sh.getMaxRows() < all.length + 5) sh.insertRowsAfter(sh.getMaxRows(), all.length + 5 - sh.getMaxRows());
  if (sh.getMaxColumns() < header.length) sh.insertColumnsAfter(sh.getMaxColumns(), header.length - sh.getMaxColumns());
  sh.getRange(1, 1, all.length, header.length).setValues(all);
  sh.getRange(1, 1, 1, header.length).setFontWeight("bold").setBackground("#e8eef7");
  sh.setFrozenRows(1);
  (formats || []).forEach(([col, fmt]) => { if (rows.length) sh.getRange(2, col, rows.length, 1).setNumberFormat(fmt); });
}

// colours the "How it updates" column: red and bold where you must fill the figure in yourself
function markFill_(sh, col, rows) {
  if (!rows.length) return;
  const fill = rows.map((r) => r[col - 1] === FILL_TEXT);
  sh.getRange(2, col, rows.length, 1)
    .setFontColors(fill.map((f) => [f ? "#b42324" : "#000000"]))
    .setFontWeights(fill.map((f) => [f ? "bold" : "normal"]));
}

function fetchHistory_() {
  const res = UrlFetchApp.fetch(HISTORY_URL + "?t=" + Date.now(), { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error("Could not download the dashboard data (HTTP " + res.getResponseCode() + ")");
  return JSON.parse(res.getContentText());
}

// ================================================================ menu actions
function onOpen() {
  SpreadsheetApp.getUi().createMenu("MPC Dashboard")
    .addItem("1. Set up this Sheet", "setup")
    .addItem("2. Set or change passcode", "setPasscode")
    .addSeparator()
    .addItem("Refresh data now", "refreshData")
    .addItem("Help", "showHelp")
    .addToUi();
}

function setup() {
  const ui = SpreadsheetApp.getUi();
  // Entry tab - the only tab you type in
  const en = sheet_("Entry");
  if (en.getLastRow() === 0) en.getRange(1, 1, 1, ENTRY_HEADERS.length).setValues([ENTRY_HEADERS]);
  en.getRange(1, 1, 1, ENTRY_HEADERS.length).setFontWeight("bold").setBackground("#fff4d6");
  en.setFrozenRows(1);
  en.getRange("A2:A").setNumberFormat("@");          // keep dates exactly as typed (2026-12 or 2026-12-31)
  en.getRange("F2:F").setNumberFormat("yyyy-mm-dd hh:mm");
  en.setColumnWidth(1, 110); en.setColumnWidth(2, 300); en.setColumnWidth(3, 90); en.setColumnWidth(4, 260);
  en.getRange("A2:A").setDataValidation(SpreadsheetApp.newDataValidation()
    .requireFormulaSatisfied('=OR(A2="",REGEXMATCH(TO_TEXT(A2),"^\\d{4}-\\d{2}(-\\d{2})?$"))')
    .setAllowInvalid(false).setHelpText("Type the period as 2026-12 (monthly) or 2026-12-31 (a day / quarter end).").build());
  en.getRange("C2:C").setDataValidation(SpreadsheetApp.newDataValidation()
    .requireNumberBetween(-1e9, 1e9).setAllowInvalid(false).setHelpText("Numbers only, e.g. 6.21 (no % sign).").build());

  refreshData();

  const ind = sheet_("Indicators");
  en.getRange("B2:B").setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInRange(ind.getRange("B2:B"), true).setAllowInvalid(true)
    .setHelpText("Pick the indicator from the list.").build());

  writeHelp_();
  ScriptApp.getProjectTriggers().filter((t) => t.getHandlerFunction() === "refreshData").forEach((t) => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger("refreshData").timeBased().everyHours(6).create();

  const ss = SpreadsheetApp.getActive();
  ["Entry", "Latest", "History", "Monthly", "Indicators", "How to use"].forEach((n, k) => {
    const s = ss.getSheetByName(n); if (s) { ss.setActiveSheet(s); ss.moveActiveSheet(k + 1); }
  });
  const blank = ss.getSheetByName("Sheet1");
  if (blank && blank.getLastRow() === 0 && ss.getSheets().length > 1) ss.deleteSheet(blank);
  ss.setActiveSheet(ss.getSheetByName("Entry"));
  const hasPass = !!PropertiesService.getScriptProperties().getProperty("PASSCODE");
  ui.alert("Setup done ✔",
    "Your Sheet now has all indicator history since 2000 and refreshes itself every 6 hours.\n\n" +
    (hasPass ? "Passcode is already set." : "Next: MPC Dashboard > 2. Set or change passcode.") +
    "\nThen deploy the web app (see SETUP.md, step 4).", ui.ButtonSet.OK);
}

function refreshData() {
  const h = fetchHistory_();
  const ind = sheet_("Indicators"), indRows = buildIndicatorRows_(h);
  writeTable_(ind,
    ["ID", "Pick from list", "Indicator", "Group", "Unit", "Frequency", "How it updates", "History starts", "Observations", "Release schedule", "Source", "Source link"],
    indRows, [[8, "yyyy-mm-dd"]]);
  markFill_(ind, 7, indRows);

  const lt = sheet_("Latest"), ltRows = buildLatestRows_(h);
  writeTable_(lt,
    ["Indicator", "ID", "Group", "Latest", "Unit", "Period", "Previous", "Change", "Status", "MPC lean", "What it means", "Next release", "Dashboard", "Source", "How it updates"],
    ltRows, [[6, "yyyy-mm-dd"]]);
  markFill_(lt, 15, ltRows);
  lt.getRange(1, 16).setValue("Dashboard data built: " + h.generated).setFontStyle("italic");
  writeHelp_();

  writeTable_(sheet_("History"), ["Date", "ID", "Indicator", "Value", "Unit", "Source", "Note"],
    buildHistoryRows_(h), [[1, "yyyy-mm-dd"]]);

  const mo = buildMonthlyRows_(h);
  writeTable_(sheet_("Monthly"), mo[0], mo.slice(1), [[1, "mmm yyyy"]]);
  return h.generated;
}

function setPasscode() {
  const ui = SpreadsheetApp.getUi();
  const r = ui.prompt("Set passcode",
    "Choose a passcode (at least 8 characters) used by the dashboard's 'Add value' form.\n" +
    "Don't reuse a password from another site. If you change it later, update the SHEET_PASSCODE secret on GitHub too.",
    ui.ButtonSet.OK_CANCEL);
  if (r.getSelectedButton() !== ui.Button.OK) return;
  const p = r.getResponseText().trim();
  if (p.length < 8) { ui.alert("Too short - use at least 8 characters."); return; }
  PropertiesService.getScriptProperties().setProperty("PASSCODE", p);
  CacheService.getScriptCache().remove("fails");
  ui.alert("Passcode saved ✔");
}

function showHelp() {
  SpreadsheetApp.getUi().alert("MPC Dashboard",
    "• Type new values in the Entry tab: Date (2026-12 or 2026-12-31), Indicator (pick from list), Value, Note.\n" +
    "• The dashboard looks for new values about once an hour; they usually show within a few hours.\n" +
    "• Latest, History, Monthly and Indicators are rebuilt automatically - don't type in them.\n" +
    "• Wrong entry? Delete or fix the row in Entry. File > Version history shows every change.",
    SpreadsheetApp.getUi().ButtonSet.OK);
}

function writeHelp_() {
  const sh = sheet_("How to use");
  sh.clearContents();
  const lines = [
    ["MPC Dashboard - data hub"],
    ["Dashboard: " + DASHBOARD_LINK],
    [""],
    ["ENTRY - the only tab you type in"],
    ["  Date: 2026-12 for a monthly figure, 2026-12-31 for a day or the last day of a quarter."],
    ["  Indicator: pick from the list. Value: number only (6.21, not 6.21%). Note: optional (e.g. 'MoSPI release 12-Jan')."],
    ["  The dashboard looks at this tab about once an hour, so a new value usually shows within a few hours. A value here beats any other source for the same date."],
    ["  To fix a mistake, edit or delete the row. File > Version history shows every change."],
    [""],
    ["LATEST - one row per indicator. HISTORY - every observation since 2000. MONTHLY - one column per indicator, good for charts."],
    ["  These are rebuilt every 6 hours (menu: MPC Dashboard > Refresh data now). Make your own tabs for your own analysis."],
    [""],
    ["Some series start later than 2000 because the source starts later (for example CPI 2011, India VIX 2008)."],
    ["Status and MPC lean are learning aids based on RBI targets and long-run ranges, not official assessments."],
    [""],
    ["'How it updates' (Latest and Indicators tabs): " + FILL_TEXT + " (in red) = no automatic source gives the latest figure, so type it in Entry after each release."],
    ["  Automatic = fetched by the dashboard several times a day. Computed = worked out from other indicators."],
  ];
  sh.getRange(1, 1, lines.length, 1).setValues(lines);
  sh.getRange("A1").setFontWeight("bold").setFontSize(14);
  [4, 10].forEach((r) => sh.getRange(r, 1).setFontWeight("bold"));
  sh.setColumnWidth(1, 900);
}

// ================================================================ web app (used by the dashboard and GitHub)
function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

function doGet() {
  return json_({ ok: true, service: "MPC dashboard data hub", note: "Use POST with your passcode." });
}

function doPost(e) {
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const cache = CacheService.getScriptCache();
    const fails = Number(cache.get("fails") || 0);
    if (fails >= 30) return json_({ ok: false, error: "Too many wrong passcodes. Try again in an hour." });
    const pass = PropertiesService.getScriptProperties().getProperty("PASSCODE");
    if (!pass) return json_({ ok: false, error: "No passcode set yet. In the Sheet: MPC Dashboard > Set or change passcode." });
    if (String(body.passcode || "") !== pass) {
      cache.put("fails", String(fails + 1), 3600);
      Utilities.sleep(1500);
      return json_({ ok: false, error: "Wrong passcode." });
    }
    const en = sheet_("Entry");

    if (body.action === "check") return json_({ ok: true });

    if (body.action === "entries") {          // GitHub reads your entries with this
      const n = en.getLastRow();
      const shown = n < 2 ? [] : en.getRange(2, 1, n - 1, 4).getDisplayValues();
      const raw = n < 2 ? [] : en.getRange(2, 3, n - 1, 1).getValues();     // unrounded numbers
      const rows = shown.map((r, k) => [r[0], r[1], raw[k][0] === "" ? r[2] : String(raw[k][0]), r[3]])
        .filter((r) => r[0] && r[1] && r[2] !== "");
      return json_({ ok: true, rows: rows });
    }

    if (body.action === "add") {              // the dashboard's "Add value" form
      const ind = sheet_("Indicators");
      const n = ind.getLastRow();
      const list = n < 2 ? [] : ind.getRange(2, 1, n - 1, 7).getValues()
        .map((r) => ({ id: String(r[0]), name: String(r[2]), derived: r[6] === "Computed" }));
      const v = validateEntry_(body, list);
      if (!v.ok) return json_(v);
      const lock = LockService.getScriptLock();
      lock.waitLock(20000);
      try {
        const row = en.getLastRow() + 1;
        en.getRange(row, 1).setNumberFormat("@");
        en.getRange(row, 1, 1, 6).setValues([v.row.concat(["Dashboard", new Date()])]);
      } finally { lock.releaseLock(); }
      return json_({ ok: true, message: "Saved to your Google Sheet: " + v.ind.name + " " + v.row[2] + " for " + v.row[0] + "." });
    }
    return json_({ ok: false, error: "Unknown action." });
  } catch (err) {
    return json_({ ok: false, error: String(err && err.message || err) });
  }
}
