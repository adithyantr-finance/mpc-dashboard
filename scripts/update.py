"""
Fetches every indicator, merges automatic data with your manual CSV entries,
computes status / statistics, and writes data/dashboard.js (read by the web page).

Run:  python scripts/update.py            (fetch + build)
      python scripts/update.py --offline  (build from cached + manual data only)
      python scripts/update.py --check       (GitHub's hourly look: is there anything to do? builds nothing)
      python scripts/update.py --sheet-only  (read your Google Sheet, take everything else from the saved data)

Only the Python standard library is used. Reading the CWC reservoir bulletin also needs
'pypdf' (pip install pypdf); without it, or when CWC refuses the connection (it refuses
GitHub's servers), the reservoir indicator simply stays on manual entry.
"""
import csv
import html
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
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
SHEET_ONLY = "--sheet-only" in sys.argv       # new typed values only: no other website is contacted
FULL_EVERY = timedelta(hours=5)               # GitHub's hourly check asks for a full fetch once the last is this old


# ----------------------------------------------------------------- helpers
def http_bytes(url, timeout=40, data=None, headers=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def http_get(url, timeout=40, data=None, headers=None):
    return http_bytes(url, timeout, data, headers).decode("utf-8", errors="replace")


def page_text(raw):
    """Visible text of a web page on one line."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).replace("\u00a0", " ")


MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                                       "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def long_date(s):
    """'December 29, 2026', 'Dec. 15, 2026' or 'Sept. 5, 2025' -> date."""
    m = re.match(r"([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", s.strip())
    return date(int(m.group(3)), MONTHS[m.group(1).title()], int(m.group(2)))


def num(s):
    return float(s.replace(",", ""))


SCAN_STATE = os.path.join(AUTO, "scan_state.json")   # where the release scanners stopped last time


def load_state():
    try:
        with open(SCAN_STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(AUTO, exist_ok=True)
    with open(SCAN_STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=True)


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
RBI_SITE = "https://www.rbi.org.in/"


def rbi_home_values():
    """Reads the 'Current Rates' panel of the RBI homepage."""
    if "v" in _rbi_cache:
        return _rbi_cache["v"]
    html = _rbi_cache["html"] = http_get(RBI_SITE)
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"\s+", " ", text)
    # RBI's new website (1 Jan 2027) keeps the rates as a list of "label", "value" pairs inside the page
    for label, value in re.findall(r'"label":"((?:[^"\\]|\\.)*)","value":"([^"]*)"', html):
        text += f" ; {json.loads(chr(34) + label + chr(34))} : {value}"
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


# ----------------------------------------------------------------- RBI press releases and surveys
STATE = {}   # what was already read, loaded in main() and saved at the end of an online run
RBI_API = "https://services.rbi.org.in/content/api/v1/"   # the open data service that fills RBI's web pages (new website, 1 Jan 2027)
RBI_KINDS = {   # words in a press release's title -> the indicators read from it
    r"money market operations": ("laf", "wacr"),
    r"weekly statistical supplement": ("fxres", "credit", "m3"),
    r"resolution.{0,8}monetary policy committee": ("rbi_cpi_proj", "rbi_gdp_proj"),
    r"governor.?s statement": ("gnpa",),
    r"private corporate (?:business )?sector": ("corp_sales",)}


def rbi_json(path, page):
    """One answer of RBI's data service. It is sometimes overloaded (error 502), so a failed request is repeated once;
    after that the same data is looked for inside the web page that shows it."""
    for again in (True, False):
        try:
            return json.loads(http_get(RBI_API + path))
        except Exception as e:   # noqa: BLE001
            problem = e if isinstance(e, OSError) else ValueError("RBI's website refused the request (this is not 'nothing new')")
            if again:
                time.sleep(4)
    try:
        inside = re.search(r'<script[^>]*id="ng-state"[^>]*>(.*?)</script>', http_get(RBI_SITE + page), re.S)
        return next(v["body"] for k, v in json.loads(inside[1]).items() if f"/api/v1/{path.split('?')[0]}?" in k and v.get("status") == 200)
    except Exception:   # noqa: BLE001
        raise problem from None


def rbi_item(slug):
    """(date, text) of one release or survey: 'Date : Jan 01, 2027 <title> <text of the page>'."""
    j = rbi_json(slug + "?lang=en", slug)
    parts = [x["data"] for x in j["sections"] if isinstance(x.get("data"), dict)]
    issued = date.fromisoformat(next(p["date_iso"] for p in parts if p.get("date_iso"))[:10])
    body = " ".join(p[k] for p in parts for k in ("body", "description") if isinstance(p.get(k), str))
    return issued, f"Date : {issued:%b %d, %Y} {page_text(j['title'])} {page_text(body)}"


def rbi_list(since):
    """([(date, number, title, address)] of the press releases dated `since` or later, whether the list is complete)."""
    out = []
    try:
        for page in range(1, 13):
            items = rbi_json(f"listing/items?page={page}&per_page=50&sort=newest&content_type=press_releases&lang=en", "press-releases")["items"]
            out += [(date.fromisoformat(x["date_iso"][:10]), x["nid"], page_text(x["title"]), x["slug"]) for x in items if x.get("slug")]
            if not items or items[-1]["date_iso"][:10] < since.isoformat():
                break
        return [x for x in out if x[0] >= since], True
    except Exception:   # noqa: BLE001
        if out:
            return [x for x in out if x[0] >= since], False
        html = _rbi_cache.get("html") or ""          # the home page shows the newest nine or so
        links = dict.fromkeys(re.findall(r'href="/?(press-releases/([a-z0-9\-]+)-(\d+))"', html))
        if not links:
            raise
        return [(TODAY, int(n), words.replace("-", " "), slug) for slug, words, n in links], False


def parse_rbi_press(t, found):
    """Picks the numbers the dashboard needs out of one press release."""
    m = re.search(r"Money Market Operations as on (\w+\.? \d{1,2}, \d{4})", t)
    if m:   # daily: LAF position and the call money rate (WACR)
        dt = long_date(m.group(1))
        # the day is printed again beside today's operations: RBI's page for 30 Dec 2026 carries the figures of the 28th
        day = re.search(r"\bMSF\W{0,6}(?:[A-Z][a-z]{2}, )?(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", t)
        if not day or date(int(day[3]), int(day[2]), int(day[1])) != dt:
            raise ValueError(f"the page for {dt} shows the operations of {day[0][-10:] if day else 'no day'}")
        c = re.search(r"I\. Call Money\s+[\d,]+(?:\.\d+)?\s+(\d+(?:\.\d+)?)\s", t)
        if c:
            found["wacr"][dt] = float(c.group(1))
        f = re.search(r"F\. Net liquidity injected \(outstanding including today.s operations\)\s*"
                      r"(?:\[[^\]]*\])?\s*\*?\s*(-?[\d,]+(?:\.\d+)?)", t)
        if not f:
            raise ValueError("the daily LAF release has a new layout")
        # RBI reports net injection (+); the dashboard shows surplus liquidity as positive, in lakh crore
        found["laf"][dt] = -num(f.group(1)) / 1e5
        return
    if re.search(r"Weekly Statistical Supplement\s*[–-]\s*Extract", t):
        m = re.search(r"Foreign Exchange Reserves\*?\s+Item\s+As on (\w+\.? \d{1,2}, \d{4}).{0,400}?"
                      r"1 Total Reserves\s+(-?[\d,]+)\s+(-?[\d,]+)", t)
        if not m:
            raise ValueError("the weekly release has a new layout")
        found["fxres"][long_date(m.group(1))] = num(m.group(3)) / 1000   # US$ million -> US$ billion
        m = re.search(r"Business in India.{0,40}?Outstanding as on (\w+\.? \d{1,2}, \d{4}).{0,1500}?"
                      r"7\.1a Growth \(Per cent\)\s+((?:-?[\d.]+\s+){4}-?[\d.]+)", t)
        if m:   # last column = year-on-year growth of bank credit
            found["credit"][long_date(m.group(1))] = float(m.group(2).split()[-1])
        m = wss_m3(t)
        if m:
            found["m3"][m[0]] = m[1]
        return
    m = re.search(r"Performance of (?:the )?Private Corporate (?:Business )?Sector during Q([1-4])\s*:\s*(\d{4})-\d{2}", t, re.I)
    if m:   # quarterly: sales growth of listed private non-financial companies, all companies together
        v = corp_sales_growth(t)
        if v is not None:
            found["corp_sales"][fiscal_quarter_end(int(m.group(1)), int(m.group(2)))] = v
        return
    m = re.search(r"Date\s*:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})\s+.{0,90}Resolution of the Monetary Policy Committee", t)
    if m:   # MPC decision day: RBI's growth and inflation projections (not from the Governor's statement: it also quotes older ones)
        dt = long_date(m.group(1))
        for field, v in rbi_projections(t, fiscal_year(dt)).items():
            found[field][dt] = v
        return
    if re.search(r"Date\s*:\s*[A-Z][a-z]{2} \d{1,2}, \d{4}\s+Governor.s Statement", t):
        got = gnpa_ratio(t)
        if got:
            found["gnpa"][got[0]] = got[1]


def gnpa_ratio(t):
    """(quarter end, gross NPA ratio of banks) from the Governor's statement on MPC day, for example 'GNPA ratio at 1.52 per
    cent in September 2026' or 'GNPA and NNPA ratios at 2.05 per cent and 0.47 per cent respectively in September 2025'.
    The statement gives the ratio of non-bank lenders (NBFCs) too, further down; that one is never used."""
    n = r"(\d+\.\d+) per cent"
    for m in re.finditer(rf"(?:GNPA|gross non-performing assets?)\b(?:(?!\bfrom\b)[^\d.;]){{0,110}}?{n}(?: and [\d.]+ per cent)?,? ?(?:respectively,? ?)?"
                         rf"(?:in|as at end-|at end-|as of|as on) ?({'|'.join(MONTH_NAMES)}) (\d{{4}})", t, re.I):
        if not re.search(r"NBFC|non-bank", t[max(0, m.start() - 400):m.start()]):
            y, mon = int(m[3]), MONTH_NAMES.index(m[2].title()) + 1
            return date(y + mon // 12, mon % 12 + 1, 1) - timedelta(days=1), float(m[1])
    return None


def fiscal_year(d):
    """The Indian financial year of a date, as RBI writes it: 4 December 2026 -> '2026-27'."""
    y = d.year - (d.month < 4)
    return f"{y}-{(y + 1) % 100:02d}"


def rbi_projections(t, fy):
    """RBI's projections for one financial year in the MPC's resolution, for example 'real GDP growth for 2026-27 is projected
    at 7.5 per cent' and 'CPI inflation is projected to be 5.2 per cent for 2026-27'. In February RBI projects the next
    year and quotes the official first estimate for the current one ('real GDP is estimated to grow at 7.4 per cent in
    2025-26'), so that is used. A quarterly figure ('Q3 at 7.5 per cent') or core inflation never matches."""
    n = r"(\(?-?\)?\d+\.\d) per cent"
    verb = (r"(?:is|has been)(?: now)? (?:projected|retained|revised|estimated|placed|maintained|expected)"
            r"(?: (?:up|down|upwards?|downwards?|higher|lower|marginally))*(?: from [\d.]+ per cent[^.;,]{0,60}?)?(?: to)?(?: be)?(?: at| to| as)? ")
    gdp = r"(?:GDP|gross domestic product)\)? growth(?: projection)?"
    cpi = r"(?<!core )(?<!core CPI )inflation(?: projection)?"
    year = rf"(?:for|in|during) (?:the financial year )?{fy}\b"
    ways = {"rbi_gdp_proj": [rf"{gdp} {year} {verb}{n}", rf"{gdp} {verb}{n} {year}", rf"real gross domestic product \(GDP\) growth at {n} (?:year-on-year )?(?:\(y-o-y\) )?{year}",
                             rf"real gross domestic product \(GDP\)(?:, as per [^,.]+,)? is (?:estimated|expected) to grow (?:at|by) {n},? (?:year-on-year )?(?:\(y-o-y\) )?{year}"],
            "rbi_cpi_proj": [rf"{cpi} {year} {verb}{n}", rf"{cpi} {verb}{n} {year}"]}
    out = {}
    for field, patterns in ways.items():
        m = next((m for m in (re.search(p, t, re.I) for p in patterns) if m), None)
        if m:
            out[field] = float(re.sub(r"[()]", "", m.group(1)))
    return out


def fiscal_quarter_end(q, first_year):
    """Q2 of 2026-27 -> 30 Sep 2026; Q4 of 2026-27 -> 31 Mar 2027."""
    return [date(first_year, 6, 30), date(first_year, 9, 30), date(first_year, 12, 31), date(first_year + 1, 3, 31)][q - 1]


FALLING = re.compile(r"\b(?:declin|contract|fell|fall|decreas|shr[aiu]nk|drop|reduc)\w*", re.I)


def corp_sales_growth(t):
    """Year-on-year sales growth of all companies, from the first sentence under 'Sales' in RBI's text, e.g.
    '... sales growth of listed private non-financial companies strengthened further to 21.9 per cent (y-o-y)'.
    'contracted by 5.0 per cent' is a fall (-5.0); 'growth declined to 5.0 per cent' is still +5.0.
    Returns None when the sentence is about one sector only or gives no clear figure."""
    s = re.search(r"Highlights\s*:?\s*Sales\s+(.{0,600})", t)
    m = s and re.search(r"(?:(\w+(?: \w+)?) (by|to|at|of) )?(\(-\) ?|-|–)?(\d+(?:\.\d+)?) per cent", s.group(1))
    if not m:
        return None
    before = s.group(1)[:m.start(4)]
    if not re.search(r"\bsales\b", before, re.I) or re.search(r"manufactur|\bIT\b|information technology|services", before, re.I):
        return None
    v = float(m.group(4))
    if m.group(3) or (m.group(2) == "by" and FALLING.search(m.group(1) or "")):
        v = -v
    return v if -70 <= v <= 150 else None


def wss_m3(t):
    """(date, year-on-year growth of M3) from the table 'Money Stock: Components and Sources' of the weekly release.
    M3 is its first row: 12 numbers, the last one being the growth rate. The rate must agree with the amounts in the
    same row, so if RBI changes the layout the dashboard shows no new figure rather than a wrong one."""
    h = re.search(r"Money Stock\s*:\s*Components and Sources(.{0,700}?)\s1 2 3 4 5 6 7 8 9 10 11 12\s+M\s?3\b[*#^]?\s+(.{0,300})", t)
    if not h:
        return None
    issued = long_date(re.match(r"Date : (\w+ \d+, \d+)", t)[1])
    days = [(MONTHS[m], int(day)) for m, day in re.findall(r"\b([A-Z][a-z]{2})[a-z]*\.?\s?(\d{1,2})\b", h.group(1).split("Amount")[0])
            if m in MONTHS]                      # 'Mar. 31 Dec. 15': the last one is the latest fortnight
    vals = [0.0 if x in "-–−—" else num(re.sub("[–−—]", "-", x)) for x in h.group(2).split()[:12]]
    now, change, growth = vals[1], vals[10], vals[11]
    if abs(change / (now - change) * 100 - growth) > 0.15:
        raise ValueError("M3 growth does not match the amounts in its own row")
    dt = date(issued.year, *days[-1])
    return (dt if dt <= issued else dt.replace(year=dt.year - 1)), growth


_press = {}


def read_rbi_press():
    """Reads the RBI press releases issued since the last run and keeps what the dashboard needs: the daily 'Money Market
    Operations', the 'Weekly Statistical Supplement - Extract', the quarterly 'Performance of Private Corporate Business
    Sector', the MPC's resolution and the Governor's statement. A release that cannot be read is tried again at the next
    runs, for 45 days. Returns ({field: {date: value}}, {field: what went wrong})."""
    found, wrong = {f: {} for fields in RBI_KINDS.values() for f in fields}, {}
    done = STATE.setdefault("rbi_read", {})      # number of each release already read -> its date
    start = date.fromisoformat(STATE.get("rbi_read_to") or (TODAY - timedelta(days=14)).isoformat())
    since = max(start, TODAY - timedelta(days=38)) - timedelta(days=7)   # a week again: RBI sometimes adds older releases later
    listed, complete = rbi_list(since)
    wanted = sorted({(day, n, slug, fields) for day, n, title, slug in listed    # a set: the list can repeat a release
                     for words, fields in RBI_KINDS.items() if re.search(words, title, re.I)})
    newest = {fields: n for day, n, slug, fields in wanted}
    unread, silent, stopped = [], 0, None
    for day, n, slug, fields in wanted:          # oldest first, one at a time
        if str(n) in done:
            continue
        try:
            if silent >= 3:                      # RBI's website stopped answering: leave the rest for the next run
                raise stopped
            issued, t = rbi_item(slug)
            silent = 0
            parse_rbi_press(t, found)
            done[str(n)] = issued.isoformat()
        except Exception as e:   # noqa: BLE001 - keep the others
            if isinstance(e, OSError):
                silent, stopped = silent + 1, e
            unread.append(day)
            if n == newest[fields]:              # an older one is no gap that the card would notice
                wrong.update(dict.fromkeys(fields, e))
            print(f"   ! RBI release not used: {slug[-70:]}: {str(e)[:80]}")
    if complete:
        STATE["rbi_read_to"] = min(unread + [TODAY]).isoformat()
    STATE["rbi_read"] = {n: day for n, day in done.items() if day >= (TODAY - timedelta(days=60)).isoformat()}
    return found, wrong


def fetch_rbi_press(field):
    """One field of the press releases, which are read once per run and shared by nine indicators."""
    if "v" not in _press:
        try:
            _press["v"] = read_rbi_press()
        except Exception as e:   # noqa: BLE001
            _press["v"] = e
    if isinstance(_press["v"], Exception):
        raise _press["v"]
    found, wrong = _press["v"]
    if field in wrong and not found[field]:
        raise wrong[field]
    return found[field]


# ----------------------------------------------------------------- MoSPI data service (industrial production)
MOSPI_IIP = "https://api.mospi.gov.in/api/iip/getIIPMonthly?base_year={}&type=General&limit=200&Format=JSON"


def iip_growth(rows):
    """{month: year-on-year growth} for one base year of the IIP. For the first year of a base MoSPI's
    service gives 'index minus 100', which is not growth over a year earlier. So a month is used only
    when the same month a year earlier is in the same base and the two index numbers confirm the rate."""
    idx = {}
    for r in rows:
        g = str(r.get("growth_rate") or "").strip()
        idx[date(int(r["year"]), MONTH_NAMES.index(r["month"]) + 1, 1)] = (float(r["index"]), float(g) if re.fullmatch(r"-?\d+(\.\d+)?", g) else None)
    out = {}
    for dt, (index, g) in idx.items():
        before = idx.get(dt.replace(year=dt.year - 1))
        if before and g is not None and abs((index / before[0] - 1) * 100 - g) <= 0.2:
            out[dt] = g
    return out


def fetch_mospi_iip():
    """Industrial production growth, official series: base 2011-12 up to Mar 2024, base 2022-23 after that."""
    out = {}
    for base in ("2011-12", "2022-23"):          # the newer base comes last, so it wins where both exist
        out.update(iip_growth(json.loads(http_get(MOSPI_IIP.format(base), timeout=60))["data"]))
    if len(out) < 100:
        raise ValueError(f"only {len(out)} months found")
    return out


# ----------------------------------------------------------------- MoSPI data service (consumer prices)
MOSPI_CPI = ("https://api.mospi.gov.in/api/cpi/getCPIData?base_year=2024&series=Current&state_code=1&sector_code=3"
             "&limit=100&Format=JSON&year={}&month_code={}{}")       # all India, rural and urban combined
# weights of the twelve divisions in the 2024 basket, and of the two fuel parts that RBI leaves out of core
CPI_DIVISIONS = {"01": 36.75, "02": 2.99, "03": 6.38, "04": 17.66, "05": 4.47, "06": 6.10, "07": 8.80, "08": 3.61,
                 "09": 1.52, "10": 3.33, "11": 3.35, "13": 5.04}
CPI_FUELS = {"04.5": 5.36, "07.2.2": 4.85}                           # household fuel; petrol, diesel and CNG
CPI_ROW = {"general": "00", "food": "01.1", "fuel": "04.5"}
_cpi_months = {}                                                     # read once per run, shared by the four cards


def cpi_month(year, month):
    """{code: (index, year-on-year rate or None)} for one month, or {} while MoSPI has not published it.
    '00' is the headline index, '01' to '13' are divisions, '04.5' is a group and '07.2.2' a class."""
    if (year, month) not in _cpi_months:
        out = {}
        for extra in ("", "&division_code=7"):      # first 100 rows: every division and group; then transport for petrol
            for r in json.loads(http_get(MOSPI_CPI.format(year, month, extra), timeout=60)).get("data") or []:
                if (r["state"], r["sector"], int(r["year"]), r["month"]) != ("All India", "Combined", year, MONTH_NAMES[month - 1]):
                    raise ValueError("MoSPI sent rows for another place or month")
                out[r["code"] or "00"] = (float(r["index"]), float(r["inflation"]) if r["inflation"] else None)
        _cpi_months[year, month] = out
    return _cpi_months[year, month]


def cpi_core_index(rows):
    """RBI's core basket: everything except food and beverages, household fuel, and petrol, diesel and CNG.
    The weights must rebuild the published headline index, so if MoSPI ever changes the basket this stops
    with an error rather than show a wrong figure."""
    if abs(sum(w * rows[c][0] for c, w in CPI_DIVISIONS.items()) / 100 - rows["00"][0]) > 0.03:
        raise ValueError("CPI weights no longer rebuild the headline index")
    part = {c: w for c, w in CPI_DIVISIONS.items() if c != "01"}
    part.update({c: -w for c, w in CPI_FUELS.items()})
    return sum(w * rows[c][0] for c, w in part.items()) / sum(part.values())


def fetch_mospi_cpi(which):
    """Inflation of the last three months (MoSPI corrects the newest one a month later). Headline, food and
    fuel are MoSPI's own rates and must agree with its index numbers. MoSPI does not publish core: it is
    worked out here with RBI's definition, to one decimal like RBI's own figure."""
    out, y, m = {}, TODAY.year, TODAY.month
    for _ in range(3):
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        now = cpi_month(y, m)
        if not now:
            continue                                # not published yet
        ago = cpi_month(y - 1, m)
        if which == "core":
            out[date(y, m, 1)] = round((cpi_core_index(now) / cpi_core_index(ago) - 1) * 100, 1)
            continue
        index, rate = now[CPI_ROW[which]]
        if rate is None or abs((index / ago[CPI_ROW[which]][0] - 1) * 100 - rate) > 0.05:
            raise ValueError(f"{which} inflation for {y}-{m:02d} does not match its index")
        out[date(y, m, 1)] = rate
    if not out:
        raise ValueError("no recent month found")
    return out


# ----------------------------------------------------------------- MoSPI data service (national accounts)
MOSPI_GDP = ("https://api.mospi.gov.in/api/nas/getNASData?base_year={}&series=Current&frequency_code=2"
             "&indicator_code={}&limit=100&Format=JSON")             # 5 = GDP in rupees, 22 = its growth rate


def fetch_mospi_gdp():
    """Real GDP growth by quarter: base 2011-12 up to March 2023, base 2022-23 after that. Worked out from GDP at
    constant prices, always within one base, and checked against MoSPI's own rate (which it cuts to one decimal).
    The service stopped giving the old base on 31 Dec 2026. Those quarters are final and stay in the saved file, so
    only the new base has to answer."""
    out = {}
    for base in ("2011-12", "2022-23"):          # the newer base comes last, so it wins where both exist
        level, rate = ({fiscal_quarter_end(int(r["quarter"][1]), int(r["year"][:4])): float(r["constant_price"])
                        for r in json.loads(http_get(MOSPI_GDP.format(base, code), timeout=60))["data"] if r["constant_price"]}
                       for code in (5, 22))
        for dt, v in level.items():
            ago = level.get(dt.replace(year=dt.year - 1))
            if ago:
                g = (v / ago - 1) * 100
                if dt in rate and abs(g - rate[dt]) > 0.11:
                    raise ValueError(f"GDP growth for {dt} does not match its rupee figures")
                out[dt] = round(g, 1)
    if len(level) < 18 or max(level) not in out:             # the new base, read last: 18 quarters up to Sep 2026
        raise ValueError(f"only {len(level)} quarters found in the new series")
    return out


# ----------------------------------------------------------------- PIB press releases (trade, GDP, kharif sowing, monsoon)
PIB_LIST = "https://www.pib.gov.in/allRel.aspx?reg=3&lang=1"        # 'All Press Release': ministry, day, month, year
PIB_PAGE = "https://www.pib.gov.in/PressReleasePage.aspx?PRID={}"
PIB_FIELD = "ctl00$ContentPlaceHolder1$ddl"
PIB_COMMERCE, PIB_STATISTICS, PIB_AGRICULTURE, PIB_EARTH_SCIENCES = "16", "55", "27", "67"     # the ministries in that list


def pib_form(page):
    """What the page's form would send: its hidden fields and the option chosen in each list."""
    f = {n: html.unescape(v) for n, v in re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
    for name, options in re.findall(r'<select name="([^"]+)".*?>(.*?)</select>', page, re.S):
        chosen = (re.search(r'<option selected="selected" value="([^"]*)"', options)
                  or re.search(r'<option value="([^"]*)"', options))
        f[name] = chosen.group(1)
    return f


def pib_releases(ministry, months):
    """{release number: title} of one ministry's press releases in the given (year, month) pairs."""
    page, found = http_get(PIB_LIST, timeout=60), {}

    def choose(field, value):
        nonlocal page
        f = pib_form(page)
        if f[PIB_FIELD + field] != value:
            f.update({PIB_FIELD + field: value, "__EVENTTARGET": PIB_FIELD + field, "__EVENTARGUMENT": ""})
            page = http_get(PIB_LIST, timeout=60, data=urllib.parse.urlencode(f).encode(),
                            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": PIB_LIST})
            if pib_form(page)[PIB_FIELD + field] != value:
                raise ValueError("PIB's list of releases did not accept the filter")

    choose("Ministry", ministry)
    choose("day", "0")                              # 0 = all days
    for y, m in months:
        choose("Year", str(y))
        choose("Month", str(m))
        for prid, title in re.findall(r"PRID=(\d+)[^>]*>(.*?)</a>", page, re.S):
            found[int(prid)] = page_text(title).strip()
    if not found:
        raise ValueError("PIB's list of releases came back empty")
    return found


def read_pib(key, ministry, wanted, read, due):
    """{date: value} from a ministry's new releases of this month and last month. Every release whose title matches
    `wanted` is opened once; read(text) returns (date, value), or None if it finds no figure (a value of None means:
    understood, but not worth a point). A title that matches `due` must hold a figure: if the newest of these cannot be
    read, this fails, and after 10 days the card asks for the figure by hand."""
    out, unread, seen, last = {}, None, STATE.get(key, 0), TODAY.replace(day=1) - timedelta(days=1)
    listed = pib_releases(ministry, [(TODAY.year, TODAY.month), (last.year, last.month)])
    for prid in sorted(listed):
        if prid <= STATE.get(key, 0) or not re.search(wanted, listed[prid], re.I):
            continue
        t = page_text(http_get(PIB_PAGE.format(prid), timeout=60))
        try:
            got = read(t)
        except ValueError:                          # figures that do not add up count as unreadable
            got = None
        if got:
            out[got[0]], unread, seen = got[1], None, prid
        elif re.search(due, listed[prid], re.I):
            unread = prid
        elif not unread:
            seen = prid
    if unread and not out:
        raise ValueError(f"PIB release {unread} could not be read")
    STATE[key] = seen                               # only now, so nothing is lost if the site fails halfway
    return {dt: v for dt, v in out.items() if v is not None}


def trade_deficit(t):
    """(month, goods imports minus goods exports in US$ billion) from the ministry's monthly trade release;
    None for any other release. The sentences and the release's own table must give the same two numbers."""
    got = [re.search(rf"Merchandise {w} during ({'|'.join(MONTH_NAMES)}) (\d{{4}})\*? were US\$ ?([\d.]+) Billion", t, re.I)
           for w in ("exports", "imports")]
    if not all(got):
        return None
    (mon, year, x), (mon2, year2, m) = (g.groups() for g in got)
    table = re.search(r"Merchandise\*? Exports ([\d.]+) [\d.]+ Imports ([\d.]+) ", t)
    if (mon, year) != (mon2, year2) or not table or table.groups() != (x, m):
        raise ValueError("trade figures in the text and the table do not agree")
    return date(int(year), MONTH_NAMES.index(mon.title()) + 1, 1), round(float(m) - float(x), 2)


def fetch_pib_trade():
    """Merchandise trade deficit from the Commerce Ministry's release around the 15th."""
    monthly = r"exports? \(merchandise (?:&|and) services\)"
    return read_pib("pib_trade", PIB_COMMERCE, monthly, trade_deficit, monthly)


def gdp_growth(t):
    """(quarter end, real GDP growth) from MoSPI's quarterly release: 'GDP at Constant Prices in Q2 of FY 2026-27 is
    estimated at Rs 81.39 lakh crore, against Rs 75.41 lakh crore in ..., showing a growth rate of 7.9%'. None for
    any other release. The rate must follow from the two rupee figures."""
    amount, quarter = r"(?:₹|`|Rs\.?) ?([\d.]+) ?lakh ?crore", r"Q ?([1-4]),? ?(?:of )?(?:FY )?(\d{4}-\d{2})"
    m = re.search(rf"GDP\)? at constant (?:\([\d-]+\) ?)?prices in {quarter} is estimated (?:at|to attain a level of) {amount} ?,? (?:as )?against {amount} "
                  rf"in {quarter} ?,? (?:showing|registering|recording) an? (?:growth|contraction|decline) (?:rate )?of -?([\d.]+) ?(?:%|per ?cent)", t, re.I)
    if not m:
        return None
    q, year, now, ago, _, _, rate = m.groups()
    g = (float(now) / float(ago) - 1) * 100
    if abs(abs(g) - float(rate)) > 0.11:
        raise ValueError("GDP growth in the release does not match its rupee figures")
    return fiscal_quarter_end(int(q), int(year[:4])), float(rate) if g > 0 else -float(rate)


def fetch_pib_gdp():
    """Real GDP growth on release day, from MoSPI's press release (end of February, May, August and November)."""
    return read_pib("pib_gdp", PIB_STATISTICS, r"(?=.*(?:gross domestic product|\bGDP\b|national income))(?=.*\bestimates?\b)", gdp_growth,
                    r"^(?!corrigendum).*estimates? of (?:gross domestic product|GDP) for (?:the \w+ quarter|Q ?[1-4])")


def pib_date(t):
    """The day a press release was issued."""
    d, m, y = re.search(r"Posted On: (\d{1,2}) ([A-Z]{3}) (\d{4})", t).groups()
    return date(int(y), MONTHS[m.title()], int(d))


def report_date(t):
    """The 'as on' date of a weekly report (2026-08-28, 14.08.2026 or 4 September 2026); the day it was issued if there
    is none, or if it lies more than two weeks before the issue."""
    issued = pib_date(t)
    for on in re.findall(r"as on (\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4}|\d{1,2} ?(?:st|nd|rd|th)? [A-Z][a-z]+,? \d{4})", t):
        for form in ("%Y-%m-%d", "%d.%m.%Y", "%d %B %Y"):
            try:
                d = datetime.strptime(re.sub(r"(?<=\d) ?(?:st|nd|rd|th)\b|,", "", on), form).date()
            except ValueError:
                continue
            if 0 <= (issued - d).days <= 14:
                return d
    return issued


def kharif_change(t):
    """(report date, % change on last year) from the Agriculture Ministry's weekly kharif report. Its last row, for example
    'Total 1104.46 1086.31 1104.00 -17.69', gives the normal area, this year, last year and the difference in lakh hectares.
    Some weeks have more columns, so this year and last year are the two neighbours whose difference comes right after them.
    Until last year's area reaches 300 lakh hectares (early July) the change means little and gives no point."""
    for row in re.findall(r"\bTotal ((?:-?\d+\.\d+ ){3,9})", t) if re.search("kharif", t, re.I) else ():
        v = [float(x) for x in row.split()]
        for now, ago, diff in zip(v, v[1:], v[2:]):
            if min(now, ago) > 20 and abs(now - ago - diff) < 0.03:
                return report_date(t), round((now / ago - 1) * 100, 1) if ago >= 300 else None
    return None


def fetch_pib_kharif():
    """Kharif sowing compared with last year, from the ministry's weekly report (July to early October)."""
    if not 7 <= TODAY.month <= 10:
        return {}
    return read_pib("pib_kharif", PIB_AGRICULTURE, r"^(?!.*\b(?:summer|rabi)\b).*(?:\bsow(?:n|ing)\b|area coverage)", kharif_change,
                    r"^(?!.*\b(?:summer|rabi)\b)(?=.*kharif).*(?:\bsow(?:n|ing)\b|area coverage)")


def monsoon_forecast(t):
    """(issue date, June-September rain as % of the long period average) from IMD's forecast for the whole country:
    '... for the country as a whole is likely to be 90% of the Long Period Average (LPA) with a model error of 4%'.
    A sentence that names the country wins over one that does not; if two different figures still fit, none is used."""
    found = [(int(m[1]), "country" in t[max(0, m.start() - 110):m.start()].lower()) for m in re.finditer(
        r"\b(\d{2,3}) ?(?:%|per ?cent) of (?:the )?(?:long[ -]?period average|LPA)(?: ?\(LPA\))?,? with an? (?:model )?error", t, re.I)]
    got = {x for x, country in found if country} or {x for x, _ in found}
    if len(got) > 1:
        raise ValueError("more than one seasonal figure in the forecast")
    return (pib_date(t), float(got.pop())) if got else None


def fetch_pib_monsoon():
    """IMD's monsoon forecast: the first one in mid-April and the update at the end of May."""
    if not 4 <= TODAY.month <= 6:
        return {}
    return read_pib("pib_monsoon", PIB_EARTH_SCIENCES, r"monsoon|long range forecast", monsoon_forecast, r"long range forecast.*season")


IESH_TABLE = (r"Household Inflation Expectations\W+Current Perception, Three Months and One Year Ahead Expectations Current Perception "
              r"Three Months ahead Expectation One Year ahead Expectation (?:Mean Median ){3}(?:Estimate SE ){6}(.+?) Note")


def iesh_table(t):
    """{survey month: median inflation expected one year ahead} from Table 3 of RBI's household survey: one row per round,
    'Nov-26' and 12 numbers (mean and median, each with its error, for now, three months and one year ahead)."""
    m = re.search(IESH_TABLE, t)
    rows = re.findall(r"([A-Z][a-z]{2})-(\d{2})((?: \d+\.\d+){12})(?= |$)", m[1]) if m else []
    out = {date(2000 + int(yy), MONTHS[mon], 1): float(nums.split()[10]) for mon, yy, nums in rows}
    if len(out) < 3:
        raise ValueError("the household survey's Table 3 has a new layout")
    return out


def fetch_rbi_iesh():
    """Household inflation expectations: the last few rounds, from the page of the newest survey. None when nothing is new."""
    newest = rbi_json("listing/items?page=1&per_page=10&sort=newest&content_type=publications&series=40464&lang=en",
                      "publications/inflation-expectations-survey-households-bi-monthly")["items"][0]["slug"]
    if newest == STATE.get("iesh_read"):
        return None
    pts = iesh_table(rbi_item(newest)[1])
    STATE["iesh_read"] = newest
    return pts


# ----------------------------------------------------------------- NSDL (FPI flows)
NSDL_URL = "https://www.fpi.nsdl.co.in/web/Reports/Yearwise.aspx?RptType=6"
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]


def fetch_nsdl_fpi():
    """Net FPI investment per month, all segments, from NSDL's calendar-year report in US$ million
    (shown here in US$ billion). The month still running (marked ** by NSDL) is left out."""
    page = http_get(NSDL_URL, timeout=60, headers={"Referer": NSDL_URL})
    form = dict(re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page))
    out = {}
    for y in ([TODAY.year - 1] if TODAY.month <= 2 else []) + [TODAY.year]:
        form.update({"__EVENTTARGET": "", "__EVENTARGUMENT": "", "ddl": str(y), "hdnCurr": "USD"})
        t = page_text(http_get(NSDL_URL, timeout=60, data=urllib.parse.urlencode(form).encode(),
                               headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": NSDL_URL}))
        if f"Calendar Year - {y}" not in t or "USD Million" not in t:
            raise ValueError(f"NSDL page for {y} not in the expected form")
        for name, star, nums in re.findall(r"\b(" + "|".join(MONTH_NAMES) + r")\s*(\*\*)?\s+((?:-?[\d,]+(?:\.\d+)?\s+){4,})", t):
            mo = MONTH_NAMES.index(name) + 1
            if star or (y, mo) >= (TODAY.year, TODAY.month):
                continue
            out[date(y, mo, 1)] = num(nums.split()[-1]) / 1000
    if not out and TODAY.month > 1:
        raise ValueError("no months found")
    return out


# ----------------------------------------------------------------- CWC reservoir bulletin
CWC_PDF = "https://rsms.cwc.gov.in/admin/storage/bulletins/bulletin-{:%d-%m-%Y}-{}.pdf"
CWC_AVL = (r"live\s+storage\s+available\s+in\s+these\s+reservoirs\s+(?:is|was)\s+([\d.]+)\s*BCM,?\s*"
           r"which\s+is\s+(?:about\s+)?([\d.]+)\s*%")
CWC_CAP = r"total live storage capacity of (?:these |the )?(?:\d+ )?(?:important )?reservoirs\s+is\s+([\d.]+)\s*BCM"


def cwc_storage(pdf):
    """All-India live storage as % of live capacity, from the bulletin's summary paragraph."""
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError("the pypdf package is needed to read the bulletin (pip install pypdf)") from e
    r, text = PdfReader(io.BytesIO(pdf)), ""
    for i in range(min(5, len(r.pages))):
        text = re.sub(r"\s+", " ", text + " " + (r.pages[i].extract_text() or ""))
        a = re.search(CWC_AVL, text, re.I)
        if a:
            c = re.search(CWC_CAP, text, re.I)
            return round(float(a.group(1)) / float(c.group(1)) * 100, 1) if c else float(a.group(2))
    raise ValueError("storage figure not found")


def fetch_cwc():
    """CWC publishes one bulletin a week (Thursdays) named by date plus a serial number that rises
    by 0-3 a week, so the script tries the likely names after the last bulletin it found."""
    last = STATE.get("cwc_last", {"date": "2026-12-24", "nn": 136})
    ld, nn = date.fromisoformat(last["date"]), last["nn"]
    out, tries, day = {}, 0, ld + timedelta(days=6)
    try:
        while day <= TODAY and tries < 100:
            for k in [nn + 1, nn + 2, nn, nn + 3] + list(range(nn + 4, nn + 11)):
                tries += 1
                try:
                    pdf = http_bytes(CWC_PDF.format(day, k), timeout=120)
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        continue
                    raise
                if pdf[:5] != b"%PDF-":
                    continue
                try:
                    out[day] = cwc_storage(pdf)
                except ValueError as e:   # a bulletin we cannot read: note it and move on to the next week
                    print(f"   ! CWC bulletin {day} unreadable: {e}")
                ld, nn = day, k
                STATE["cwc_last"] = {"date": day.isoformat(), "nn": k}
                break
            day = ld + timedelta(days=6) if ld == day else day + timedelta(days=1)
    except Exception:   # noqa: BLE001 - keep bulletins already read this run
        if not out:
            raise
    return out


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
    if kind == "rbi_press":
        return fetch_rbi_press(src[1])
    if kind == "rbi_iesh":
        return fetch_rbi_iesh()
    if kind == "rbi_wss":
        return fetch_rbi_press("m3")
    if kind == "mospi":
        return fetch_mospi_iip()
    if kind == "mospi_cpi":
        return fetch_mospi_cpi(src[1])
    if kind == "mospi_gdp":
        return fetch_mospi_gdp()
    if kind == "pib":
        return fetch_pib_trade()
    if kind == "pib_gdp":
        return fetch_pib_gdp()
    if kind == "pib_kharif":
        return fetch_pib_kharif()
    if kind == "pib_monsoon":
        return fetch_pib_monsoon()
    if kind == "nsdl_fpi":
        return fetch_nsdl_fpi()
    if kind == "cwc":
        return fetch_cwc()
    raise ValueError(f"unknown source {kind}")


# sources that return only the newest figures, or not always the oldest: their cache keeps the history
ACCUMULATE = {"rbi_home", "rbi_press", "rbi_wss", "rbi_iesh", "mospi_cpi", "mospi_gdp", "pib", "pib_gdp", "pib_kharif", "pib_monsoon", "nsdl_fpi", "cwc"}


def cache_file(ind, src):
    return os.path.join(AUTO, f"{ind['id']}__{src[0]}_{re.sub(r'[^A-Za-z0-9]', '', src[1])}.csv")


# ----------------------------------------------------------------- build series
def collect(ind, log):
    """Merge automatic sources (in priority order) and manual entries."""
    merged, notes, origin = {}, {}, {}
    for src in reversed(ind["auto"]):           # lowest priority first, later ones overwrite
        tag = f"{src[0]}:{src[1]}"
        cache_path = cache_file(ind, src)
        cached = read_cache(cache_path)
        status = "cached"
        if not OFFLINE and not SHEET_ONLY:
            try:
                fresh = run_source(ind, src)
                if fresh is None:
                    status = "no new release"
                else:
                    fresh = {dt: round(v, 6) for dt, v in fresh.items()}   # as saved, so a rebuild from saved data gives the same page
                    if src[0] in ACCUMULATE:
                        cached.update(fresh)         # newest figures only: build history up over time
                    else:
                        cached = fresh               # full-history sources: replace (also drops revised points)
                    write_cache(cache_path, cached)
                    status = f"ok ({len(fresh)} pts)"
                if src[0] in ind["hand_if_blocked"]:
                    STATE["ok_" + src[0]] = TODAY.isoformat()
            except Exception as e:                   # noqa: BLE001 - any failure just falls back to cache
                status = f"failed: {str(e)[:90]}"
        log.append(f"{ind['id']:<14} {tag:<28} {status}; cache {len(cached)} pts")
        for dt, v in cached.items():
            if src[0] == "fred" and ind["fred_until"] and dt.isoformat() > ind["fred_until"]:
                continue                             # FRED only fills the years before the official series begins
            merged[dt] = v
            origin[dt] = src[0]
            if ind["note_year"]:
                notes[dt.isoformat()] = f"RBI MPC statement (FY{fiscal_year(dt)})"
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


def sheet_rows():
    """The rows of your Google Sheet's Entry tab, through its web app; None if it is not set up. Raises on a problem."""
    url = ""
    try:
        with open(os.path.join(ROOT, "assets", "config.js"), encoding="utf-8") as f:
            m = re.search(r"sheetWebApp\s*:\s*\"([^\"]*)\"", f.read())
            url = m.group(1).strip() if m else ""
    except OSError:
        pass
    pw = os.environ.get("SHEET_PASSCODE", "").strip()
    if not (url and pw) or OFFLINE:
        return None
    req = urllib.request.Request(url, data=json.dumps({"action": "entries", "passcode": pw}).encode(),
                                 headers={"Content-Type": "text/plain;charset=utf-8", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        j = json.loads(r.read().decode("utf-8"))
    if not j.get("ok"):
        raise ValueError(j.get("error", "web app said no"))
    return j.get("rows", [])


def sheet_text(rows):
    """The rows as they are saved in data/auto/sheet_entries.csv."""
    f = io.StringIO(newline="")
    w = csv.writer(f)
    w.writerow(["date", "indicator", "value", "note"])
    w.writerows(rows)
    return f.getvalue()


def saved_sheet():
    """The rows of the last saved copy, or None if there is none yet."""
    if not os.path.exists(SHEET_CACHE):
        return None
    with open(SHEET_CACHE, encoding="utf-8", newline="") as f:
        return list(csv.reader(f))[1:]


def load_sheet_entries(log):
    """Reads the Entry tab of your Google Sheet through its web app (needs SHEET_PASSCODE).
    On any problem the last good copy (data/auto/sheet_entries.csv) is used, so values never vanish."""
    rows, status = None, "not set up (no web app URL / SHEET_PASSCODE secret)"
    try:
        rows = sheet_rows()
        if rows is not None:
            os.makedirs(AUTO, exist_ok=True)
            with open(SHEET_CACHE, "w", encoding="utf-8", newline="") as f:
                f.write(sheet_text(rows))
            status = f"ok ({len(rows)} rows)"
    except Exception as e:   # noqa: BLE001
        status = f"failed: {str(e)[:90]}"
    if rows is None and os.path.exists(SHEET_CACHE):
        rows = saved_sheet()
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
    if (TODAY - last_dt).days > (ind["stale_days"] or STALE_DAYS.get(ind["freq"], 9999)) and not ind["forecast_years"]:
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


# ----------------------------------------------------------------- GitHub's hourly check
def check():
    """Decides what this hourly run has to do, without building anything:
    'full'  = the last full fetch is more than five hours old, 'sheet' = the Google Sheet has changed, 'no' = nothing."""
    now = datetime.now(timezone.utc)
    try:
        age = now - datetime.fromisoformat(load_state()["full_run"])
    except (KeyError, ValueError, TypeError):
        age = None                                   # never recorded: fetch everything now
    if age is None or age >= FULL_EVERY or age < timedelta(0):
        need, why = "full", "the last full update was " + (f"{age.total_seconds() / 3600:.1f} hours ago" if age else "not recorded")
    else:
        try:
            rows = sheet_rows()
            if rows is None:
                need, why = "no", "the Google Sheet is not set up here (SHEET_PASSCODE secret missing)"
            elif list(csv.reader(io.StringIO(sheet_text(rows), newline="")))[1:] != (saved_sheet() or []):
                need, why = "sheet", f"the Google Sheet has changed ({len(rows)} rows now)"
            else:
                need, why = "no", f"the Google Sheet has not changed ({len(rows)} rows)"
        except Exception as e:                       # noqa: BLE001 - try again at the next check
            need, why = "no", f"the Google Sheet did not answer: {' '.join(str(e).split())[:90]}"
        why += f"; last full update {age.total_seconds() / 3600:.1f} hours ago"
    say = {"full": "Full update", "sheet": "Adding your typed values", "no": "Nothing to do"}[need]
    print(f"::notice title={say}::{why}")            # shown on the run's page on GitHub
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"need={need}\n")
    return need


# ----------------------------------------------------------------- main
def main():
    ensure_manual_templates()
    log, raw, extra = [], {}, {}
    STATE.update(load_state())
    load_sheet_entries(log)
    for ind in INDICATORS:
        if ind["derived"]:
            continue
        raw[ind["id"]], notes, origin = collect(ind, log)
        extra[ind["id"]] = (notes, origin)
        if ind["hand_if_missed"]:                # the last event has passed and brought no figure (e.g. RBI changed its wording)
            past = calendar_rules.dates_for(ind["hand_if_missed"], TODAY - timedelta(days=120), TODAY - timedelta(days=1))
            if past and not any(dt >= past[-1] for dt in raw[ind["id"]]):
                ind["by_hand"] = True
                log.append(f"{ind['id']:<14} {past[-1]} brought no figure: card asks for manual entry")
        src = ind["hand_if_blocked"]             # no automatic source of this card has answered for 10 days: ask for it by hand
        if src and all((TODAY - date.fromisoformat(STATE.setdefault("ok_" + s, TODAY.isoformat()))).days > 10 for s in src):
            ind["by_hand"] = True
            log.append(f"{ind['id']:<14} {'/'.join(src):<28} no answer for 10 days: card asks for manual entry")
    if not OFFLINE and not SHEET_ONLY:
        STATE["full_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_state(STATE)   # saved after every cache is written, so no release is skipped
    for ind in INDICATORS:
        if ind["derived"]:
            raw[ind["id"]] = derive(ind["derived"], raw)
            extra[ind["id"]] = ({}, {})

    out = []
    for ind in INDICATORS:
        pts, info = analyse(ind, raw[ind["id"]])
        if ind["hand_if_stale"] and info.get("stale"):      # its source works but has not given a new figure for too long
            ind["by_hand"] = True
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
    keep = ("id", "no", "name", "group", "unit", "dp", "freq", "up", "source_name", "source_url", "manual", "by_hand", "derived",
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
    if SHEET_ONLY:          # keep the last full run's log and add to it what came from the Sheet
        log = [ln for ln in log if ln.startswith("sheet ")]
    with open(os.path.join(DATA, "fetch_log.txt"), "a" if SHEET_ONLY else "w", encoding="utf-8") as f:
        f.write(("\n" if SHEET_ONLY else "") + f"Run {payload['generated']}{' (offline)' if OFFLINE else ' (typed values only)' if SHEET_ONLY else ''}\n"
                + "\n".join(log) + "\n")
    print("\n".join(log))
    have = sum(1 for i in out if i["n"])
    print(f"\nBuilt data/dashboard.js - {have}/{len(out)} indicators have data.")


if __name__ == "__main__":
    check() if "--check" in sys.argv else main()
