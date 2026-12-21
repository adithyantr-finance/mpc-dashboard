/* Student MPC Dashboard - MPC decision panel (Phase 3). Runs after app.js and uses its helpers. */
(function () {
  "use strict";
  const U = window.MPCUI;
  if (!U) return;
  const { byId, esc, fmtVal, fmtDate, fmtNum, pill, openDetail } = U;
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  // ---------------------------------------------------------------- saved on this device only
  const LS = "mpc-panel";
  let store = {};
  try { store = JSON.parse(localStorage.getItem(LS) || "{}"); } catch (e) { store = {}; }
  store.settings = Object.assign({ rstar: 1.5, potential: 6.5, infl: "rbi_cpi_proj" }, store.settings || {});
  store.votes = store.votes || {};
  store.member = store.member || "";
  const save = () => localStorage.setItem(LS, JSON.stringify(store));

  // ---------------------------------------------------------------- the five pillars
  // weight = share of the overall evidence balance; [id, weight inside the pillar]
  const PILLARS = [
    { id: "infl", name: "Inflation today", w: 30, q: "Is inflation close to the 4% target?",
      ids: [["cpi", 2], ["core", 2], ["food", 1], ["fuel", 1]] },
    { id: "outlook", name: "Inflation outlook", w: 25, q: "Where will inflation be in 4-6 quarters, when today's decision bites?",
      ids: [["rbi_cpi_proj", 2], ["infl_exp", 1], ["brent", 1], ["usdinr", 1], ["monsoon", 1], ["reservoir", 1], ["kharif", 1]] },
    { id: "growth", name: "Growth", w: 20, q: "Is the economy running above or below its potential?",
      ids: [["gdp", 2], ["rbi_gdp_proj", 1], ["pmi", 1], ["iip", 1], ["credit", 1], ["m3", 1], ["imf_gdp", 1]] },
    { id: "ext", name: "External & global", w: 15, q: "Do global rates, the dollar or capital flows limit the RBI's room?",
      ids: [["us10y", 1], ["fedfunds", 1], ["dxy", 1], ["fpi", 1], ["fxres", 1], ["trade", 1], ["cad", 1], ["vix", 1]] },
    { id: "stance", name: "Stance, liquidity & stability", w: 10, q: "Is policy already tight or loose, and is the banking system sound?",
      ids: [["real_rate", 2], ["wacr_spread", 1], ["laf", 1], ["term_spread", 1], ["gnpa", 1]] },
  ];
  const DEFAULT_W = Object.fromEntries(PILLARS.map((p) => [p.id, p.w]));
  store.settings.weights = Object.assign({}, DEFAULT_W, store.settings.weights || {});
  const W = (id) => Math.max(0, Number(store.settings.weights[id]) || 0);
  const wTotal = () => PILLARS.reduce((n, p) => n + W(p.id), 0);
  const wShare = (id) => (wTotal() ? (100 * W(id)) / wTotal() : 0);
  const customW = () => PILLARS.some((p) => W(p.id) !== DEFAULT_W[p.id]);
  let wtsOpen = false;
  const SCORE = { hike: 1, hold: 0, cut: -1 };
  const LEAN_NAME = { hike: "Hike", hold: "Hold", cut: "Cut" };

  function evalPillar(p) {
    let num = 0, den = 0;
    const rows = [], missing = [];
    p.ids.forEach(([id, w]) => {
      const i = byId[id];
      if (!i) return;
      if (i.last == null || i.status === "nodata") { missing.push(i); return; }
      const voting = SCORE[i.signal] != null && ["good", "watch", "bad"].includes(i.status);
      const ww = voting ? w * (i.stale ? 0.5 : 1) : 0;
      if (voting) { num += ww * SCORE[i.signal]; den += ww; }
      rows.push({ i, voting, w: ww });
    });
    return Object.assign({}, p, { score: den ? num / den : null, rows, missing });
  }

  function evaluate() {
    const pillars = PILLARS.map(evalPillar);
    let num = 0, den = 0;
    pillars.forEach((p) => { if (p.score != null) { num += W(p.id) * p.score; den += W(p.id); } });
    const used = pillars.reduce((n, p) => n + p.rows.filter((r) => r.voting).length, 0);
    const total = pillars.reduce((n, p) => n + p.ids.length, 0);
    return { pillars, score: den ? num / den : null, coverage: den, used, total };
  }

  function leanOf(s) {
    if (s == null) return { k: "none", t: "Not enough data" };
    if (s >= 0.5) return { k: "hike", t: "Hike" };
    if (s >= 0.2) return { k: "hike", t: "Hold, leaning towards a hike" };
    if (s > -0.2) return { k: "hold", t: "Hold" };
    if (s > -0.5) return { k: "cut", t: "Hold, leaning towards a cut" };
    return { k: "cut", t: "Cut" };
  }

  // diverging bar: cut (left) ... hold (centre) ... hike (right)
  function balanceBar(s, big) {
    const pos = s == null ? 50 : ((Math.max(-1, Math.min(1, s)) + 1) / 2) * 100;
    const fillL = Math.min(50, pos), fillW = Math.abs(pos - 50);
    const k = leanOf(s).k;
    return `<div class="bal ${big ? "big" : ""}" role="img" aria-label="Evidence balance ${s == null ? "not available" : fmtNum(s, 2)}: ${leanOf(s).t}">
      <div class="bal-track">
        <span class="bal-zone hold"></span>
        ${s == null ? "" : `<span class="bal-fill ${k}" style="left:${fillL}%;width:${fillW}%"></span>
        <span class="bal-mark" style="left:${pos}%"></span>`}
        <span class="bal-mid"></span>
      </div>
      ${big ? `<div class="bal-scale"><span>◀ Cut</span><span>Hold</span><span>Hike ▶</span></div>` : ""}
    </div>`;
  }
  const signed = (s, dp) => (s > 0 ? "+" : s < 0 ? "−" : "") + fmtNum(Math.abs(s), dp);

  // ---------------------------------------------------------------- policy rule (Taylor-type)
  const INFL_CHOICES = [["rbi_cpi_proj", "RBI CPI projection (forward-looking)"], ["cpi", "Headline CPI (latest)"], ["core", "Core CPI (latest)"]];
  function rule() {
    const s = store.settings, inf = byId[s.infl], g = byId.gdp, repo = byId.repo;
    if (!inf || inf.last == null || !repo || repo.last == null) return null;
    const pi = inf.last, growth = g && g.last != null ? g.last : null;
    const gap = growth == null ? 0 : growth - s.potential;
    const rate = s.rstar + pi + 0.5 * (pi - 4) + 0.5 * gap;
    return { inf, pi, growth, gap, rate, repo: repo.last, diff: rate - repo.last };
  }

  // ---------------------------------------------------------------- dates
  function parseNext(txt) {
    const m = /(\d{1,2}) (\w{3}) (\d{4})/.exec(txt || "");
    if (!m) return "";
    const mi = MONTHS.indexOf(m[2]);
    return mi < 0 ? "" : `${m[3]}-${String(mi + 1).padStart(2, "0")}-${m[1].padStart(2, "0")}`;
  }
  const niceDate = (iso) => (iso ? fmtDate(iso, "D") : "-");
  const addDays = (iso, n) => { const d = new Date(iso + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  function valueAt(series, iso) {
    let v = null;
    for (const [d, x] of series || []) { if (d <= iso) v = x; else break; }
    return v;
  }

  // ---------------------------------------------------------------- vote options
  const ACTIONS = [["cut50", -0.5, "Cut 50 bps"], ["cut25", -0.25, "Cut 25 bps"], ["hold", 0, "Hold"], ["hike25", 0.25, "Hike 25 bps"], ["hike50", 0.5, "Hike 50 bps"]];
  const STANCES = ["Accommodative", "Neutral", "Withdrawal of accommodation"];
  const NOTES = [["infl", "Inflation - what do you see?", "e.g. Headline is above 6% mainly because of food; core is stable at 4.5%, so demand pressure is limited…"],
    ["growth", "Growth - what do you see?", "e.g. GDP and PMI are strong, so the economy can take a higher rate…"],
    ["ext", "External & global", "e.g. US yields above 5% and a strong dollar put pressure on the rupee…"],
    ["risks", "Risks to the outlook", "e.g. Upside: monsoon, oil. Downside: global slowdown…"],
    ["why", "Your rationale (the key reason for your vote)", "e.g. With inflation forecast above target for the next 4 quarters and growth above potential, a 25 bps hike anchors expectations…"]];
  const actionOf = (k) => ACTIONS.find((a) => a[0] === k) || ACTIONS[2];
  // repo rate going into the meeting (today's rate for a future meeting)
  function baseRepo() {
    const r = byId.repo;
    if (!r || r.last == null) return null;
    if (r.last_date && meeting <= r.last_date) { const v = valueAt(r.series, addDays(meeting, -1)); if (v != null) return v; }
    return r.last;
  }

  let meeting = parseNext(byId.repo && byId.repo.next_release) || new Date().toISOString().slice(0, 10);
  const vote = () => (store.votes[meeting] = store.votes[meeting] || { action: "", stance: "", notes: {} });

  // ---------------------------------------------------------------- render
  const host = $("#mpc-view");
  function render() {
    const E = evaluate(), L = leanOf(E.score);
    host.innerHTML = `
      <div class="mpc-head">
        <div><h2>MPC decision panel</h2>
          <p class="muted small">Weigh the evidence, check it against a policy rule, then cast and explain your vote. Your vote and notes are saved in this browser only.</p></div>
        <label class="ctl">Meeting decision date <input type="date" id="mpc-date" value="${meeting}"></label>
      </div>

      <div class="overview mpc-top">
        <div class="widget wide2"><h2>Evidence balance</h2>
          <div class="lean-big ${L.k}">${esc(L.t)}</div>
          ${balanceBar(E.score, true)}
          <p class="note">Score ${E.score == null ? "-" : signed(E.score, 2)} on a scale from −1 (every indicator says cut) to +1 (every indicator says hike).
            Built from ${E.used} of ${E.total} indicators across five pillars. Older data counts half.
            ${customW() ? "<b>Using your own pillar weights.</b>" : "Inflation carries the most weight because the RBI's legal mandate is the 4% CPI target."}</p>
          <details class="wts" ${wtsOpen ? "open" : ""}><summary>⚖️ Adjust pillar weights${customW() ? " (custom)" : ""}</summary>
            <div class="wts-grid">${PILLARS.map((p) => `<label for="w-${p.id}">${esc(p.name)}</label>
              <input id="w-${p.id}" type="number" min="0" max="100" step="5" data-w="${p.id}" value="${W(p.id)}">
              <span class="muted small">${fmtNum(wShare(p.id), 0)}%</span>`).join("")}</div>
            <p class="note">Total ${fmtNum(wTotal(), 0)}. The weights are rescaled to 100%, so the total doesn't need to be exactly 100. Set a pillar to 0 to ignore it.
              <button class="linkish" id="w-reset">Reset to 30 / 25 / 20 / 15 / 10</button></p>
          </details>
        </div>
        <div class="widget" id="mpc-rule"></div>
        <div class="widget" id="mpc-stance"></div>
      </div>

      <h3 class="mpc-sub">The five pillars <span class="muted small">click any indicator for its chart and explanation</span></h3>
      <div class="pillars">${E.pillars.map(pillarCard).join("")}</div>

      <h3 class="mpc-sub">Your vote</h3>
      <div class="widget vote" id="mpc-vote"></div>

      <h3 class="mpc-sub">Your past votes vs the RBI</h3>
      <div class="widget" id="mpc-history"></div>

      <details class="widget how"><summary><b>How this panel works</b></summary>
        <ul>
          <li><b>Each indicator's lean</b> (Hike, Hold, Cut) comes from its status rules: for example, CPI above 6% leans Hike and a negative real rate leans Hike. These are textbook readings, not RBI rules.</li>
          <li><b>Pillar score</b> = weighted average of the leans in that pillar (Hike +1, Hold 0, Cut −1). Key indicators (headline and core CPI, the RBI projection, GDP, the real rate) count double. Context indicators such as forex reserves show data but do not vote.</li>
          <li><b>Evidence balance</b> = the pillars weighted 30 / 25 / 20 / 15 / 10. Above +0.5 reads Hike, +0.2 to +0.5 Hold with a hike bias, −0.2 to +0.2 Hold, and so on.</li>
          <li><b>Policy rule</b>: a Taylor-type rule, repo = r* + π + 0.5 × (π − 4) + 0.5 × (growth − potential). It uses the growth gap as a rough stand-in for the output gap. Real central banks move in 25 bps steps and smooth their moves, so compare the <i>direction</i> of the gap, not its full size.</li>
          <li>None of these replaces judgement. The RBI also weighs <i>why</i> inflation is high (supply shock or demand), how long it will last, and financial stability.</li>
        </ul>
      </details>`;

    renderRule(); renderStance(); renderVote(E); renderHistory();
    $(".wts", host).ontoggle = (e) => { wtsOpen = e.target.open; };
    $$("[data-w]", host).forEach((inp) => (inp.onchange = () => {
      store.settings.weights[inp.dataset.w] = Math.max(0, Math.min(100, parseFloat(inp.value) || 0));
      wtsOpen = true; save(); const y = window.scrollY; render(); window.scrollTo(0, y);
      const again = $(`#w-${inp.dataset.w}`); if (again) again.focus();
    }));
    $("#w-reset").onclick = () => { wtsOpen = true; store.settings.weights = Object.assign({}, DEFAULT_W); save(); const y = window.scrollY; render(); window.scrollTo(0, y); };
    $("#mpc-date").onchange = (e) => { if (e.target.value) { meeting = e.target.value; renderVote(evaluate()); } };
    $$("[data-open]", host).forEach((b) => (b.onclick = () => openDetail(b.dataset.open)));
  }

  function pillarCard(p) {
    const L = leanOf(p.score);
    const rows = p.rows.map(({ i, voting, w }) => `
      <button class="prow" data-open="${i.id}">
        <span class="pname">${esc(i.name)}${i.stale ? ' <span class="stale small">(older data)</span>' : ""}</span>
        <span class="pval">${fmtVal(i, i.last)}<span class="muted small"> ${fmtDate(i.last_date, i.freq)}</span></span>
        <span class="pstat">${pill(i.status)}</span>
        <span class="plean ${voting ? i.signal : "ctx"}">${voting ? LEAN_NAME[i.signal] + (w >= 2 ? " ×2" : "") : "context"}</span>
      </button>`).join("");
    const miss = p.missing.length ? `<p class="muted small pmiss">No data yet: ${p.missing.map((i) => `<button class="linkish" data-open="${i.id}">${esc(i.name)}</button>`).join(", ")}</p>` : "";
    return `<section class="pillar">
      <div class="phead"><h4>${esc(p.name)}</h4><span class="muted small">weight ${fmtNum(wShare(p.id), 0)}%</span></div>
      <p class="pq muted small">${esc(p.q)}</p>
      <div class="plean-row"><span class="lean-tag ${L.k}">${esc(L.t)}</span><span class="muted small">${p.score == null ? "" : "score " + signed(p.score, 2)}</span></div>
      ${balanceBar(p.score, false)}
      <div class="prows">${rows || '<p class="muted small">No indicator in this pillar has data yet.</p>'}</div>
      ${miss}
    </section>`;
  }

  function renderRule() {
    const s = store.settings, R = rule();
    const el = $("#mpc-rule");
    const body = R ? `
      <div class="rule-nums">
        <div><span class="k">Rule suggests</span><span class="v">${fmtNum(R.rate, 2)}%</span></div>
        <div><span class="k">Repo today</span><span class="v">${fmtNum(R.repo, 2)}%</span></div>
        <div><span class="k">Gap</span><span class="v ${R.diff > 0.125 ? "up" : R.diff < -0.125 ? "down" : ""}">${signed(R.diff * 100, 0)} bps</span></div>
      </div>
      <p class="note">${fmtNum(s.rstar, 2)} (r*) + ${fmtNum(R.pi, 2)} (π) + 0.5 × (${fmtNum(R.pi, 2)} − 4) + 0.5 × (${R.growth == null ? "n/a" : fmtNum(R.growth, 1)} − ${fmtNum(s.potential, 1)})
        = <b>${fmtNum(R.rate, 2)}%</b>. ${R.diff > 0.125 ? "Policy looks <b>too loose</b> by this rule: it points to hikes." : R.diff < -0.125 ? "Policy looks <b>too tight</b> by this rule: it points to cuts." : "Policy is <b>about right</b> by this rule."}</p>`
      : `<p class="muted">Needs an inflation value and the repo rate.</p>`;
    el.innerHTML = `<h2>Policy rule check</h2>${body}
      <div class="rule-ctl">
        <label>Inflation measure <select id="r-infl">${INFL_CHOICES.map(([v, t]) => `<option value="${v}" ${v === s.infl ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label>Neutral real rate r* <input id="r-rstar" type="number" step="0.25" min="0" max="4" value="${s.rstar}">%</label>
        <label>Potential growth <input id="r-pot" type="number" step="0.25" min="3" max="10" value="${s.potential}">%</label>
      </div>`;
    const upd = () => {
      s.infl = $("#r-infl").value;
      s.rstar = parseFloat($("#r-rstar").value) || 0;
      s.potential = parseFloat($("#r-pot").value) || 0;
      save(); renderRule(); renderStance(); updateStatement();
    };
    ["#r-infl", "#r-rstar", "#r-pot"].forEach((id) => ($(id).onchange = upd));
  }

  function renderStance() {
    const repo = byId.repo, cpi = byId.cpi, proj = byId.rbi_cpi_proj, sp = byId.wacr_spread, r = store.settings.rstar;
    const prevRepo = repo && repo.prev;
    const rows = [];
    if (repo && repo.last != null) rows.push(["Repo rate", `${fmtNum(repo.last, 2)}%`, prevRepo != null && prevRepo !== repo.last ? `${repo.last > prevRepo ? "raised" : "cut"} from ${fmtNum(prevRepo, 2)}% on ${niceDate(repo.changed_on)}` : "unchanged"]);
    if (cpi && cpi.last != null && repo) {
      const rr = repo.last - cpi.last;
      rows.push(["Real rate (vs CPI today)", `${signed(rr, 2)}%`, rr < r - 0.25 ? `below neutral (${fmtNum(r, 2)}%): policy is loose` : rr > r + 0.25 ? `above neutral (${fmtNum(r, 2)}%): policy is tight` : "close to neutral"]);
    }
    if (proj && proj.last != null && repo) {
      const rr = repo.last - proj.last;
      rows.push(["Real rate (vs RBI forecast)", `${signed(rr, 2)}%`, rr < r - 0.25 ? "forward-looking: loose" : rr > r + 0.25 ? "forward-looking: tight" : "forward-looking: near neutral"]);
    }
    if (sp && sp.last != null) rows.push(["WACR − repo", `${signed(sp.last, 0)} bps`, sp.last > 10 ? "liquidity is tight (deficit)" : sp.last < -10 ? "liquidity is in surplus" : "liquidity is balanced"]);
    $("#mpc-stance").innerHTML = `<h2>Where policy stands</h2>
      <table class="kv">${rows.map(([k, v, d]) => `<tr><th>${k}</th><td><b>${v}</b><br><span class="muted small">${esc(d)}</span></td></tr>`).join("")}</table>
      <p class="note">A real rate below the neutral rate stimulates the economy; above it, it cools demand.</p>`;
  }

  function renderVote(E) {
    E = E || evaluate();
    const v = vote(), repo = baseRepo();
    $("#mpc-vote").innerHTML = `
      <div class="vote-grid">
        <div>
          <label class="lbl">Your name (for the statement)</label>
          <input id="v-member" type="text" value="${esc(store.member)}" placeholder="e.g. Member 3">
          <label class="lbl">Repo rate decision${repo != null ? ` <span class="muted small">(now ${fmtNum(repo, 2)}%)</span>` : ""}</label>
          <div class="seg vote-seg" role="radiogroup" aria-label="Repo rate decision">
            ${ACTIONS.map(([k, d, t]) => `<button role="radio" data-act="${k}" aria-pressed="${v.action === k}" aria-checked="${v.action === k}">${t}${repo != null ? `<br><span class="small">${fmtNum(repo + d, 2)}%</span>` : ""}</button>`).join("")}
          </div>
          <label class="lbl">Policy stance</label>
          <div class="seg" role="radiogroup" aria-label="Policy stance">
            ${STANCES.map((s) => `<button role="radio" data-stance="${esc(s)}" aria-pressed="${v.stance === s}" aria-checked="${v.stance === s}">${s}</button>`).join("")}
          </div>
          <p class="muted small">Dashboard evidence: <b>${esc(leanOf(E.score).t)}</b>. Policy rule: <b>${(() => { const R = rule(); return R ? (R.diff > 0.125 ? "hike" : R.diff < -0.125 ? "cut" : "hold") : "-"; })()}</b>. You are free to disagree; explain why in your rationale.</p>
          ${NOTES.map(([k, t, ph]) => `<label class="lbl" for="n-${k}">${t}</label><textarea id="n-${k}" data-note="${k}" rows="${k === "why" ? 4 : 3}" placeholder="${esc(ph)}">${esc(v.notes[k] || "")}</textarea>`).join("")}
          <p class="muted small" id="v-saved">✔ Saved automatically in this browser for the meeting on ${niceDate(meeting)}. You can come back and edit it any time.
            <button class="linkish danger" id="v-delete">🗑 Delete this vote and its notes</button></p>
        </div>
        <div class="statement-col">
          <div class="st-head"><b>Your statement</b>
            <span class="st-btns"><button class="ghost" id="st-copy">Copy</button><button class="ghost" id="st-dl">Download .txt</button><button class="ghost" id="st-print">Print / PDF</button></span></div>
          <pre class="statement" id="statement"></pre>
        </div>
      </div>`;
    $$("[data-act]").forEach((b) => (b.onclick = () => { v.action = b.dataset.act; persist(); renderVote(); renderHistory(); }));
    $$("[data-stance]").forEach((b) => (b.onclick = () => { v.stance = b.dataset.stance; persist(); renderVote(); }));
    $$("[data-note]").forEach((t) => {
      t.oninput = () => { v.notes[t.dataset.note] = t.value; persist(); updateStatement(); };
      t.onchange = () => renderHistory();
    });
    $("#v-delete").onclick = () => deleteVote(meeting);
    $("#v-member").oninput =(e) => { store.member = e.target.value; save(); updateStatement(); };
    $("#st-copy").onclick = () => navigator.clipboard.writeText(statementText()).then(() => flash("#st-copy", "Copied ✔"));
    $("#st-dl").onclick = () => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([statementText()], { type: "text/plain" }));
      a.download = `MPC-vote-${meeting}.txt`; a.click(); URL.revokeObjectURL(a.href);
    };
    $("#st-print").onclick = () => {
      const w = window.open("", "_blank");
      if (!w) return;
      w.document.write(`<!DOCTYPE html><title>MPC vote ${meeting}</title><pre style="font:14px/1.5 Georgia,serif;white-space:pre-wrap;max-width:700px;margin:40px auto">${esc(statementText())}</pre>`);
      w.document.close(); w.focus(); w.print();
    };
    updateStatement();
  }
  function deleteVote(k) {
    if (!confirm(`Delete your vote and notes for the meeting on ${niceDate(k)}? This cannot be undone.`)) return;
    delete store.votes[k]; save();
    renderVote(); renderHistory();
  }
  function openVote(k) {
    meeting = k;
    const d = $("#mpc-date"); if (d) d.value = k;
    renderVote(); $("#mpc-vote").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function persist() { vote().saved = new Date().toISOString(); save(); }
  function flash(sel, txt) { const b = $(sel), o = b.textContent; b.textContent = txt; setTimeout(() => (b.textContent = o), 1500); }

  function summaryLine(p) {
    const parts = p.rows.map(({ i }) => `${i.name} ${fmtVal(i, i.last)} (${fmtDate(i.last_date, i.freq)})`);
    return parts.length ? parts.join("; ") : "no data yet";
  }

  function statementText() {
    const v = vote(), E = evaluate(), R = rule(), repo = baseRepo();
    const [, d] = actionOf(v.action);
    const to = repo != null ? repo + d : null;
    let decision;
    if (!v.action) decision = "(Choose your repo rate decision.)";
    else if (d === 0) decision = `I vote to keep the policy repo rate unchanged at ${fmtNum(repo, 2)}%.`;
    else decision = `I vote to ${d > 0 ? "raise" : "reduce"} the policy repo rate by ${Math.abs(d * 100)} basis points, from ${fmtNum(repo, 2)}% to ${fmtNum(to, 2)}%.`;
    const stance = v.stance ? ` I vote to set the stance at "${v.stance}".` : "";
    const n = v.notes, blk = (t, k) => (n[k] && n[k].trim() ? `${t}:\n${n[k].trim()}\n\n` : "");
    const assess = blk("Inflation", "infl") + blk("Growth", "growth") + blk("External and global", "ext") + blk("Risks to the outlook", "risks");
    const P = Object.fromEntries(E.pillars.map((p) => [p.id, p]));
    return `STUDENT MONETARY POLICY COMMITTEE
Member's vote and statement

Member: ${store.member || "-"}
Meeting decision date: ${niceDate(meeting)}

DECISION
${decision}${stance}

WHAT THE DATA SHOW
Inflation today: ${summaryLine(P.infl)}.
Inflation outlook: ${summaryLine(P.outlook)}.
Growth: ${summaryLine(P.growth)}.
External & global: ${summaryLine(P.ext)}.
Stance & liquidity: ${summaryLine(P.stance)}.

Dashboard evidence balance: ${E.score == null ? "n/a" : signed(E.score, 2)} (${leanOf(E.score).t})${customW() ? `, using my pillar weights: ${PILLARS.map((p) => `${p.name} ${fmtNum(wShare(p.id), 0)}%`).join(", ")}` : ""}.
${R ? `Policy rule (Taylor-type, r* ${fmtNum(store.settings.rstar, 2)}%, potential growth ${fmtNum(store.settings.potential, 1)}%): ${fmtNum(R.rate, 2)}% against a repo rate of ${fmtNum(R.repo, 2)}% (gap ${signed(R.diff * 100, 0)} bps).` : ""}

${assess ? "MY ASSESSMENT\n" + assess : ""}RATIONALE
${(n.why || "").trim() || "(Write the key reason for your vote.)"}
`;
  }
  function updateStatement() { const el = $("#statement"); if (el) el.textContent = statementText(); }

  function renderHistory() {
    const repo = byId.repo;
    const used = (v) => v.action || v.stance || Object.values(v.notes || {}).some((t) => t && t.trim());
    const keys = Object.keys(store.votes).filter((k) => used(store.votes[k])).sort().reverse();
    if (!keys.length) { $("#mpc-history").innerHTML = `<p class="muted small">Votes you cast here are listed with the RBI's actual decision once it is announced, so you can see how your reading compares.</p>`; return; }
    const rows = keys.map((k) => {
      const v = store.votes[k], [, mine, label0] = actionOf(v.action), label = v.action ? label0 : "No decision yet";
      let rbi = "Not announced yet", match = "";
      if (v.action && repo && repo.last_date && repo.last_date >= addDays(k, 1)) {
        const before = valueAt(repo.series, addDays(k, -1)), after = valueAt(repo.series, addDays(k, 1));
        if (before != null && after != null) {
          const ch = Math.round((after - before) * 100) / 100;
          rbi = ch === 0 ? `Hold at ${fmtNum(after, 2)}%` : `${ch > 0 ? "Hike" : "Cut"} ${Math.abs(Math.round(ch * 100))} bps to ${fmtNum(after, 2)}%`;
          match = Math.abs(ch - mine) < 0.001 ? '<span class="t-good">✔ Same as RBI</span>' : Math.sign(ch) === Math.sign(mine) ? "≈ Same direction" : '<span class="t-bad">✖ Different</span>';
        }
      }
      return `<tr><td>${niceDate(k)}${k === meeting ? ' <span class="badge">open</span>' : ""}</td><td>${label}${v.stance ? `<br><span class="muted small">${esc(v.stance)}</span>` : ""}</td><td>${rbi}</td><td>${match}</td>
        <td class="row-btns"><button class="ghost" data-vopen="${k}">✎ Open / edit</button><button class="ghost danger" data-vdel="${k}">🗑 Delete</button></td></tr>`;
    }).join("");
    $("#mpc-history").innerHTML = `<table class="data-table"><thead><tr><th>Meeting</th><th>Your vote</th><th>RBI decision</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table>
      <p class="muted small">Saved in this browser only. To keep a permanent copy, use Download .txt or Print / PDF on the statement.</p>`;
    $$("[data-vopen]").forEach((b) => (b.onclick = () => { openVote(b.dataset.vopen); renderHistory(); }));
    $$("[data-vdel]").forEach((b) => (b.onclick = () => deleteVote(b.dataset.vdel)));
  }

  // ---------------------------------------------------------------- view switching
  const tabs = $$(".viewtabs [data-view]");
  function show(view) {
    const mpc = view === "mpc";
    $("#dash-view").hidden = mpc;
    host.hidden = !mpc;
    tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.view === view)));
    if (mpc && !host.innerHTML) render();
    if (mpc) history.replaceState(null, "", "#mpc");
    else if (location.hash === "#mpc") history.replaceState(null, "", location.pathname + location.search);
  }
  tabs.forEach((t) => (t.onclick = () => show(t.dataset.view)));
  if (location.hash === "#mpc") show("mpc");
  window.addEventListener("hashchange", () => { if (location.hash === "#mpc") show("mpc"); });
})();
