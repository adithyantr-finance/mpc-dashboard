"""
Fetches every indicator, merges automatic data with your manual CSV entries,
computes status / statistics, and writes data/dashboard.js (read by the web page).

Run:  python scripts/update.py            (fetch + build)
      python scripts/update.py --offline  (build from cached + manual data only)

Only the Python standard library is used - nothing to install.
"""
import csv
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import INDICATORS, GROUPS  # noqa: E402
import calendar_rules  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
AUTO = os.path.join(DATA, "auto")
MANUAL = os.path.join(DATA, "manual")
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
START = date(TODAY.year - 11, 1, 1)          # dashboard charts: ~10 years (+ one for YoY)
HIST_START = date(2000, 1, 1)                # Google Sheet archive: everything from 2000
SEED = os.path.join(DATA, "seed")            # older history typed in from official announcements
SHEET_CACHE = os.path.join(AUTO, "sheet_entries.csv")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
OFFLINE = "--offline" in sys.argv


# ----------------------------------------------------------------- helpers
def http_get(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def d(s):
    s = s.strip()
    if re.fullmatch(r"\d{4}-\d{2}", s):
        s += "-01"
    if re.fullmatch(r"\d{4}", s):
        s += "-12-31"
    return date.fromisoformat(s)


def read_csv(path):
    """Returns list of (date, value, note). Lines starting with # are comments."""
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8-sig") as f:
        rows = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    for row in csv.reader(rows):
        if not row or row[0].strip().lower() == "date":
            continue
        try:
            dt = d(row[0])
            val = float(row[1])
        except (ValueError, IndexError):
            print(f"   ! skipped bad row in {os.path.basename(path)}: {row}")
            continue
        note = row[2].strip() if len(row) > 2 else ""
        out.append((dt, val, note))
    return out


def write_cache(path, points):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "value"])
        for dt, v in sorted(points.items()):
            w.writerow([dt.isoformat(), round(v, 6)])


def read_cache(path):
    return {dt: v for dt, v, _ in read_csv(path)}


# ----------------------------------------------------------------- fetchers
def fetch_yahoo(symbol):
    start = int(datetime(HIST_START.year - 1, 1, 1, tzinfo=timezone.utc).timestamp())
    end = int(datetime.now(timezone.utc).timestamp()) + 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(symbol)}"
           f"?period1={start}&period2={end}&interval=1d")
    j = json.loads(http_get(url))
    res = j["chart"]["result"][0]
    ts = res["timestamp"]
    closes = res["indicators"]["quote"][0]["close"]
    out = {}
    for t, c in zip(ts, closes):
        if c is None:
            continue
        out[datetime.fromtimestamp(t, IST).date()] = float(c)
    return out


_rbi_cache = {}


def rbi_home_values():
    """Reads the 'Current Rates' panel of the RBI homepage."""
    if "v" in _rbi_cache:
        return _rbi_cache["v"]
    html = http_get("https://www.rbi.org.in/")
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"\s+", " ", text)
    v = {}

    def grab(pattern, key):
        m = re.search(pattern, text, re.I)
        if m:
            v[key] = float(m.group(1))

    grab(r"Policy Repo Rate\s*:\s*([\d.]+)\s*%", "repo")
    grab(r"\bCRR\s*:\s*([\d.]+)\s*%", "crr")
    grab(r"\bSLR\s*:\s*([\d.]+)\s*%", "slr")
    grab(r"91 day T-bills?\s*:\s*([\d.]+)\s*%", "tbill91")
    grab(r"INR\s*/\s*1 USD\s*:\s*([\d.]+)", "usdinr")
    # 10-year benchmark: the listed G-Sec whose maturity is closest to 10 years out
    bonds = re.findall(r"([\d.]+)%\s*GS\s*(\d{4})\s*:\s*([\d.]+)\s*%", text)
    if bonds:
        target = TODAY.year + 10
        best = min(bonds, key=lambda b: abs(int(b[1]) - target))
        if abs(int(best[1]) - target) <= 2:
            v["gsec10"] = float(best[2])
    _rbi_cache["v"] = v
    return v


def fetch_rbi_home(field):
    v = rbi_home_values()
    if field not in v:
        raise ValueError(f"'{field}' not found on RBI homepage")
    return {TODAY: v[field]}


