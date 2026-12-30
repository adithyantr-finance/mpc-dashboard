// Fills the "latest value" box on each study note from ../data/dashboard.js.
(function () {
  var D = window.DASHBOARD;
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var STATUS = { good: ["✔", "Good"], watch: ["▲", "Watch"], bad: ["✖", "Bad"], info: ["●", "Info"], nodata: ["○", "No data yet"] };
  var SIGNAL = { hike: "Hike", hold: "Hold", cut: "Cut" };
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function num(v, dp) { return Number(v).toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp }); }
  function date(iso, f) {
    if (!iso) return "";
    var p = iso.split("-").map(Number), y = p[0], m = p[1] - 1, d = p[2];
    if (f === "A") return String(y);
    if (f === "M" || f === "H") return MONTHS[m] + " " + y;
    if (f === "Q") return (m >= 2 ? MONTHS[m - 2] + "–" : "") + MONTHS[m] + " " + y;
    return d + " " + MONTHS[m] + " " + y;
  }
  var by = {};
  if (D && D.indicators) D.indicators.forEach(function (i) { by[i.id] = i; });

  document.querySelectorAll(".live[data-id]").forEach(function (box) {
    var i = by[box.getAttribute("data-id")];
    var link = '<a class="go" href="../#' + esc(box.getAttribute("data-id")) + '">Open the live chart ↗</a>';
    if (!i || i.last == null) { box.innerHTML = '<span class="muted">No value on the dashboard yet.</span>' + link; return; }
    var st = STATUS[i.status] || STATUS.nodata;
    var unit = i.unit ? (i.unit.charAt(0) === " " ? " " : "") + i.unit.trim() : "";
    box.innerHTML =
      '<div><span class="lab">Latest on the dashboard</span><span class="lv">' + esc(num(i.last, i.dp) + unit) + "</span> " +
      '<span class="muted small">' + (i.forecast_from ? "IMF projection for " : "") + esc(date(i.last_date, i.freq)) + "</span></div>" +
      '<div><span class="lab">Status</span><span class="st ' + esc(i.status) + '">' + st[0] + " " + st[1] + "</span> " +
      '<span class="small">' + esc(i.status_text || "") + "</span></div>" +
      (SIGNAL[i.signal] ? '<div><span class="lab">Textbook lean</span><b>' + SIGNAL[i.signal] + "</b></div>" : "") +
      link;
  });

  document.querySelectorAll("[data-dot]").forEach(function (el) {
    var i = by[el.getAttribute("data-dot")];
    if (!i || i.last == null) return;
    var st = STATUS[i.status] || STATUS.nodata;
    el.className = "stat-dot st " + i.status;
    el.title = st[1];
    el.textContent = st[0] + " " + num(i.last, i.dp) + (i.unit ? (i.unit.charAt(0) === " " ? " " : "") + i.unit.trim() : "");
  });

  if (D && D.generated) {
    var f = document.querySelector(".foot");
    if (f) f.insertAdjacentHTML("beforeend", " Dashboard data last updated " + esc(D.generated) + ".");
  }
})();
