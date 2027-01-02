/* Student MPC Dashboard - front end (no external libraries) */
(function () {
  "use strict";
  const D = window.DASHBOARD;
  const CFG = window.DASH_CONFIG || {};
  const $ = (s, el) => (el || document).querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  if (!D) { $("#updated").textContent = "No data file found (data/dashboard.js). Run scripts/update.py."; return; }

  const IND = D.indicators;
  const byId = Object.fromEntries(IND.map((i) => [i.id, i]));
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const FREQ = { D: "Daily", W: "Weekly", F: "Fortnightly", M: "Monthly", Q: "Quarterly", H: "Half-yearly", A: "Annual", E: "Per event", S: "Seasonal" };
  const STATUS = {
    good: { icon: "✔", label: "Good" }, watch: { icon: "▲", label: "Watch" }, bad: { icon: "✖", label: "Bad" },
    info: { icon: "●", label: "Info" }, nodata: { icon: "○", label: "No data yet" },
  };
  const SIGNAL = { hike: "Hike", hold: "Hold", cut: "Cut", none: "-" };
  const state = { group: "all", status: "all", q: "" };

  // ---------------------------------------------------------------- formatting
  const pd = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
  function fmtDate(iso, freq) {
    if (!iso) return "-";
    const dt = pd(iso), y = dt.getUTCFullYear(), m = dt.getUTCMonth(), d = dt.getUTCDate();
    if (freq === "A") return String(y);
    if (freq === "M") return `${MONTHS[m]} ${y}`;
    if (freq === "Q") { const s = m - 2; return s >= 0 ? `${MONTHS[s]}–${MONTHS[m]} ${y}` : `${MONTHS[m]} ${y}`; }
    if (freq === "H") return `${MONTHS[m]} ${y}`;
    return `${d} ${MONTHS[m]} ${y}`;
  }
  function fmtNum(v, dp) {
    if (v == null || isNaN(v)) return "-";
    return Number(v).toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  }
  const unitHtml = (i) => (i.unit ? `<span class="unit">${esc(i.unit.trim())}</span>` : "");
  const fmtVal = (i, v) => `${fmtNum(v, i.dp)}${i.unit ? (i.unit.startsWith(" ") ? " " : "") + i.unit.trim() : ""}`;

  // is this change good or bad for the economy?
  function deltaClass(i, diff) {
    if (!diff || i.up === "depends") return "";
    return (diff > 0) === (i.up === "good") ? "good" : "bad";
  }
  function deltaText(i) {
    if (i.prev == null || i.last == null) return "";
    const diff = i.last - i.prev;
    const arrow = diff > 0 ? "▲" : diff < 0 ? "▼" : "■";
    const pts = i.unit.trim() === "%" ? " pp" : (i.unit.trim() ? " " + i.unit.trim() : "");
    const when = i.step ? `since ${fmtDate(i.changed_on, "D")}` : `vs ${fmtDate(i.prev_date, i.freq)}`;
    const txt = diff === 0 ? `No change ${when}` : `${arrow} ${fmtNum(Math.abs(diff), i.dp)}${pts} ${when}`;
    return `<span class="delta ${deltaClass(i, diff)}">${txt}</span>`;
  }
  const pill = (st) => { const s = STATUS[st] || STATUS.nodata; return `<span class="pill ${st}"><span class="dot" aria-hidden="true">${s.icon}</span>${s.label}</span>`; };

  // ---------------------------------------------------------------- theme / text size
  const root = document.documentElement;
  $("#theme").value = root.getAttribute("data-theme") || "light";
  $("#theme").addEventListener("change", (e) => { root.setAttribute("data-theme", e.target.value); localStorage.setItem("mpc-theme", e.target.value); rerenderOpenChart(); });
  const setSize = (px) => { px = Math.max(12, Math.min(24, px)); root.style.fontSize = px + "px"; localStorage.setItem("mpc-size", px); rerenderOpenChart(); };
  const curSize = () => parseFloat(getComputedStyle(root).fontSize);
  $("#size-up").onclick = () => setSize(curSize() + 1);
  $("#size-down").onclick = () => setSize(curSize() - 1);
  $("#size-reset").onclick = () => setSize(16);
  $("#search").addEventListener("input", (e) => { state.q = e.target.value.toLowerCase(); renderSections(); });
  $("#updated").textContent = `Data built ${D.generated} · ${IND.length} indicators`;

  // ---------------------------------------------------------------- overview widgets
  function renderOverview() {
    const counts = { good: 0, watch: 0, bad: 0, info: 0, nodata: 0 };
    const sig = { hike: 0, hold: 0, cut: 0 };
    IND.forEach((i) => { counts[i.status || "nodata"]++; if (sig[i.signal] != null) sig[i.signal]++; });
    const tot = sig.hike + sig.hold + sig.cut || 1;
    const key = ["repo", "cpi", "real_rate", "gdp"].map((id) => byId[id]).filter(Boolean);
    $("#overview").innerHTML = `
      <div class="widget"><h2>Health check</h2>
        <div class="tally">${["good", "watch", "bad", "info", "nodata"].map((s) =>
          `<button data-status="${s}" title="Show only ${STATUS[s].label}">${pill(s)}<span class="num">${counts[s]}</span></button>`).join("")}</div>
      </div>
      <div class="widget"><h2>Signal tally (textbook lean)</h2>
        <div class="tally">
          <div><span class="num">${sig.hike}</span><span class="muted small">Hike</span></div>
          <div><span class="num">${sig.hold}</span><span class="muted small">Hold</span></div>
          <div><span class="num">${sig.cut}</span><span class="muted small">Cut</span></div>
        </div>
        <div class="stackbar" role="img" aria-label="Hike ${sig.hike}, Hold ${sig.hold}, Cut ${sig.cut}">
          <span style="width:${(100 * sig.hike) / tot}%;background:var(--bad)"></span>
          <span style="width:${(100 * sig.hold) / tot}%;background:var(--info)"></span>
          <span style="width:${(100 * sig.cut) / tot}%;background:var(--series)"></span>
        </div>
        <p class="note">Each indicator's lean on its own. Weigh them; don't just count them.</p>
      </div>
      <div class="widget"><h2>Key numbers</h2>
        <div class="key-tiles">${key.map((i) => `<button data-open="${i.id}"><span class="k">${esc(i.name.replace(/ \(.*\)/, ""))}</span>
          <span class="v">${i.last != null ? fmtVal(i, i.last) : "-"}</span></button>`).join("")}</div>
        <p class="note">Next MPC decision: ${esc((byId.repo && byId.repo.next_release) || "see RBI schedule")}</p>
      </div>`;
    $("#overview").querySelectorAll("[data-status]").forEach((b) => (b.onclick = () => { state.status = b.dataset.status; renderChips(); renderSections(); }));
    $("#overview").querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => openDetail(b.dataset.open)));
  }

  // ---------------------------------------------------------------- filters
  function renderChips() {
    const g = ["all", ...D.groups];
    $("#group-chips").innerHTML = g.map((x) => `<button class="chip" aria-pressed="${state.group === x}" data-g="${esc(x)}">${x === "all" ? "All sections" : esc(x)}</button>`).join("");
    const s = ["all", "good", "watch", "bad", "info", "nodata"];
    $("#status-chips").innerHTML = s.map((x) => `<button class="chip" aria-pressed="${state.status === x}" data-s="${x}">${x === "all" ? "Any status" : STATUS[x].icon + " " + STATUS[x].label}</button>`).join("");
    $("#group-chips").querySelectorAll("button").forEach((b) => (b.onclick = () => { state.group = b.dataset.g; renderChips(); renderSections(); }));
    $("#status-chips").querySelectorAll("button").forEach((b) => (b.onclick = () => { state.status = b.dataset.s; renderChips(); renderSections(); }));
  }

  // ---------------------------------------------------------------- cards
  function sparkline(i) {
    let s = i.series;
    if (!s || s.length < 2) return `<svg class="spark" aria-hidden="true"></svg>`;
    const cutoff = new Date(pd(s[s.length - 1][0]).getTime() - 3 * 365.25 * 864e5);
    s = s.filter((p) => pd(p[0]) >= cutoff);
    if (s.length > 160) { const k = Math.ceil(s.length / 160); s = s.filter((_, j) => j % k === 0 || j === s.length - 1); }
    if (s.length < 2) return `<svg class="spark" aria-hidden="true"></svg>`;
    const W = 260, H = 42, xs = s.map((p) => pd(p[0]).getTime()), ys = s.map((p) => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const X = (x) => ((x - x0) / (x1 - x0 || 1)) * (W - 6) + 3, Y = (y) => H - 4 - ((y - y0) / (y1 - y0 || 1)) * (H - 8);
    let d = "";
    s.forEach((p, j) => { const x = X(xs[j]), y = Y(p[1]); d += j === 0 ? `M${x},${y}` : i.step ? `H${x}V${y}` : `L${x},${y}`; });
    const lx = X(xs[xs.length - 1]), ly = Y(ys[ys.length - 1]);
    const col = i.pair && i.pair.ids[1] === i.id ? "var(--series-2)" : "var(--series)";
    return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
      <path d="${d}" fill="none" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
      <circle cx="${lx}" cy="${ly}" r="3" fill="${col}"/></svg>`;
  }

  // the latest figure of these has no automatic source: you add it yourself after each release
  const byHand = (i) => i.by_hand ?? (i.manual && !i.auto_sources.length);
  function fillTip(i) {
    return "No automatic source for the latest figure - add it yourself after each release" +
      (i.next_release ? ` (next: ${i.next_release})` : "") + ". Click to add a value.";
  }

  function card(i) {
    const has = i.last != null;
    const st = i.status || "nodata";
    const fill = byHand(i) ? `<span class="fill-btn" data-fill="${i.id}" title="${esc(fillTip(i))}">✎ Fill manually</span>` : "";
    const badges = `<span class="badge">${FREQ[i.freq]}</span>${i.derived ? '<span class="badge">Computed</span>' : ""}${fill}`;
    return `<button class="card ${has ? "" : "nodata"}${fill ? " by-hand" : ""}" data-open="${i.id}" aria-label="${esc(i.name)}${fill ? " (fill manually)" : ""}: open details">
      <div class="top"><span class="tag">${i.no === "+" ? "Added" : "#" + esc(i.no)}</span><span class="badges">${badges}</span></div>
      <h3>${esc(i.name)}</h3>
      <div class="valrow"><span class="value">${has ? fmtNum(i.last, i.dp) + unitHtml(i) : "Awaiting data"}</span></div>
      <span class="asof">${has ? (i.forecast_from ? "Projection for " : "") + fmtDate(i.last_date, i.freq) : esc(i.manual ? "Add the latest value to its CSV file" : "Fills in on the next automatic update")}${i.stale ? ' · <span class="stale">may be out of date</span>' : ""}</span>
      ${deltaText(i)}
      ${pill(st)}
      ${sparkline(i)}
      <div class="foot"><span>${i.next_release ? "Next: " + esc(i.next_release) : esc(i.release.split(",")[0])}</span></div>
    </button>`;
  }

  function matches(i) {
    if (state.group !== "all" && i.group !== state.group) return false;
    if (state.status !== "all" && (i.status || "nodata") !== state.status) return false;
    if (state.q && !(i.name + " " + i.about + " " + i.group).toLowerCase().includes(state.q)) return false;
    return true;
  }

  function renderSections() {
    const html = D.groups.map((g) => {
      const items = IND.filter((i) => i.group === g && matches(i));
      if (!items.length) return "";
      return `<section class="section"><h2>${esc(g)} <span class="muted">${items.length}</span></h2><div class="grid">${items.map(card).join("")}</div></section>`;
    }).join("");
    $("#sections").innerHTML = html || `<p class="muted">No indicators match these filters.</p>`;
    $("#sections").querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => openDetail(b.dataset.open)));
    $("#sections").querySelectorAll("[data-fill]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); openDetail(b.dataset.fill, true); }));
  }

  // ---------------------------------------------------------------- resampling
  const ORDER = ["raw", "D", "W", "M", "Q", "H", "A"];
  const NATIVE_RANK = { D: 1, W: 2, F: 3, M: 3, Q: 4, H: 5, A: 6, E: 3, S: 6 };
  const PERIOD_LABEL = { raw: "As published", D: "Daily", W: "Weekly", M: "Monthly", Q: "Quarterly", H: "Half-yearly", A: "Annual" };
  function bucketKey(dt, p) {
    const y = dt.getUTCFullYear(), m = dt.getUTCMonth();
    if (p === "D") return dt.toISOString().slice(0, 10);
    if (p === "W") { const t = new Date(dt); t.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7)); return t.toISOString().slice(0, 10); }
    if (p === "M") return `${y}-${m}`;
    if (p === "Q") return `${y}-Q${Math.floor(m / 3)}`;
    if (p === "H") return `${y}-H${Math.floor(m / 6)}`;
    return `${y}`;
  }
  function resample(series, p, agg) {
    if (p === "raw") return series;
    const out = new Map();
    series.forEach(([d, v]) => {
      const k = bucketKey(pd(d), p);
      const b = out.get(k) || { d, sum: 0, n: 0, last: v };
      b.d = d; b.sum += v; b.n++; b.last = v; out.set(k, b);
    });
    return [...out.values()].map((b) => [b.d, agg === "mean" ? b.sum / b.n : b.last]);
  }
  const periodFreq = (p, i) => (p === "raw" ? i.freq : p === "W" ? "D" : p);

  // ---------------------------------------------------------------- chart
  function niceTicks(lo, hi, n, top) {       // top = highest value that must fit below the last tick
    if (lo === hi) { lo -= 1; hi += 1; }
    const step0 = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0);
    const t0 = Math.floor(lo / step) * step, ticks = [];
    for (let t = t0; t <= hi + step * 0.5 || ticks[ticks.length - 1] < top; t += step) ticks.push(+t.toFixed(10));
    return ticks;
  }

  // January ticks for long ranges, months for short ones
  function dateTicks(x0, x1) {
    const spanYears = (x1 - x0) / (365.25 * 864e5), xt = [];
    if (spanYears > 2.5) {
      const every = spanYears > 8 ? 2 : 1, endY = new Date(x1).getUTCFullYear();
      for (let y = new Date(x0).getUTCFullYear(); y <= endY + 1; y++) if (y % every === 0) { const t = Date.UTC(y, 0, 1); if (t >= x0 && t <= x1) xt.push([t, String(y)]); }
    } else {
      const every = spanYears > 1.2 ? 3 : spanYears > 0.4 ? 2 : 1;
      const d = new Date(Date.UTC(new Date(x0).getUTCFullYear(), new Date(x0).getUTCMonth(), 1));
      while (d.getTime() <= x1) {
        if (d.getTime() >= x0 && d.getUTCMonth() % every === 0) xt.push([d.getTime(), `${MONTHS[d.getUTCMonth()]} ${String(d.getUTCFullYear()).slice(2)}`]);
        d.setUTCMonth(d.getUTCMonth() + 1);
      }
    }
    return xt;
  }

  // ------------------------------------------------- two indicators on one chart (catalogue field "pair")
  const YEARS = { "1y": 1, "3y": 3, "5y": 5, "10y": 10 };
  const signed = (v, dp) => (v > 0 ? "+" : "") + fmtNum(v, dp);
  const pairOf = (i) => { const p = i.pair && i.pair.ids.map((id) => byId[id]); return p && p.every((x) => x && x.n) ? p : null; };
  // circle for the first series, diamond for the second, so the lines differ by shape as well as colour
  function marker(k, x, y, r, cls) {
    const q = r * 1.35;
    return k === 0 ? `<circle class="${cls} s1" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}"/>`
      : `<path class="${cls} s2" d="M${x.toFixed(1)},${(y - q).toFixed(1)}l${q},${q}l${-q},${q}l${-q},${-q}z"/>`;
  }
  const keyMark = (k, w) => `<svg class="key" width="${w || 30}" height="14" aria-hidden="true">${w ? "" : `<line class="line s${k + 1}" x1="1" x2="29" y1="7" y2="7"/>`}${marker(k, (w || 30) / 2, 7, 4, "pt")}</svg>`;
  function pairRows(i, period) {
    const rows = new Map();
    pairOf(i).forEach((ind, k) => resample(ind.series, period, ind.agg).forEach(([d, v]) => {
      const key = bucketKey(pd(d), period === "raw" ? ({ M: "M", Q: "Q", H: "H", A: "A" }[i.freq] || "D") : period);
      const r = rows.get(key) || { d, v: [null, null] };
      if (d > r.d) r.d = d;
      r.v[k] = v; rows.set(key, r);
    }));
    return [...rows.values()].sort((a, b) => (a.d < b.d ? -1 : 1)).map((r) => ({ ...r, t: pd(r.d).getTime() }));
  }
  const pairNote = (i, d) => pairOf(i).map((x) => (x.notes || {})[d]).filter(Boolean)[0] || "";
  const gapText = (i, g) => (Math.abs(g) < 0.5 ? "Both growing at about the same pace" : i.pair.gap[g > 0 ? 0 : 1]);

  function pairHead(i, rows, pf) {
    const two = pairOf(i), both = rows.filter((r) => r.v[0] != null && r.v[1] != null), last = both[both.length - 1];
    const firms = last && pairNote(i, last.d).match(/([\d,]+) companies/);
    const late = two.find((x, k) => byHand(x) && x.last_date < two[1 - k].last_date);
    const chips = [`${FREQ[i.freq]} data`, "% change on a year earlier", firms ? `All companies: ${fmtNum(+firms[1].replace(/,/g, ""), 0)}` : "All companies", "Source: RBI",
      i.next_release ? `Next: ${i.next_release}` : ""].filter(Boolean);
    return `<div class="pair-head"><h3>${esc(i.pair.title)}</h3>
      ${last ? `<p class="pair-now"><b>${fmtDate(last.d, pf)}:</b> sales ${signed(last.v[0], 1)}%, operating profit ${signed(last.v[1], 1)}%. <span class="muted">${esc(gapText(i, last.v[1] - last.v[0]))}.</span></p>` : ""}
      <p class="pair-chips">${chips.map((c, k) => `<span class="badge${k ? "" : " strong"}">${esc(c)}</span>`).join("")}${late ? `<button class="fill-btn" data-fill="${late.id}">✎ Fill manually: ${esc(i.pair.labels[two.indexOf(late)].replace(/ growth$/, "").toLowerCase())}, ${fmtDate(two.find((x) => x !== late).last_date, i.freq)}</button>` : ""}</p></div>`;
  }

  function renderPair(host, i, range, period) {
    const two = pairOf(i), P = i.pair, pf = periodFreq(period, i), avg = period !== "raw" && NATIVE_RANK[period] > NATIVE_RANK[i.freq];
    let rows = pairRows(i, period);
    if (range !== "max") { const end = rows[rows.length - 1].t; rows = rows.filter((r) => r.t >= end - YEARS[range] * 365.25 * 864e5); }
    const head = pairHead(i, pairRows(i, "raw"), i.freq);
    const wireFill = () => host.querySelectorAll("[data-fill]").forEach((b) => (b.onclick = () => openDetail(b.dataset.fill, true)));
    if (chartState.view === "table") {
      const cell = (v) => `<td class="n">${v == null ? "-" : signed(v, 1)}</td>`;
      host.innerHTML = head + `<div class="table-scroll"><table class="data-table pair-table"><thead><tr><th>${PERIOD_LABEL[period === "raw" ? i.freq : period] === "Quarterly" ? "Quarter" : "Period"}${avg ? " (average)" : ""}</th>${P.labels.map((l, k) => `<th class="n">${keyMark(k, 14)} ${esc(l)} (%)</th>`).join("")}<th class="n">Gap (points)</th><th>Note</th></tr></thead><tbody>${rows.slice().reverse().map((r) =>
        `<tr><td>${fmtDate(r.d, pf)}</td>${r.v.map(cell).join("")}${cell(r.v[0] != null && r.v[1] != null ? r.v[1] - r.v[0] : null)}<td class="muted">${avg ? "" : esc(pairNote(i, r.d))}</td></tr>`).join("")}</tbody></table></div>`;
      wireFill();
      return;
    }
    const W = Math.max(300, host.clientWidth), small = W < 560, H = small ? 330 : 390, m = { l: 44, r: 62, t: 22, b: 30 };
    const all = rows.flatMap((r) => r.v).filter((v) => v != null), lo = Math.min(0, ...all), hi = Math.max(0, ...all), pad = (hi - lo) * 0.05 || 1;
    const ticks = niceTicks(lo < 0 ? lo - pad : 0, hi + pad, 6, hi), y0 = ticks[0], y1 = ticks[ticks.length - 1];
    let x0 = rows[0].t, x1 = rows[rows.length - 1].t;
    if (x0 === x1) { x0 -= 180 * 864e5; x1 += 180 * 864e5; }
    const X = (t) => m.l + 8 + ((t - x0) / (x1 - x0)) * (W - m.l - m.r - 8), Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);

    // the gap between the lines, tinted by whichever is growing faster
    const tint = ["", ""];
    rows.forEach((b, j) => {
      const a = rows[j - 1];
      if (!a || [...a.v, ...b.v].some((v) => v == null)) return;
      const da = a.v[1] - a.v[0], db = b.v[1] - b.v[0], pt = (r, k) => `${X(r.t).toFixed(1)},${Y(r.v[k]).toFixed(1)}`;
      if (da * db >= 0) { tint[da + db >= 0 ? 0 : 1] += `M${pt(a, 0)}L${pt(b, 0)}L${pt(b, 1)}L${pt(a, 1)}Z`; return; }
      const f = da / (da - db), c = `${X(a.t + f * (b.t - a.t)).toFixed(1)},${Y(a.v[0] + f * (b.v[0] - a.v[0])).toFixed(1)}`;
      tint[da > 0 ? 0 : 1] += `M${pt(a, 0)}L${c}L${pt(a, 1)}Z`;
      tint[db > 0 ? 0 : 1] += `M${pt(b, 0)}L${c}L${pt(b, 1)}Z`;
    });
    const line = (k) => { let pen = "M"; return rows.map((r) => { if (r.v[k] == null) { pen = "M"; return ""; } const c = `${pen}${X(r.t).toFixed(1)},${Y(r.v[k]).toFixed(1)}`; pen = "L"; return c; }).join(""); };
    const gapPx = (W - m.l - m.r) / Math.max(1, rows.length - 1), r = Math.max(1.6, Math.min(4.5, gapPx * 0.3)), ring = r < 3 ? " tight" : "";
    const pts = (k) => rows.map((q, j) => (q.v[k] == null ? "" : marker(k, X(q.t), Y(q.v[k]), rows.slice(j + 1).some((z) => z.v[k] != null) ? r : Math.max(r, 4.5) + 0.8, "pt" + ring))).join("");

    // latest values at the right edge, kept apart so they never overlap
    const ends = [0, 1].map((k) => { const e = [...rows].reverse().find((q) => q.v[k] != null); return e && { k, v: e.v[k], y: Y(e.v[k]) }; }).filter(Boolean).sort((a, b) => a.y - b.y);
    if (ends.length === 2 && ends[1].y - ends[0].y < 17) { const mid = (ends[0].y + ends[1].y) / 2; ends[0].y = mid - 8.5; ends[1].y = mid + 8.5; }
    const endLab = ends.map((e) => `${marker(e.k, W - m.r + 14, e.y, 3.2, "pt")}<text class="endlab" x="${W - m.r + 21}" y="${(e.y + 4).toFixed(1)}">${fmtNum(e.v, 1)}%</text>`).join("");

    const events = (avg ? [] : P.events || []).map(([d, label, side]) => {
      const q = rows.find((z) => z.d === d);
      if (!q || q.v.every((v) => v == null)) return "";
      // beside the lowest point of a dip (a little below it) or the highest point of a peak; skipped if neither side has room
      const vals = q.v.filter((v) => v != null), low = Math.min(...vals) < 0, v = low ? Math.min(...vals) : Math.max(...vals), w = label.length * 6.2, x = X(q.t);
      const fits = { left: x - 12 - w > m.l, right: x + 12 + w < W - m.r }, at = fits[side] ? side : fits.left ? "left" : fits.right ? "right" : "";
      if (!at) return "";
      const pos = `x="${(at === "left" ? x - 12 : x + 12).toFixed(1)}" text-anchor="${at === "left" ? "end" : "start"}"`, ty = Y(v) + (low ? 8 : 1);
      return `<text class="evlab" ${pos} y="${ty.toFixed(1)}">${esc(label)}</text><text class="evsub" ${pos} y="${(ty + 13).toFixed(1)}">${fmtDate(q.d, pf)}</text>`;
    }).join("");

    const legend = P.labels.map((l, k) => `<span class="lg">${keyMark(k)}<b>${esc(l)}</b></span>`).join("") + `<i class="brk"></i>`
      + P.gap.map((g, k) => (tint[k] ? `<span class="lg soft"><i class="sw s${k ? 1 : 2}"></i>${esc(g)}</span>` : "")).join("");
    host.innerHTML = `${head}<div class="pair-legend">${legend}</div><div class="chart-wrap">
      <svg class="chart pair" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="height:${H}px" role="img" aria-label="${esc(P.title)}, ${fmtDate(rows[0].d, pf)} to ${fmtDate(rows[rows.length - 1].d, pf)}. The Table button shows every figure.">
        <g class="grid">${ticks.map((t) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join("")}</g>
        ${ticks.map((t) => `<text x="${m.l - 8}" y="${Y(t) + 4}" text-anchor="end">${fmtNum(t, 0)}%</text>`).join("")}
        ${dateTicks(x0, x1).map(([t, lab]) => `<text x="${X(t)}" y="${H - 10}" text-anchor="middle">${lab}</text>`).join("")}
        <path class="gap s2" d="${tint[0]}"/><path class="gap s1" d="${tint[1]}"/>
        <line class="zero" x1="${m.l}" x2="${W - m.r}" y1="${Y(0)}" y2="${Y(0)}"/>
        <line class="cross" id="cross" y1="${m.t}" y2="${H - m.b}" visibility="hidden"/>
        <path class="line s1" d="${line(0)}"/><path class="line s2" d="${line(1)}"/>
        ${pts(0)}${pts(1)}${events}${endLab}
        <g id="hdots"></g>
        <rect id="hit" x="${m.l}" y="0" width="${W - m.l - m.r + 10}" height="${H}" fill="transparent"/>
      </svg><div class="tooltip pair-tip" id="tip" hidden></div></div>
      <p class="muted small pair-foot">${esc(P.sub)}</p>`;
    wireFill();

    const hit = $("#hit"), tip = $("#tip"), cross = $("#cross"), dots = $("#hdots"), svg = host.querySelector("svg.chart");
    hit.addEventListener("pointermove", (ev) => {
      const box = svg.getBoundingClientRect(), px = ((ev.clientX - box.left) / box.width) * W;
      const q = rows.reduce((a, b) => (Math.abs(X(b.t) - px) < Math.abs(X(a.t) - px) ? b : a)), cx = X(q.t);
      cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
      dots.innerHTML = q.v.map((v, k) => (v == null ? "" : marker(k, cx, Y(v), 6, "pt"))).join("");
      const g = q.v[0] != null && q.v[1] != null ? q.v[1] - q.v[0] : null, note = avg ? "" : pairNote(i, q.d);
      tip.innerHTML = `<span class="muted">${fmtDate(q.d, pf)}${avg ? " (average)" : ""}</span>
        ${q.v.map((v, k) => `<span class="tr">${keyMark(k, 14)}<span>${esc(P.labels[k])}</span><b>${v == null ? "not added yet" : signed(v, 1) + "%"}</b></span>`).join("")}
        ${g == null ? "" : `<span class="tg">Gap ${signed(g, 1)} points</span><span class="muted">${esc(gapText(i, g))}</span>`}${note ? `<span class="muted">${esc(note)}</span>` : ""}`;
      tip.hidden = false;
      const sx = (cx / W) * box.width, w = tip.offsetWidth;
      tip.style.left = Math.max(0, Math.min(box.width - w, sx + 16 + w <= box.width ? sx + 16 : sx - 16 - w)) + "px";
      tip.style.top = "8px";
    });
    hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dots.innerHTML = ""; });
  }

  let chartState = null;
  function renderChart() {
    if (!chartState) return;
    const { i, range, period } = chartState;
    const host = $("#chart-host");
    if (!host) return;
    if (pairOf(i)) { renderPair(host, i, range, period); return; }
    let s = resample(i.series, period, i.agg);
    if (s.length && range !== "max") {
      const yrs = YEARS[range];
      const end = pd(s[s.length - 1][0]).getTime();
      s = s.filter((p) => pd(p[0]).getTime() >= end - yrs * 365.25 * 864e5);
    }
    if (chartState.view === "table") { host.innerHTML = tableHtml(i, s, period); return; }
    if (s.length === 0) { host.innerHTML = `<div class="empty-chart muted">No data in this range yet.</div>`; return; }

    const W = Math.max(320, host.clientWidth), H = 320, m = { l: 52, r: 16, t: 14, b: 30 };
    const xs = s.map((p) => pd(p[0]).getTime()), ys = s.map((p) => p[1]);
    let lo = Math.min(...ys), hi = Math.max(...ys);
    (i.ref_lines || []).forEach(([v]) => { if (v >= lo - (hi - lo) * 0.6 && v <= hi + (hi - lo) * 0.6) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
    if (i.ref_band) { lo = Math.min(lo, i.ref_band[0]); hi = Math.max(hi, i.ref_band[1]); }
    const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1;
    const ticks = niceTicks(lo - pad, hi + pad, 5, hi);
    const y0 = ticks[0], y1 = ticks[ticks.length - 1];
    // fewest decimals that show every tick exactly (0.25 steps -> 2dp, 0.1 -> 1dp, 5 -> 0dp)
    let tickDp = 0;
    while (tickDp < 4 && ticks.some((t) => Math.abs(+t.toFixed(tickDp) - t) > 1e-9)) tickDp++;
    let x0 = Math.min(...xs), x1 = Math.max(...xs);
    if (x0 === x1) { x0 -= 180 * 864e5; x1 += 180 * 864e5; }
    const X = (x) => m.l + ((x - x0) / (x1 - x0)) * (W - m.l - m.r);
    const Y = (y) => m.t + (1 - (y - y0) / (y1 - y0)) * (H - m.t - m.b);

    const xt = dateTicks(x0, x1);

    let path = "", fcPath = "";
    const fcFrom = i.forecast_from ? Date.UTC(i.forecast_from - 1, 11, 31) : null;
    s.forEach((p, j) => {
      const x = X(xs[j]).toFixed(1), y = Y(p[1]).toFixed(1);
      const cmd = j === 0 ? `M${x},${y}` : i.step && period === "raw" ? `H${x}V${y}` : `L${x},${y}`;
      if (fcFrom && xs[j] > fcFrom) { fcPath += fcPath ? cmd.replace("M", "L") : `M${X(xs[j - 1] || xs[j]).toFixed(1)},${Y(ys[j - 1] ?? p[1]).toFixed(1)}L${x},${y}`; }
      else path += cmd;
    });
    if (i.step && period === "raw" && s.length) path += `H${X(x1).toFixed(1)}`;
    const showPts = s.length <= 40;
    const band = i.ref_band ? `<rect class="refband" x="${m.l}" width="${W - m.l - m.r}" y="${Y(Math.min(i.ref_band[1], y1))}" height="${Math.max(0, Y(Math.max(i.ref_band[0], y0)) - Y(Math.min(i.ref_band[1], y1)))}"/>
        <text class="reflabel" x="${W - m.r - 4}" y="${Y(Math.min(i.ref_band[1], y1)) + 12}" text-anchor="end">${esc(i.ref_band[2])}</text>` : "";
    const refs = (i.ref_lines || []).filter(([v]) => v >= y0 && v <= y1).map(([v, lab]) =>
      `<line class="refline" x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text class="reflabel" x="${m.l + 4}" y="${Y(v) - 4}">${esc(lab)}</text>`).join("");

    host.innerHTML = `<div class="chart-wrap">
      <svg class="chart" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(i.name)} chart">
        <g class="grid">${ticks.map((t) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join("")}</g>
        ${band}
        <line class="baseline" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/>
        ${ticks.map((t) => `<text x="${m.l - 8}" y="${Y(t) + 4}" text-anchor="end">${fmtNum(t, tickDp)}</text>`).join("")}
        ${xt.map(([t, lab]) => `<text x="${X(t)}" y="${H - 10}" text-anchor="middle">${lab}</text>`).join("")}
        ${refs}
        <path class="line" d="${path}"/>
        ${fcPath ? `<path class="line fc" d="${fcPath}"/>` : ""}
        ${showPts ? s.map((p, j) => `<circle class="pt" cx="${X(xs[j])}" cy="${Y(p[1])}" r="4"/>`).join("") : ""}
        <line class="cross" id="cross" y1="${m.t}" y2="${H - m.b}" visibility="hidden"/>
        <circle class="hoverdot" id="hdot" r="5" visibility="hidden"/>
        <rect id="hit" x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent"/>
      </svg><div class="tooltip" id="tip" hidden></div></div>
      ${fcPath ? '<p class="muted small">Dashed line = IMF projections.</p>' : ""}`;

    const hit = $("#hit"), tip = $("#tip"), cross = $("#cross"), dot = $("#hdot"), svg = host.querySelector("svg");
    const pf = periodFreq(period, i);
    function move(ev) {
      const r = svg.getBoundingClientRect();
      const px = ((ev.clientX - r.left) / r.width) * W;
      let best = 0, bd = Infinity;
      xs.forEach((x, j) => { const dd = Math.abs(X(x) - px); if (dd < bd) { bd = dd; best = j; } });
      const cx = X(xs[best]), cy = Y(ys[best]);
      cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", cx); dot.setAttribute("cy", cy); dot.setAttribute("visibility", "visible");
      const note = i.notes && i.notes[s[best][0]] ? `<br><span class="muted">${esc(i.notes[s[best][0]])}</span>` : "";
      tip.innerHTML = `<span class="muted">${fmtDate(s[best][0], pf)}${period !== "raw" && i.agg === "mean" ? " (avg)" : ""}</span><br><b>${fmtVal(i, ys[best])}</b>${note}`;
      tip.hidden = false;
      tip.style.left = (cx / W) * r.width + "px";
      tip.style.top = (cy / H) * r.height + "px";
    }
    const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerleave", leave);
  }
  function rerenderOpenChart() { if (!$("#detail").hidden) renderChart(); }
  window.addEventListener("resize", () => { clearTimeout(window.__rz); window.__rz = setTimeout(rerenderOpenChart, 120); });

  function tableHtml(i, s, period) {
    if (!s.length) return `<div class="empty-chart muted">No data yet.</div>`;
    const pf = periodFreq(period, i);
    const rows = s.slice().reverse().slice(0, 600).map(([d, v]) =>
      `<tr><td>${fmtDate(d, pf)}</td><td class="n">${fmtNum(v, i.dp)}</td><td class="muted">${esc((i.notes || {})[d] || "")}</td></tr>`).join("");
    return `<div class="table-scroll"><table class="data-table"><thead><tr><th>Period</th><th style="text-align:right">Value${i.unit ? " (" + esc(i.unit.trim()) + ")" : ""}</th><th>Note</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  // ---------------------------------------------------------------- detail drawer
  let lastFocus = null;

  // ---------------------------------------------------------------- "Add value" form (saves to your Google Sheet)
  const PERIOD_HINT = {
    M: "Pick the month the figure is for.", Q: "Use the last day of the quarter (e.g. 31 Dec for Oct–Dec).",
    H: "Use the last day of the half-year.", A: "Use 31 Dec of the year (or 31 Mar for a fiscal year).",
    W: "Use the date the figure is for (usually a Friday).", F: "Use the date the figure is for.",
    D: "Use the date the figure is for.", E: "Use the date of the release.", S: "Use the date of the release.",
  };
  function addFormHtml(i) {
    const saved = localStorage.getItem("mpc-pass") || "";
    const monthly = i.freq === "M";
    return `<form id="add-form" class="addform" hidden>
      <h3>Add a value to your Google Sheet</h3>
      <div class="addgrid">
        <label>${monthly ? "Month" : "Date"}<input name="date" type="${monthly ? "month" : "date"}" required></label>
        <label>Value${i.unit ? ` (${esc(i.unit.trim())})` : ""}<input name="value" type="number" step="any" inputmode="decimal" required placeholder="${i.last != null ? fmtNum(i.last, i.dp).replace(/,/g, "") : ""}"></label>
        <label class="wide">Note (optional)<input name="note" type="text" maxlength="200" placeholder="e.g. ${esc(i.source_name)} release, 12 Jan 2027"></label>
        <label>Passcode<input name="pass" type="password" autocomplete="current-password" required value="${esc(saved)}"></label>
        <label class="chk"><input name="remember" type="checkbox" ${saved ? "checked" : ""}> Remember on this device</label>
      </div>
      <p class="muted small">${PERIOD_HINT[i.freq] || ""} A value you add replaces any other figure for the same date.</p>
      <div class="addbtns"><button type="submit" class="btn-primary">Save to Sheet</button><button type="button" class="ghost" data-cancel>Cancel</button></div>
      <p class="addmsg small" role="status" aria-live="polite"></p>
    </form>`;
  }
  function wireAddForm(i, panel) {
    const form = $("#add-form", panel), btn = $("#add-btn", panel);
    if (!form || !btn) return;
    const msg = $(".addmsg", form);
    const toggle = (show) => { form.hidden = !show; btn.setAttribute("aria-expanded", String(show)); if (show) form.elements.date.focus(); };
    btn.onclick = () => toggle(form.hidden);
    $("[data-cancel]", form).onclick = () => toggle(false);
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      const f = form.elements, sub = $("button[type=submit]", form);
      const pass = f.pass.value.trim();
      if (f.remember.checked) localStorage.setItem("mpc-pass", pass); else localStorage.removeItem("mpc-pass");
      sub.disabled = true; msg.className = "addmsg small"; msg.textContent = "Saving…";
      try {
        const res = await fetch(CFG.sheetWebApp, {
          method: "POST",
          body: JSON.stringify({ action: "add", id: i.id, date: f.date.value, value: f.value.value, note: f.note.value, passcode: pass }),
        });
        const j = await res.json();
        if (!j.ok) {
          if (/passcode/i.test(j.error || "")) localStorage.removeItem("mpc-pass");
          throw new Error(j.error || "Not saved.");
        }
        msg.className = "addmsg small ok";
        const run = CFG.githubRepo ? ` Not there by then? <a href="https://github.com/${CFG.githubRepo}/actions/workflows/update.yml" target="_blank" rel="noopener">Update now ↗</a>, then press Run workflow (about 3 minutes).` : "";
        msg.innerHTML = `✔ ${esc(j.message || "Saved.")} It will show here by itself, usually in 5 to 15 minutes.${run}`;
        f.value.value = ""; f.note.value = "";
      } catch (e) {
        msg.className = "addmsg small err";
        msg.textContent = "✖ " + (e && e.message && !/Failed to fetch|NetworkError|Load failed/.test(e.message) ? e.message : "Couldn't reach your Google Sheet. Check your internet connection and try again.");
      } finally { sub.disabled = false; }
    };
  }

  function openDetail(id, wantAdd) {
    const i = byId[id];
    if (!i) return;
    lastFocus = document.activeElement;
    const panel = $("#detail .drawer-panel");
    const st = i.status || "nodata";
    const nativeRank = NATIVE_RANK[i.freq];
    const periods = ORDER.filter((p) => p === "raw" || (ORDER.indexOf(p) > 0 && (NATIVE_RANK[p] ?? 9) >= nativeRank && !(p === "D" && i.freq === "D")));
    const upTxt = { good: "▲ A rise is GOOD for the economy", bad: "▲ A rise is BAD for the economy", depends: "▲ A rise is good or bad depending on context" }[i.up];
    const canAdd = !!CFG.sheetWebApp && !i.derived;
    const fileUrl = CFG.githubRepo ?`https://github.com/${CFG.githubRepo}/edit/${CFG.branch || "main"}/data/manual/${i.id}.csv` : null;
    const st10 = i.n ? [
      ["Latest", fmtVal(i, i.last), fmtDate(i.last_date, i.freq)],
      ["Previous", i.prev != null ? fmtVal(i, i.prev) : "-", i.prev_date ? fmtDate(i.prev_date, i.freq) : ""],
      ["1 year ago", i.y1 != null ? fmtVal(i, i.y1) : "-", i.y1_date ? fmtDate(i.y1_date, i.freq) : ""],
      ["Average", fmtVal(i, i.avg10), "last 10 yrs of available data"],
      ["Lowest", fmtVal(i, i.min10), "last 10 yrs"],
      ["Highest", fmtVal(i, i.max10), "last 10 yrs"],
      ["Percentile", i.pctile + "th", `at or above ${i.pctile}% of past values (${i.n} obs.)`],
    ] : [];
    if (i.chg3m != null) st10.push(["3-month change", (i.chg3m > 0 ? "+" : "") + fmtNum(i.chg3m, 1) + "%", "used for status"]);

    panel.innerHTML = `
      <div class="d-head">
        <div><h2 id="d-title"><a href="${esc(i.source_url)}" target="_blank" rel="noopener" title="Open the original data provider">${esc(i.name)} ↗</a></h2>
        <p class="d-sub muted small">${esc(i.group)} · ${FREQ[i.freq]} · ${i.no === "+" ? "Added indicator" : "#" + esc(i.no) + " on your list"}</p></div>
        <div class="d-actions"><a class="ghost note-btn" href="notes/${esc(i.id)}.html" title="Open the study note for this indicator">📘 Study note</a>${canAdd ? `<button class="ghost add-btn" id="add-btn" aria-expanded="false" aria-controls="add-form">＋ Add value</button>` : ""}
        <button class="icon-btn" data-close aria-label="Close">✕</button></div>
      </div>
      ${byHand(i) ? `<p class="fill-note"><span class="fill-btn">✎ Fill manually</span> No automatic source gives the latest figure for this indicator, so add it yourself after each release${i.next_release ? ` (next: <b>${esc(i.next_release)}</b>)` : ""}. ${canAdd ? "Use <b>＋ Add value</b> above." : "See <b>Add a new value</b> under Data details."}</p>` : ""}
      ${canAdd ? addFormHtml(i) : ""}
      <div class="d-summary">
        <div><span class="value">${i.last != null ? fmtNum(i.last, i.dp) + unitHtml(i) : "No data yet"}</span><br>
          <span class="asof">${i.last_date ? (i.forecast_from ? "IMF projection for " : "") + fmtDate(i.last_date, i.freq) : ""}</span> ${deltaText(i)}</div>
        <div>${pill(st)}<br><span class="small">${esc(i.status_text || (i.manual ? "Add values to the CSV file to see status." : "Waiting for the first automatic update."))}</span></div>
        ${i.signal && i.signal !== "none" ? `<div class="lean"><span class="muted">Textbook MPC lean</span><br><b>${SIGNAL[i.signal]}</b></div>` : ""}
      </div>
      <div class="toolbar">
        <div class="seg" role="group" aria-label="Time range">${["1y", "3y", "5y", "10y", "max"].map((r) => `<button data-range="${r}">${r === "max" ? "Max" : r.toUpperCase()}</button>`).join("")}</div>
        <div class="seg" role="group" aria-label="Period">${periods.map((p) => `<button data-period="${p}">${PERIOD_LABEL[p]}</button>`).join("")}</div>
        <div class="seg" role="group" aria-label="View"><button data-view="chart">Chart</button><button data-view="table">Table</button></div>
      </div>
      <div id="chart-host"></div>
      ${st10.length ? `<div class="stats">${st10.map(([k, v, d]) => `<div class="stat"><span class="k">${k}</span><span class="v">${v}</span><br><span class="d">${esc(d)}</span></div>`).join("")}</div>` : ""}
      <div class="learn">
        <section class="wide"><h3>What it is</h3><p>${esc(i.about)}</p></section>
        <section><h3>Is a rise good or bad?</h3><span class="updir ${i.up}">${upTxt}</span><p>${esc(i.up_text)}</p></section>
        <section><h3>How to read it</h3><p>${esc(i.read)}</p></section>
        <section class="wide"><h3>MPC lens: what it means for your vote</h3><p>${esc(i.mpc)}</p></section>
        <section class="wide study"><h3>📘 Study note for deeper study</h3><p>What this indicator affects, how it moves the repo rate and the stock market, how to use it before an MPC meeting, and its strengths and weaknesses.</p>
          <p><a href="notes/${esc(i.id)}.html">Read the study note</a> · <a href="notes/word/${esc(i.id)}.docx" download="Study note - ${esc(i.name)}.docx">Download as Word</a> · <a href="notes/index.html">All study notes</a></p></section>
        <section class="wide"><h3>Status rules used here</h3>
          <p class="small">${i.basis === "chg3m" ? "Applied to the 3-month % change. " : ""}${i.bands.map((b, k) => {
            const lo = k === 0 ? null : i.bands[k - 1][0];
            const rng = lo == null ? (b[0] == null ? "Any value" : `Below ${b[0]}`) : b[0] == null ? `${lo} and above` : `${lo} to ${b[0]}`;
            return `${STATUS[b[1]].icon} <b>${rng}</b>: ${esc(b[3])}`;
          }).join("<br>")}</p></section>
      </div>
      <h3 style="margin-top:1.4rem">Data details</h3>
      <table class="meta">
        <tr><th>Original provider</th><td><a href="${esc(i.source_url)}" target="_blank" rel="noopener">${esc(i.source_name)} ↗</a></td></tr>
        <tr><th>Publication schedule</th><td>${esc(i.release)}</td></tr>
        <tr><th>Next release</th><td>${esc(i.next_release || "See schedule")}</td></tr>
        <tr><th>Dashboard refresh</th><td>${esc(i.refresh)}</td></tr>
        <tr><th>Automatic sources</th><td>${i.auto_sources.length ? esc(i.auto_sources.join(", ")) : i.derived ? "Computed from other indicators" : "None (manual)"}</td></tr>
        <tr><th>Observations</th><td>${i.n} (${i.manual_points} entered manually)</td></tr>
        ${canAdd ? `<tr><th>Add a new value</th><td>Use <b>＋ Add value</b> at the top, or type it in the <b>Entry</b> tab of your Google Sheet.</td></tr>` : ""}
        ${i.manual && !canAdd ? `<tr><th>Add a new value</th><td>Add a line to <code>data/manual/${i.id}.csv</code>, for example <code>${i.freq === "M" ? "2026-12" : "2026-12-31"},${fmtNum(i.last ?? 0, i.dp).replace(/,/g, "")},source note</code>
          ${fileUrl ? `<br><a href="${fileUrl}" target="_blank" rel="noopener">Open this file for editing on GitHub ↗</a>` : ""}</td></tr>` : ""}
      </table>
      <p style="margin-top:1.2rem"><a class="btn-primary" href="${esc(i.source_url)}" target="_blank" rel="noopener">Go to the original data provider ↗</a></p>`;

    chartState = { i, range: (i.pair && i.pair.range) || "10y", period: "raw", view: "chart" };
    const sync = () => {
      panel.querySelectorAll("[data-range]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.range === chartState.range));
      panel.querySelectorAll("[data-period]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.period === chartState.period));
      panel.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.view === chartState.view));
      renderChart();
    };
    panel.querySelectorAll("[data-range]").forEach((b) => (b.onclick = () => { chartState.range = b.dataset.range; sync(); }));
    panel.querySelectorAll("[data-period]").forEach((b) => (b.onclick = () => { chartState.period = b.dataset.period; sync(); }));
    panel.querySelectorAll("[data-view]").forEach((b) => (b.onclick = () => { chartState.view = b.dataset.view; sync(); }));
    wireAddForm(i, panel);
    showDrawer("#detail");
    sync();
    history.replaceState(null, "", "#" + id);
    if (wantAdd && canAdd) $("#add-btn", panel).click();
  }

  function showDrawer(sel) {
    const el = $(sel);
    el.hidden = false;
    document.body.style.overflow = "hidden";
    el.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => closeDrawer(sel)));
    $(".drawer-panel", el).focus();
  }
  function closeDrawer(sel) {
    $(sel).hidden = true;
    document.body.style.overflow = "";
    if (sel === "#detail") { chartState = null; history.replaceState(null, "", location.pathname + location.search); }
    if (lastFocus) lastFocus.focus();
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") ["#detail", "#guide"].forEach((s) => { if (!$(s).hidden) closeDrawer(s); });
  });
  $("#guide-btn").onclick = () => { lastFocus = document.activeElement; showDrawer("#guide"); };

  // shared with the MPC decision panel (assets/mpc.js)
  window.MPCUI = { D, byId, esc, fmtVal, fmtDate, fmtNum, pill, openDetail };

  // ---------------------------------------------------------------- go
  renderOverview();
  renderChips();
  renderSections();
  const fromHash = () => {
    const [id, extra] = location.hash.slice(1).split("/");      // "#cpi" or "#cpi/add" (from the email reminders)
    if (byId[id] && (!chartState || chartState.i.id !== id || extra === "add")) openDetail(id, extra === "add");
  };
  window.addEventListener("hashchange", fromHash);
  fromHash();
})();