def fetch_fred(series):
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:   # official API (free key, stored as a GitHub secret) - reliable from servers
        url = (f"https://api.stlouisfed.org/fred/series/observations?series_id={series}"
               f"&api_key={key}&file_type=json")
        j = json.loads(http_get(url, timeout=60))
        out = {}
        for o in j.get("observations", []):
            if o.get("value") not in (".", "", None):
                out[d(o["date"])] = float(o["value"])
        if not out:
            raise ValueError("no observations")
        return out
    txt = http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}", timeout=60)
    out = {}
    for row in list(csv.reader(txt.splitlines()))[1:]:
        if len(row) < 2 or row[1] in (".", ""):
            continue
        try:
            out[d(row[0])] = float(row[1])
        except ValueError:
            pass
    if not out:
        raise ValueError("no observations")
    return out


def fetch_worldbank(code):
    j = json.loads(http_get(f"https://api.worldbank.org/v2/country/IND/indicator/{code}?format=json&per_page=200"))
    out = {}
    for r in j[1] or []:
        if r.get("value") is not None:
            out[date(int(r["date"]), 12, 31)] = float(r["value"])
    return out


def fetch_imf(code):
    """IMF World Economic Outlook. The SDMX service works from servers; the older DataMapper
    API (blocked for scripts since 2026) is only a fallback."""
    try:
        j = json.loads(http_get("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.RES/WEO/+/"
                                f"IND.{code}.A?dimensionAtObservation=TIME_PERIOD&attributes=dsd&measures=all", timeout=60))
        st = j["data"]["structures"][0]
        periods = [x for x in st["dimensions"]["observation"] if x["id"] == "TIME_PERIOD"][0]["values"]
        series = list(j["data"]["dataSets"][0]["series"].values())[0]["observations"]
        out = {date(int(periods[int(k)]["value"]), 12, 31): float(v[0])
               for k, v in series.items() if v and v[0] not in (None, "")}
        if out:
            return out
        raise ValueError("no observations")
    except Exception as first:   # noqa: BLE001
        try:
            j = json.loads(http_get(f"https://www.imf.org/external/datamapper/api/v1/{code}/IND"))
        except Exception:   # noqa: BLE001
            raise first
        vals = j["values"][code]["IND"]
        return {date(int(y), 12, 31): float(v) for y, v in vals.items() if v is not None}


def yoy(points):
    out = {}
    for dt, v in points.items():
        try:
            prev = points.get(dt.replace(year=dt.year - 1))
        except ValueError:
            prev = None
        if prev:
            out[dt] = (v / prev - 1) * 100
    return out


_dead_hosts = {}   # source kind -> error; once a site is unreachable we skip it for the rest of the run


def run_source(ind, src):
    kind = src[0]
    if kind in _dead_hosts:
        raise RuntimeError(f"skipped, site unreachable earlier this run ({_dead_hosts[kind]})")
    try:
        return _run_source(ind, src)
    except (TimeoutError, ConnectionError, OSError) as e:
        if not isinstance(e, urllib.error.HTTPError) or e.code in (403, 429, 503):
            _dead_hosts[kind] = str(e)[:40]
        raise


