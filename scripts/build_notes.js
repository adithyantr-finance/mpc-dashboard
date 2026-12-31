// Builds the study notes from notes/src/<id>.md:
//   notes/<id>.html      printable page for each indicator (linked from the dashboard)
//   notes/index.html     list of all notes
//   notes/word/<id>.docx Word version of each note
//
// Run it only after editing a note:   npm install docx@9   then   node scripts/build_notes.js
// The generated files are committed, so the website never needs this script.

const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const NOTES = path.join(ROOT, "notes");
const SRC = path.join(NOTES, "src");
const AUTHOR = "Adithyan T.R";

// ---------------------------------------------------------------- inputs
const dash = JSON.parse(
  fs.readFileSync(path.join(ROOT, "data", "dashboard.js"), "utf8").replace(/^[^{]*/, "").replace(/;\s*$/, "")
);
const repo = (fs.readFileSync(path.join(ROOT, "assets", "config.js"), "utf8").match(/^\s*githubRepo:\s*"([^"]+)"/m) || [])[1];
const SITE = repo ? `https://${repo.split("/")[0]}.github.io/${repo.split("/")[1]}/` : "";

const ORDER = dash.indicators.map((i) => i.id); // dashboard order
const META = Object.fromEntries(dash.indicators.map((i) => [i.id, i]));

function parse(file) {
  const raw = fs.readFileSync(file, "utf8").replace(/\r\n/g, "\n");
  const m = raw.match(/^---\n([\s\S]*?)\n---\n/);
  const fm = {};
  m[1].split("\n").forEach((l) => { const k = l.indexOf(":"); fm[l.slice(0, k).trim()] = l.slice(k + 1).trim(); });
  const lines = raw.slice(m[0].length).split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    let mm;
    if ((mm = l.match(/^(#{2,3}) (.*)$/))) { blocks.push({ t: mm[1].length === 2 ? "h2" : "h3", text: mm[2] }); i++; continue; }
    if ((mm = l.match(/^!\[(.*?)\]\((.*?)\)\s*$/))) { blocks.push({ t: "img", alt: mm[1], src: mm[2] }); i++; continue; }
    if (l.startsWith("|")) {
      const rows = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        const r = lines[i].trim();
        if (!/^\|[\s\-:|]+\|$/.test(r)) rows.push(r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
        i++;
      }
      blocks.push({ t: "table", head: rows[0], rows: rows.slice(1) });
      continue;
    }
    if (/^- /.test(l) || /^\d+\. /.test(l)) {
      const ordered = /^\d+\. /.test(l);
      const items = [];
      const re = ordered ? /^\d+\. / : /^- /;
      while (i < lines.length && re.test(lines[i])) { items.push(lines[i].replace(re, "")); i++; }
      blocks.push({ t: ordered ? "ol" : "ul", items });
      continue;
    }
    blocks.push({ t: "p", text: l });
    i++;
  }
  return { id: fm.id, title: fm.title, blocks };
}

const notes = {};
for (const f of fs.readdirSync(SRC).filter((f) => f.endsWith(".md"))) {
  const n = parse(path.join(SRC, f));
  notes[n.id] = n;
}
const ids = ORDER.filter((id) => notes[id]);
for (const id of Object.keys(notes)) if (!ids.includes(id)) ids.push(id);

// ---------------------------------------------------------------- related notes
// Phrases that point to another indicator's note. Acronyms are matched case-sensitively.
const PHRASES = {
  repo: ["repo rate"], cpi: ["headline CPI", "CPI inflation", "actual CPI"], core: ["core inflation"],
  food: ["food inflation"], fuel: ["fuel inflation", "pump prices"], infl_exp: ["inflation expectations", "household expectations"],
  gdp: ["actual GDP", "GDP growth", "quarterly GDP"], iip: ["IIP"], pmi: ["PMI"],
  corp_sales: ["corporate sales growth", "company sales"], corp_profit: ["operating profit growth", "company profits"], credit: ["credit growth", "bank credit"],
  laf: ["LAF"], wacr: ["WACR"], crr: ["CRR"], slr: ["SLR"], m3: ["M3", "money supply"],
  gsec10: ["G-Sec", "India's 10-year"], usdinr: ["USD/INR", "rupee"], fpi: ["FPI", "foreign portfolio"],
  fxres: ["foreign exchange reserves"], trade: ["trade deficit"], monsoon: ["monsoon"], reservoir: ["reservoir"],
  kharif: ["kharif", "sowing"], us10y: ["US 10-year", "US yields", "US yield"], imf_gdp: ["IMF"],
  gnpa: ["GNPA", "bad loans", "NPA"], brent: ["Brent", "crude"], rbi_cpi_proj: ["inflation projection"],
  rbi_gdp_proj: ["growth projection"], wacr_spread: ["WACR-repo spread"], tbill91: ["T-bill"],
  real_rate: ["real rate", "real policy rate"], term_spread: ["term spread", "yield curve"],
  cad: ["current account"], fedfunds: ["Fed funds", "FOMC", "the Fed"], dxy: ["DXY", "dollar index"], vix: ["VIX"],
};
const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const phraseRe = (p) => new RegExp(`(^|[^A-Za-z])(${escRe(p)})(?![A-Za-z])`, /^[A-Z0-9/-]+$/.test(p) ? "g" : "gi");
function allText(n) {
  return n.blocks.map((b) => b.text || (b.items || []).join(" ") || (b.rows ? [b.head, ...b.rows].flat().join(" ") : "")).join(" ");
}
function related(n) {
  const txt = allText(n);
  const score = [];
  for (const [id, ps] of Object.entries(PHRASES)) {
    if (id === n.id || !notes[id]) continue;
    let c = 0;
    for (const p of ps) c += (txt.match(phraseRe(p)) || []).length;
    if (id === "wacr" && n.id === "wacr_spread") c = 99;
    if (c) score.push([id, c]);
  }
  return score.sort((a, b) => b[1] - a[1]).slice(0, 8).map((s) => s[0]);
}

// ---------------------------------------------------------------- HTML
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const label = (id) => (notes[id] ? notes[id].title : id);
const noLabel = (id) => (META[id] && META[id].no !== "+" ? `Indicator #${META[id].no}` : "Added indicator");
const wordName = (id) => `Study note - ${label(id)}.docx`;

// Link other notes inside "Use it with ..." sentences.
function linkMentions(html, selfId) {
  const done = new Set();
  for (const [id, ps] of Object.entries(PHRASES)) {
    if (id === selfId || !notes[id] || done.has(id)) continue;
    for (const p of ps) {
      const re = new RegExp(`(^|[^A-Za-z>])(${escRe(esc(p))})(?![A-Za-z])`, /^[A-Z0-9/-]+$/.test(p) ? "" : "i");
      if (re.test(html)) {
        html = html.replace(re, `$1<a href="${id}.html">$2</a>`);
        done.add(id);
        break;
      }
    }
  }
  return html;
}

function blocksHtml(n) {
  return n.blocks.map((b) => {
    if (b.t === "h2") return `<h2 id="${slug(b.text)}">${inline(b.text)}</h2>`;
    if (b.t === "h3") return `<h3>${inline(b.text)}</h3>`;
    if (b.t === "img") return `<figure><img src="${esc(b.src)}" alt="${esc(b.alt)}" loading="lazy"></figure>`;
    if (b.t === "ul" || b.t === "ol") return `<${b.t}>${b.items.map((x) => `<li>${inline(x)}</li>`).join("")}</${b.t}>`;
    if (b.t === "table") {
      return `<div class="tbl"><table><thead><tr>${b.head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${b.rows
        .map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    }
    const h = inline(b.text);
    return `<p>${/^Use (it|them) with/.test(b.text) ? linkMentions(h, n.id) : h}</p>`;
  }).join("\n");
}

const HEAD = (title) => `<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<link rel="stylesheet" href="../assets/style.css">
<link rel="stylesheet" href="notes.css">
<script>
  (function () {
    var t = localStorage.getItem("mpc-theme"), s = localStorage.getItem("mpc-size");
    if (t) document.documentElement.setAttribute("data-theme", t);
    else if (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches) document.documentElement.setAttribute("data-theme", "dark");
    if (s) document.documentElement.style.fontSize = s + "px";
  })();
</script>
</head>`;

function notePage(id, k) {
  const n = notes[id];
  const prev = ids[k - 1], next = ids[k + 1];
  const h2s = n.blocks.filter((b) => b.t === "h2");
  const rel = related(n);
  const m = META[id];
  return `${HEAD(`${n.title} · Study note`)}
<body class="note">
<header class="nbar no-print">
  <a href="../#${id}">← Back to the dashboard</a>
  <span class="nbar-r"><a href="index.html">All study notes</a>
  <a href="word/${id}.docx" download="${esc(wordName(id))}">⬇ Download as Word</a>
  <button type="button" onclick="window.print()">🖨 Print</button></span>
</header>
<main class="paper">
  <p class="kicker">${esc(m ? m.group : "")} · ${noLabel(id)}</p>
  <h1>${esc(n.title)}</h1>
  <p class="byline">Study note by ${AUTHOR}</p>
  <aside class="live" data-id="${id}" aria-live="polite"><span class="muted small">Loading the latest value…</span></aside>
  <nav class="toc no-print" aria-label="On this page"><b>On this page</b>${h2s.map((b) => `<a href="#${slug(b.text)}">${esc(b.text)}</a>`).join("")}</nav>
  ${blocksHtml(n)}
  ${rel.length ? `<section class="related"><h2 id="related-study-notes">Related study notes</h2><ul>${rel.map((r) => `<li><a href="${r}.html">${esc(label(r))}</a></li>`).join("")}</ul></section>` : ""}
  <p class="foot small muted">This note explains how the indicator works and is written to stay useful over time. For current values, use the live box above or the dashboard.</p>
</main>
<nav class="pager no-print" aria-label="More notes">
  ${prev ? `<a href="${prev}.html" rel="prev">← ${esc(label(prev))}</a>` : "<span></span>"}
  <a href="index.html">All notes</a>
  ${next ? `<a href="${next}.html" rel="next">${esc(label(next))} →</a>` : "<span></span>"}
</nav>
<script src="../data/dashboard.js"></script>
<script src="notes.js"></script>
</body>
</html>
`;
}

function indexPage() {
  const groups = dash.groups.filter((g) => ids.some((id) => META[id] && META[id].group === g));
  const other = ids.filter((id) => !META[id]);
  const item = (id) => `<li data-id="${id}"><a href="${id}.html">${esc(label(id))}</a> <span class="muted small">${noLabel(id)}</span>
      <span class="stat-dot" data-dot="${id}"></span>
      <a class="small word" href="word/${id}.docx" download="${esc(wordName(id))}">Word</a></li>`;
  return `${HEAD("Study notes · Student MPC Dashboard")}
<body class="note">
<header class="nbar no-print"><a href="../">← Back to the dashboard</a></header>
<main class="paper">
  <h1>Study notes</h1>
  <p class="byline">by ${AUTHOR}</p>
  <p>One note for each of the ${ids.length} indicators on the dashboard: what it is, what it affects, how it moves the repo rate and the stock market, how to use it before an MPC meeting, and its strengths and weaknesses. The notes stay useful over time; the dashboard shows the current values. Each note can be printed or downloaded as a Word file.</p>
  ${groups.map((g) => `<h2>${esc(g)}</h2><ul class="nlist">${ids.filter((id) => META[id] && META[id].group === g).map(item).join("")}</ul>`).join("\n")}
  ${other.length ? `<h2>Other</h2><ul class="nlist">${other.map(item).join("")}</ul>` : ""}
</main>
<script src="../data/dashboard.js"></script>
<script src="notes.js"></script>
</body>
</html>
`;
}

for (const [k, id] of ids.entries()) fs.writeFileSync(path.join(NOTES, `${id}.html`), notePage(id, k));
fs.writeFileSync(path.join(NOTES, "index.html"), indexPage());
console.log(`HTML: ${ids.length} notes + index`);

// ---------------------------------------------------------------- Word
let docx;
try { docx = require("docx"); } catch (e) { console.log("docx package not installed - Word files skipped (npm install docx@9)"); process.exit(0); }
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, Table, TableRow, TableCell, WidthType, ShadingType,
  ImageRun, AlignmentType, LevelFormat, BorderStyle, Footer, PageNumber, ExternalHyperlink,
} = docx;

const FONT = "Calibri";
const W = 9026; // A4 width 11906 minus 2 x 1440 margins
const BLUE = "1B64BE";
const runs = (s, opt = {}) => s.split(/(\*\*.+?\*\*)/).filter(Boolean).map((part) =>
  part.startsWith("**") ? new TextRun({ text: part.slice(2, -2), bold: true, ...opt }) : new TextRun({ text: part, ...opt }));
function pngSize(file) { const b = fs.readFileSync(file); return [b.readUInt32BE(16), b.readUInt32BE(20)]; }
const cellBorder = { style: BorderStyle.SINGLE, size: 4, color: "C9CED6" };
const borders = { top: cellBorder, bottom: cellBorder, left: cellBorder, right: cellBorder };

function colWidths(t) {
  const n = t.head.length;
  const len = t.head.map((h, c) => Math.max(h.length, ...t.rows.map((r) => (r[c] || "").length), 6));
  const w = len.map((l) => Math.max(1200, Math.round((W * Math.sqrt(l)) / len.reduce((a, b) => a + Math.sqrt(b), 0))));
  const s = w.reduce((a, b) => a + b, 0);
  w[n - 1] += W - s;
  return w;
}

function docFor(id) {
  const n = notes[id];
  const m = META[id];
  let listNo = 0;
  const children = [
    new Paragraph({ children: [new TextRun({ text: `${m ? m.group + " · " : ""}${noLabel(id)}`, color: "666666", size: 20 })], spacing: { after: 60 } }),
    new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun(n.title)] }),
    new Paragraph({ children: [new TextRun({ text: `Study note by ${AUTHOR}`, italics: true, color: "555555" })], spacing: { after: 120 } }),
  ];
  if (SITE) {
    children.push(new Paragraph({
      spacing: { after: 240 },
      border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: BLUE, space: 6 } },
      children: [new TextRun({ text: "Latest value and chart: ", color: "555555", size: 20 }),
        new ExternalHyperlink({ link: `${SITE}#${id}`, children: [new TextRun({ text: `${SITE}#${id}`, style: "Hyperlink", size: 20 })] })],
    }));
  }
  for (const b of n.blocks) {
    if (b.t === "h2") children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: runs(b.text) }));
    else if (b.t === "h3") children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: runs(b.text) }));
    else if (b.t === "p") children.push(new Paragraph({ children: runs(b.text), spacing: { after: 120 } }));
    else if (b.t === "ul") b.items.forEach((x) => children.push(new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: runs(x), spacing: { after: 60 } })));
    else if (b.t === "ol") { listNo++; b.items.forEach((x) => children.push(new Paragraph({ numbering: { reference: "numbers", level: 0, instance: listNo }, children: runs(x), spacing: { after: 60 } }))); }
    else if (b.t === "img") {
      const f = path.join(NOTES, b.src);
      if (!fs.existsSync(f)) continue;
      const [pw, ph] = pngSize(f);
      const width = 600, height = Math.round((ph / pw) * width);
      children.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 120, after: 200 }, children: [new ImageRun({ type: "png", data: fs.readFileSync(f), transformation: { width, height }, altText: { title: b.alt, description: b.alt, name: path.basename(f) } })] }));
    } else if (b.t === "table") {
      const widths = colWidths(b);
      const mk = (cells, head) => new TableRow({
        tableHeader: head,
        cantSplit: true,
        children: widths.map((w, c) => new TableCell({
          width: { size: w, type: WidthType.DXA }, borders,
          shading: head ? { type: ShadingType.CLEAR, fill: "E8F0FB", color: "auto" } : undefined,
          margins: { top: 60, bottom: 60, left: 100, right: 100 },
          children: [new Paragraph({ children: runs(cells[c] || "", { size: 20, bold: head || undefined }) })],
        })),
      });
      children.push(new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: widths, rows: [mk(b.head, true), ...b.rows.map((r) => mk(r, false))] }));
      children.push(new Paragraph({ children: [], spacing: { after: 120 } }));
    }
  }
  const rel = related(n);
  if (rel.length) {
    children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun("Related study notes")] }));
    rel.forEach((r) => children.push(new Paragraph({
      numbering: { reference: "bullets", level: 0 },
      children: SITE ? [new ExternalHyperlink({ link: `${SITE}notes/${r}.html`, children: [new TextRun({ text: label(r), style: "Hyperlink" })] })] : [new TextRun(label(r))],
    })));
  }
  return new Document({
    creator: AUTHOR,
    title: `${n.title} - study note`,
    styles: {
      default: { document: { run: { font: FONT, size: 22 } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", next: "Normal", run: { font: FONT, size: 44, bold: true, color: "1A1A1A" }, paragraph: { spacing: { before: 0, after: 60 }, keepNext: true } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 30, bold: true, color: BLUE }, paragraph: { spacing: { before: 320, after: 120 }, keepNext: true, outlineLevel: 0 } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 25, bold: true, color: "333333" }, paragraph: { spacing: { before: 220, after: 100 }, keepNext: true, outlineLevel: 1 } },
      ],
    },
    numbering: {
      config: [
        { reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
        { reference: "numbers", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 300 } } } }] },
      ],
    },
    sections: [{
      properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1300, bottom: 1300, left: 1440, right: 1440 } } },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [
        new TextRun({ text: `${n.title} · Study note by ${AUTHOR} · Page `, size: 16, color: "888888" }),
        new TextRun({ children: [PageNumber.CURRENT], size: 16, color: "888888" }),
      ] })] }) },
      children,
    }],
  });
}

(async () => {
  const out = path.join(NOTES, "word");
  fs.mkdirSync(out, { recursive: true });
  for (const id of ids) fs.writeFileSync(path.join(out, `${id}.docx`), await Packer.toBuffer(docFor(id)));
  console.log(`Word: ${ids.length} files in notes/word`);
})();