def _run_source(ind, src):
    kind = src[0]
    if kind == "yahoo":
        return fetch_yahoo(src[1])
    if kind == "rbi_home":
        return fetch_rbi_home(src[1])
    if kind == "fred":
        pts = fetch_fred(src[1])
        if ind["freq"] == "Q":   # FRED dates a quarter by its first day; use the quarter's last day (like manual entries)
            pts = {(date(dt.year + (dt.month + 2) // 12, (dt.month + 2) % 12 + 1, 1) - timedelta(days=1)): v
                   for dt, v in pts.items()}
        return yoy(pts) if src[2] == "yoy" else pts
    if kind == "fred_diff":   # first series minus second, in billions (e.g. imports - exports = trade deficit)
        a, b = fetch_fred(src[1]), fetch_fred(src[2])
        return {dt: (a[dt] - b[dt]) / 1e9 for dt in a if dt in b}
    if kind == "worldbank":
        return fetch_worldbank(src[1])
    if kind == "imf":
        return fetch_imf(src[1])
    raise ValueError(f"unknown source {kind}")


# ----------------------------------------------------------------- build series
def collect(ind, log):
    """Merge automatic sources (in priority order) and manual entries."""
    merged, notes, origin = {}, {}, {}
    for src in reversed(ind["auto"]):           # lowest priority first, later ones overwrite
        tag = f"{src[0]}:{src[1]}"
        cache_path = os.path.join(AUTO, f"{ind['id']}__{src[0]}_{re.sub(r'[^A-Za-z0-9]', '', src[1])}.csv")
        cached = read_cache(cache_path)
        status = "cached"
        if not OFFLINE:
            try:
                fresh = run_source(ind, src)
                if src[0] == "rbi_home":
                    cached.update(fresh)             # daily snapshots: build history up over time
                else:
                    cached = fresh                   # full-history sources: replace (also drops revised points)
                write_cache(cache_path, cached)
                status = f"ok ({len(fresh)} pts)"
            except Exception as e:                   # noqa: BLE001 - any failure just falls back to cache
                status = f"failed: {str(e)[:90]}"
        log.append(f"{ind['id']:<14} {tag:<28} {status}; cache {len(cached)} pts")
        for dt, v in cached.items():
            merged[dt] = v
            origin[dt] = src[0]
    # typed-in values: older seeded history < manual CSV files < your Google Sheet (highest priority)
    typed = [("seed", read_csv(os.path.join(SEED, f"{ind['id']}.csv")))]
    if ind["manual"]:
        typed.append(("manual", read_csv(os.path.join(MANUAL, f"{ind['id']}.csv"))))
    typed.append(("sheet", SHEET.get(ind["id"], [])))
    for tag, rows in typed:
        for dt, v, note in rows:
            merged[dt] = v
            origin[dt] = tag
            if note:
                notes[dt.isoformat()] = note
            elif dt.isoformat() in notes and tag != "seed":
                notes.pop(dt.isoformat())
    return merged, notes, origin


# ----------------------------------------------------------------- Google Sheet entries
SHEET = {}   # indicator id -> [(date, value, note)], filled by load_sheet_entries()


def parse_entry_date(s):
    """Accepts 2026-12-31, 2026-12, 2026, 31/12/2026, 31-12-2026, Dec 2026, Dec-2026, December 2026."""
    s = str(s).strip()
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"([A-Za-z]{3,9})[\s-]+(\d{4})", s)
    if m:
        return date(int(m.group(2)), datetime.strptime(m.group(1)[:3].title(), "%b").month, 1)
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ].*", s)
    if m:
        s = m.group(1)
    return d(s)


def load_sheet_entries(log):
    """Reads the Entry tab of your Google Sheet through its web app (needs SHEET_PASSCODE).
    On any problem the last good copy (data/auto/sheet_entries.csv) is used, so values never vanish."""
    url = ""
    try:
        with open(os.path.join(ROOT, "assets", "config.js"), encoding="utf-8") as f:
            m = re.search(r"sheetWebApp\s*:\s*\"([^\"]*)\"", f.read())
            url = m.group(1).strip() if m else ""
    except OSError:
        pass
    pw = os.environ.get("SHEET_PASSCODE", "").strip()
    rows, status = None, "not set up (no web app URL / SHEET_PASSCODE secret)"
    if url and pw and not OFFLINE:
        try:
            req = urllib.request.Request(url, data=json.dumps({"action": "entries", "passcode": pw}).encode(),
                                         headers={"Content-Type": "text/plain;charset=utf-8", "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode("utf-8"))
            if not j.get("ok"):
                raise ValueError(j.get("error", "web app said no"))
            rows = j.get("rows", [])
            os.makedirs(AUTO, exist_ok=True)
            with open(SHEET_CACHE, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["date", "indicator", "value", "note"])
                w.writerows(rows)
            status = f"ok ({len(rows)} rows)"
        except Exception as e:   # noqa: BLE001
            status = f"failed: {str(e)[:90]}"
    if rows is None and os.path.exists(SHEET_CACHE):
        with open(SHEET_CACHE, encoding="utf-8") as f:
            rows = list(csv.reader(f))[1:]
        status += f"; using last saved copy ({len(rows)} rows)"
    ids = {i["id"] for i in INDICATORS if not i["derived"]}
    by_name = {i["name"].lower(): i["id"] for i in INDICATORS}
    used = 0
    for row in rows or []:
        if len(row) < 3 or not str(row[0]).strip():
            continue
        key = str(row[1]).split("·")[0].strip()
        iid = key if key in ids else by_name.get(str(row[1]).strip().lower())
        try:
            dt = parse_entry_date(row[0])
            val = float(str(row[2]).replace(",", "").replace("%", "").strip())
        except (ValueError, TypeError):
            log.append(f"sheet          skipped bad row: {row[:3]}")
            continue
        if iid not in ids:
            log.append(f"sheet          skipped unknown indicator: {row[1]}")
            continue
        SHEET.setdefault(iid, []).append((dt, val, str(row[3]).strip() if len(row) > 3 else ""))
        used += 1
    log.append(f"{'sheet':<14} {'google-sheet:Entry':<28} {status}; {used} values used")


def asof(points_sorted, dt):
    """Value of a step series in force on date dt."""
    val = None
    for p, v in points_sorted:
        if p <= dt:
            val = v
        else:
            break
    return val


def derive(kind, series):
    repo = sorted(series["repo"].items())
    out = {}
    if kind == "wacr_spread":
        for dt, w in series["wacr"].items():
            r = asof(repo, dt if dt.day != 1 else dt + timedelta(days=27))
            if r is not None:
                out[dt] = (w - r) * 100
    elif kind == "term_spread":
        for dt, g in series["gsec10"].items():
            r = asof(repo, dt if dt.day != 1 else dt + timedelta(days=27))
            if r is not None:
                out[dt] = (g - r) * 100
    elif kind == "real_rate":
        for dt, c in series["cpi"].items():
            month_end = (dt.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            r = asof(repo, month_end)
            if r is not None:
                out[dt] = r - c
    return out


# ----------------------------------------------------------------- analytics
def band_for(ind, x):
    for b in ind["bands"]:
        if b[0] is None or x < b[0]:
            return b
    return ind["bands"][-1]


def value_near(pts, target):
    """Latest observation on or before target."""
    best = None
    for dt, v in pts:
        if dt <= target:
            best = (dt, v)
        else:
            break
    return best


STALE_DAYS = {"D": 45, "W": 21, "F": 40, "M": 75, "Q": 200, "H": 400, "A": 800, "E": 9999, "S": 9999}


def next_release(ind):
    eid = calendar_rules.event_of(ind["id"])
    if eid:
        nd = calendar_rules.next_date(eid, TODAY)
        if nd:
            t = calendar_rules.EVENTS[eid]["time"]
            return nd.strftime("%d %b %Y") + (f" ({t})" if t else "")
    if ind["next_hint"]:
        return ind["next_hint"]
    rd = ind["release_day"]
    if rd:
        y, m = TODAY.year, TODAY.month
        cand = date(y, m, rd)
        if cand < TODAY:
            m += 1
            if m == 13:
                y, m = y + 1, 1
            cand = date(y, m, rd)
        while cand.weekday() >= 5:
            cand += timedelta(days=1)
        return f"~{cand.strftime('%d %b %Y')} (estimated)"
    return None


def analyse(ind, pts):
    pts = sorted((dt, v) for dt, v in pts.items() if dt >= START)
    info = {"n": len(pts)}
    if not pts:
        info["status"] = "nodata"
        return pts, info
    last_dt, last = pts[-1]
    info["last_date"], info["last"] = last_dt.isoformat(), last
    if ind["step"]:
        # step series (policy rates): 'previous' = the rate before the last change
        changes = [i for i in range(1, len(pts)) if pts[i][1] != pts[i - 1][1]]
        if changes:
            k = changes[-1]
            info["prev_date"], info["prev"] = pts[k - 1][0].isoformat(), pts[k - 1][1]
            info["changed_on"] = pts[k][0].isoformat()
    elif len(pts) > 1:
        info["prev_date"], info["prev"] = pts[-2][0].isoformat(), pts[-2][1]
    y1 = value_near(pts, last_dt - timedelta(days=365))
    if y1 and (last_dt - y1[0]).days < 500:
        info["y1_date"], info["y1"] = y1[0].isoformat(), y1[1]
    ten = [v for dt, v in pts if dt >= last_dt - timedelta(days=3653)]
    info["avg10"] = sum(ten) / len(ten)
    info["min10"], info["max10"] = min(ten), max(ten)
    info["pctile"] = round(100 * sum(1 for v in ten if v <= last) / len(ten))
    # status
    basis_val = last
    if ind["basis"] == "chg3m":
        base = value_near(pts, last_dt - timedelta(days=91))
        basis_val = (last / base[1] - 1) * 100 if base and base[1] else None
        info["chg3m"] = basis_val
    if basis_val is not None:
        b = band_for(ind, basis_val)
        info["status"], info["signal"], info["status_text"] = b[1], b[2], b[3]
    else:
        info["status"], info["signal"] = "info", "none"
        info["status_text"] = "Status needs about 3 months of history - it will appear as data builds up"
    if (TODAY - last_dt).days > STALE_DAYS.get(ind["freq"], 9999) and not ind["forecast_years"]:
        info["stale"] = True
        if (TODAY - last_dt).days > 400:   # far too old to judge the economy today
            info["status"], info["signal"] = "nodata", "none"
            info["status_text"] = (f"Latest available figure is from {last_dt.strftime('%b %Y')} - too old to judge today's economy. "
                                   + ("Add recent values with 'Add value' or in your Google Sheet." if ind["manual"] else ""))
    return pts, info


# ----------------------------------------------------------------- manual templates
def ensure_manual_templates():
    os.makedirs(MANUAL, exist_ok=True)
    for ind in INDICATORS:
        if not ind["manual"]:
            continue
        p = os.path.join(MANUAL, f"{ind['id']}.csv")
        if os.path.exists(p):
            continue
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(f"# {ind['name']}  (unit:{ind['unit'] or ' index'})\n")
            f.write(f"# Source: {ind['source_name']} - {ind['source_url']}\n")
            f.write("# One row per release: date,value,note   (date as YYYY-MM-DD, or YYYY-MM for a monthly figure)\n")
            f.write("date,value,note\n")


# ----------------------------------------------------------------- main
def main():
    ensure_manual_templates()
    log, raw, extra = [], {}, {}
    load_sheet_entries(log)
    for ind in INDICATORS:
        if ind["derived"]:
            continue
        raw[ind["id"]], notes, origin = collect(ind, log)
        extra[ind["id"]] = (notes, origin)
    for ind in INDICATORS:
        if ind["derived"]:
            raw[ind["id"]] = derive(ind["derived"], raw)
            extra[ind["id"]] = ({}, {})

    out = []
    for ind in INDICATORS:
        pts, info = analyse(ind, raw[ind["id"]])
        notes, origin = extra[ind["id"]]
        meta = {k: v for k, v in ind.items() if k not in ("auto",)}
        meta["auto_sources"] = [f"{s[0]}:{s[1]}" for s in ind["auto"]]
        meta["next_release"] = next_release(ind)
        meta["series"] = [[dt.isoformat(), round(v, 4)] for dt, v in pts]
        meta["notes"] = notes
        meta["manual_points"] = sum(1 for dt, _ in pts if origin.get(dt) in ("manual", "sheet", "seed"))
        meta["last_origin"] = origin.get(pts[-1][0]) if pts else None
        if ind["forecast_years"]:
            meta["forecast_from"] = TODAY.year
            cur = [p for p in pts if p[0].year == TODAY.year]
            if cur:   # show the current-year projection rather than the far future
                info.update({"last_date": cur[0][0].isoformat(), "last": cur[0][1]})
                b = band_for(ind, cur[0][1])
                info["status"], info["signal"], info["status_text"] = b[1], b[2], b[3]
                prev = [p for p in pts if p[0].year == TODAY.year - 1]
                if prev:
                    info["prev_date"], info["prev"] = prev[0][0].isoformat(), prev[0][1]
        meta.update(info)
        out.append(meta)

    payload = {"generated": datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), "groups": GROUPS, "indicators": out}
    with open(os.path.join(DATA, "dashboard.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(DATA, "dashboard.js"), "w", encoding="utf-8") as f:
        f.write("window.DASHBOARD = ")
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")
    # full history from 2000 for the Google Sheet archive (the web page does not load this file)
    keep = ("id", "no", "name", "group", "unit", "dp", "freq", "up", "source_name", "source_url", "manual", "derived",
            "release", "last", "last_date", "prev", "prev_date", "status", "status_text", "signal", "next_release")
    hist = []
    for meta in out:
        notes, origin = extra[meta["id"]]
        full = sorted((dt, v) for dt, v in raw[meta["id"]].items() if dt >= HIST_START)
        h = {k: meta.get(k) for k in keep}
        h["first_date"] = full[0][0].isoformat() if full else None
        h["series"] = [[dt.isoformat(), round(v, 4), "computed" if meta["derived"] else origin.get(dt, "")] for dt, v in full]
        h["notes"] = notes
        hist.append(h)
    with open(os.path.join(DATA, "history.json"), "w", encoding="utf-8") as f:
        json.dump({"generated": payload["generated"], "start": HIST_START.isoformat(), "indicators": hist},
                  f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(DATA, "fetch_log.txt"), "w", encoding="utf-8") as f:
        f.write(f"Run {payload['generated']}{' (offline)' if OFFLINE else ''}\n" + "\n".join(log) + "\n")
    print("\n".join(log))
    have = sum(1 for i in out if i["n"])
    print(f"\nBuilt data/dashboard.js - {have}/{len(out)} indicators have data.")


if __name__ == "__main__":
    main()
