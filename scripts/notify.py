"""
Email alerts for the MPC dashboard. Runs after update.py (GitHub Actions does this automatically).

Sends one email per event:
  * Release-day reminder   - on the day a release is expected (from calendar_rules.py),
                             with what to add and direct links to the source and to the CSV file.
  * Policy change          - repo rate / CRR / SLR changed (read from the RBI website).
  * New automatic data     - a new monthly/quarterly/annual figure arrived from FRED / World Bank etc.
  * Status change          - a daily market indicator (Brent, rupee, US yields ...) moved
                             between Good / Watch / Bad.
  * Weekly check (Mondays) - indicators whose latest figure is older than it should be:
                             ones you add by hand, and automatic ones whose source has stopped.

Settings come from GitHub Secrets (environment variables):
  GMAIL_ADDRESS       the Gmail account that sends the alerts
  GMAIL_APP_PASSWORD  a Gmail "app password" for that account (not your normal password)
  ALERT_TO            where alerts go (optional - defaults to GMAIL_ADDRESS)

Options:
  --test            send one test email and stop
  --preview DIR     write the emails as .html files into DIR instead of sending them
"""
import json
import os
import re
import smtplib
import ssl
import sys
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calendar_rules  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
STATE_FILE = os.path.join(DATA, "notify_state.json")
IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime.now(IST)
TODAY = NOW.date()

REPO = os.environ.get("GITHUB_REPOSITORY", "")          # "owner/name", set by GitHub Actions
OWNER, _, NAME = REPO.partition("/")
DASH = f"https://{OWNER}.github.io/{NAME}/" if REPO else ""
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
TYPED = (None, "manual", "sheet", "seed")                 # values you typed in yourself: no "new data" email


def _sheet_on():
    try:
        with open(os.path.join(ROOT, "assets", "config.js"), encoding="utf-8") as f:
            return bool(re.search(r'sheetWebApp\s*:\s*"https?://', f.read()))
    except OSError:
        return False


SHEET_ON = _sheet_on()


def add_url(ind):
    """Where to add a new value: the dashboard's Add value form (Google Sheet) or else the CSV file on GitHub."""
    if not ind.get("manual") or ind.get("derived"):
        return None
    if SHEET_ON and DASH:
        return f"{DASH}#{ind['id']}/add"
    return f"https://github.com/{REPO}/edit/main/data/manual/{ind['id']}.csv" if REPO else None


ICON ={"good": "✅ Good", "watch": "⚠️ Watch", "bad": "❌ Bad", "info": "ℹ️ Info", "nodata": "○ No data"}
LEAN = {"hike": "Hike", "hold": "Hold", "cut": "Cut"}


# ------------------------------------------------------------------ formatting
def fmt_date(iso, freq):
    if not iso:
        return "-"
    d = date.fromisoformat(iso)
    if freq == "A":
        return str(d.year)
    if freq == "M":
        return f"{MONTHS[d.month - 1]} {d.year}"
    if freq == "Q":
        return f"{MONTHS[(d.month - 3) % 12]}-{MONTHS[d.month - 1]} {d.year}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_val(ind, v):
    if v is None:
        return "-"
    unit = ind["unit"]
    s = f"{v:,.{ind['dp']}f}"
    return s + (unit if unit.startswith(" ") or not unit else unit)


# ------------------------------------------------------------------ email design (inline styles + tables: Gmail/Outlook safe)
FONT = "font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif"
BADGE = {"good": ("#e6f6ea", "#0a6b1c", "✔ Good"), "watch": ("#fff4d6", "#8a5a00", "▲ Watch"),
         "bad": ("#fde8e8", "#b42324", "✖ Bad"), "info": ("#eef1f5", "#4a5568", "● Info"),
         "nodata": ("#eef1f5", "#4a5568", "○ No data yet")}
KIND = {"reminder": ("#1b64be", "RELEASE DAY"), "policy": ("#5b3fd1", "POLICY CHANGE"),
        "newdata": ("#00796b", "NEW DATA"), "status": ("#c2410c", "STATUS CHANGE"),
        "welcome": ("#0a6b1c", "ALERTS ACTIVE"), "test": ("#1b64be", "TEST EMAIL"),
        "countdown": ("#5b3fd1", "MPC COUNTDOWN"), "fedcountdown": ("#1e3a8a", "FED COUNTDOWN"),
        "overdue": ("#8a5a00", "WEEKLY CHECK")}


def badge(st):
    bg, fg, label = BADGE.get(st or "nodata", BADGE["nodata"])
    return (f"<span style='display:inline-block;background:{bg};color:{fg};font-weight:700;font-size:13px;"
            f"padding:4px 10px;border-radius:999px;white-space:nowrap'>{label}</span>")


def button(href, label, primary=False):
    bg, fg, bd = ("#1b64be", "#ffffff", "#1b64be") if primary else ("#ffffff", "#1b64be", "#c9d7ee")
    return (f"<a href='{escape(href)}' style='display:inline-block;background:{bg};color:{fg};border:1px solid {bd};"
            f"padding:9px 16px;border-radius:8px;text-decoration:none;font-weight:600;font-size:14px;margin:4px 6px 4px 0'>{label}</a>")


def buttons(ind):
    out = []
    if DASH:
        out.append(button(f"{DASH}#{ind['id']}", "Open on dashboard", True))
    out.append(button(ind["source_url"], "Original source ↗"))
    if add_url(ind):
        out.append(button(add_url(ind), "Add a value ✎"))
    return "".join(out)


def delta(ind):
    if ind.get("prev") is None or ind.get("last") is None:
        return ""
    diff = ind["last"] - ind["prev"]
    if abs(diff) < 1e-12:
        return "<span style='color:#666;font-size:14px'>■ No change</span>"
    unit = "pp" if ind["unit"].strip() == "%" else ind["unit"].strip()
    good = (diff > 0) == (ind["up"] == "good")
    color = "#666666" if ind["up"] == "depends" else ("#0a6b1c" if good else "#b42324")
    arrow = "▲" if diff > 0 else "▼"
    return (f"<span style='color:{color};font-weight:700;font-size:14px'>{arrow} {abs(diff):,.{ind['dp']}f} {escape(unit)}</span>"
            f"<span style='color:#666;font-size:13px'> vs {fmt_date(ind.get('prev_date'), ind['freq'])}</span>")


def spark(ind):
    """Mini bar chart of the last 12 readings, built from table cells (works in every mail client)."""
    s = ind.get("series") or []
    if ind["freq"] in ("D", "W") and len(s) > 12:
        recent = [p for p in s if p[0] >= (date.fromisoformat(s[-1][0]) - timedelta(days=365)).isoformat()]
        step = max(1, len(recent) // 12)
        s = recent[::-1][::step][:12][::-1]
    else:
        s = s[-12:]
    if len(s) < 2:
        return ""
    vals = [p[1] for p in s]
    lo, hi = min(vals), max(vals)
    cells = ""
    for k, v in enumerate(vals):
        h = 10 + int(round((v - lo) / (hi - lo) * 50)) if hi > lo else 35
        col = "#1b64be" if k == len(vals) - 1 else "#a9c8ef"
        cells += (f"<td valign='bottom' style='padding:0 2px'><div title='{fmt_val(ind, v)}' "
                  f"style='width:22px;height:{h}px;background:{col};border-radius:3px 3px 0 0;font-size:0;line-height:0'>&nbsp;</div></td>")
    return (f"<table role='presentation' cellpadding='0' cellspacing='0' style='margin:14px 0 2px'><tr style='height:62px'>{cells}</tr></table>"
            f"<div style='font-size:12px;color:#777'>Last {len(vals)} readings · {fmt_date(s[0][0], ind['freq'])} → "
            f"{fmt_date(s[-1][0], ind['freq'])} · low {fmt_val(ind, lo)}, high {fmt_val(ind, hi)}</div>")


def ind_block(ind, headline=None):
    """Full 'hero' card for one indicator."""
    has = ind.get("last") is not None
    big = (f"<div style='font-size:36px;font-weight:800;letter-spacing:-.5px;line-height:1.1'>{fmt_val(ind, ind['last'])}</div>"
           f"<div style='font-size:13px;color:#666;margin-top:2px'>{'Projection for ' if ind.get('forecast_from') else ''}"
           f"{fmt_date(ind.get('last_date'), ind['freq'])}</div>") if has else \
          "<div style='font-size:18px;font-weight:600;color:#666'>No value yet - add the first one below</div>"
    up = {"good": ("▲ A rise is GOOD", "#0a6b1c"), "bad": ("▲ A rise is BAD", "#b42324"),
          "depends": ("▲ Good or bad depends on context", "#4a5568")}[ind["up"]]
    lean = (f"<div style='margin-top:8px;font-size:13px;color:#444'>Textbook MPC lean: <b>{LEAN[ind['signal']]}</b></div>"
            if ind.get("signal") in LEAN else "")
    stats = []
    for label, v, dt in (("Previous", ind.get("prev"), ind.get("prev_date")), ("1 year ago", ind.get("y1"), ind.get("y1_date")),
                         ("10-yr avg", ind.get("avg10"), None)):
        if v is not None:
            stats.append(f"<td style='padding:8px 10px;background:#f6f7f9;border-radius:6px;width:33%'>"
                         f"<div style='font-size:11px;color:#777;text-transform:uppercase;letter-spacing:.4px'>{label}</div>"
                         f"<div style='font-size:15px;font-weight:700'>{fmt_val(ind, v)}</div>"
                         f"<div style='font-size:11px;color:#888'>{fmt_date(dt, ind['freq']) if dt else '&nbsp;'}</div></td>")
    stats_html = ("<table role='presentation' cellpadding='0' cellspacing='6' style='width:100%;margin:10px -6px 0'><tr>"
                  + "".join(stats) + "</tr></table>") if stats and has else ""
    return f"""
<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%;border:1px solid #e3e6ea;border-radius:12px;margin:14px 0'>
 <tr><td style='padding:18px 20px'>
  <div style='font-size:11px;color:#777;text-transform:uppercase;letter-spacing:.6px'>{escape(ind['group'])}</div>
  <div style='font-size:18px;font-weight:700;margin:2px 0 12px'>{escape(headline or ind['name'])}</div>
  <table role='presentation' cellpadding='0' cellspacing='0' style='width:100%'><tr>
   <td valign='top'>{big}<div style='margin-top:6px'>{delta(ind)}</div></td>
   <td valign='top' align='right' style='text-align:right'>{badge(ind.get('status'))}
     <div style='font-size:12px;color:#555;margin-top:6px;max-width:220px;display:inline-block'>{escape(ind.get('status_text') or '')}</div></td>
  </tr></table>
  {spark(ind) if has else ''}
  {stats_html}
  <div style='margin-top:14px;padding:12px 14px;background:#f6f7f9;border-radius:8px;font-size:13px;line-height:1.5;color:#333'>
   <b style='color:{up[1]}'>{up[0]}</b> - {escape(ind['up_text'])}
   <div style='margin-top:6px'><b>MPC lens:</b> {escape(ind['mpc'])}</div>{lean}
  </div>
  <div style='margin-top:14px'>{buttons(ind)}</div>
 </td></tr>
</table>"""


def compact(ind):
    """One-line row for reminder emails."""
    val = (f"<b style='font-size:15px'>{fmt_val(ind, ind['last'])}</b><br><span style='font-size:12px;color:#777'>"
           f"{fmt_date(ind.get('last_date'), ind['freq'])}</span>") if ind.get("last") is not None else \
          "<span style='font-size:13px;color:#777'>no value yet</span>"
    add = (f"<a href='{add_url(ind)}' style='color:#1b64be;font-weight:600;"
           f"text-decoration:none;font-size:13px'>Add value ✎</a>") if add_url(ind) else ""
    return (f"<tr><td style='padding:12px 10px;border-top:1px solid #eceef1'><div style='font-weight:600;font-size:14px'>{escape(ind['name'])}</div>"
            f"<div style='margin-top:4px'>{badge(ind.get('status'))}</div></td>"
            f"<td style='padding:12px 10px;border-top:1px solid #eceef1;text-align:right' align='right'>{val}</td>"
            f"<td style='padding:12px 10px;border-top:1px solid #eceef1;text-align:right;white-space:nowrap' align='right'>{add}</td></tr>")


def wrap(title, intro, body, kind="test"):
    html = _wrap(title, intro, body, kind)
    # mail clients don't pass fonts down into nested tables, so put the font on every styled element
    return re.sub(r"<(td|div|span|a|b)(\s[^>]*?)?style='", lambda m: f"<{m.group(1)}{m.group(2) or ' '}style='{FONT};", html)


def _wrap(title, intro, body, kind):
    color, tag = KIND[kind]
    dash_btn = button(DASH, "Open the dashboard", True) if DASH else ""
    return f"""<!DOCTYPE html><html><body style='margin:0;padding:0;background:#eef0f3'>
<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#eef0f3;{FONT}'><tr><td align='center' style='padding:24px 10px'>
 <table role='presentation' width='600' cellpadding='0' cellspacing='0' style='width:100%;max-width:600px;background:#ffffff;border-radius:14px;overflow:hidden;color:#191919'>
  <tr><td style='background:{color};padding:22px 26px;color:#ffffff'>
   <div style='font-size:12px;font-weight:700;letter-spacing:1.5px;opacity:.85'>STUDENT MPC DASHBOARD · {tag}</div>
   <div style='font-size:22px;font-weight:800;margin-top:6px;line-height:1.25'>{escape(title)}</div>
  </td></tr>
  <tr><td style='padding:20px 26px 6px;font-size:15px;line-height:1.55'>{intro}</td></tr>
  <tr><td style='padding:0 26px 10px'>{body}</td></tr>
  <tr><td style='padding:6px 26px 24px'>{dash_btn}</td></tr>
  <tr><td style='background:#f6f7f9;padding:16px 26px;font-size:12px;color:#777;line-height:1.5'>
   Sent automatically by your MPC dashboard{(' · <a href="' + DASH + '" style="color:#1b64be">' + DASH + '</a>') if DASH else ''}.<br>
   Status colours and MPC leans are learning aids based on RBI targets and long-run ranges, not official assessments.
  </td></tr>
 </table>
</td></tr></table></body></html>"""


# ------------------------------------------------------------------ alert builders
def reminder(eid, inds):
    ev = calendar_rules.EVENTS[eid]
    members = [inds[i] for i in ev["indicators"] if i in inds]
    when = f" · {ev['time']}" if ev["time"] else ""
    intro = (f"<div style='font-size:13px;color:#666;text-transform:uppercase;letter-spacing:.5px'>Due today{escape(when)}</div>"
             f"<div style='margin:10px 0;padding:14px 16px;background:#eef5ff;border-left:4px solid #1b64be;border-radius:6px'>"
             f"<b>What to do</b><br>{escape(ev['todo'])}</div>"
             + button(ev["url"], "Go to the release page ↗", True))
    body = ("<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%;margin-top:10px'>"
            "<tr><td colspan='3' style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;padding:0 10px 6px'>"
            "Current values</td></tr>" + "".join(compact(i) for i in members) + "</table>") if members else ""
    subject = f"📅 Release today: {ev['name']}{' (' + ev['time'] + ')' if ev['time'] else ''}"
    return subject, wrap(ev["name"], intro, body, "reminder")


FED_TODO = {
    30: ["Note where the Fed funds rate, the US 10-year yield and the dollar (DXY) stand today.",
         "Read the last Fed statement: is it worried more about inflation or about jobs?",
         "Think through what a Fed hike, hold or cut would mean for the rupee and FPI flows."],
    14: ["Check the latest US inflation (CPI) and jobs data - they decide the Fed's move.",
         "Watch the US 10-year yield and DXY: markets price the decision in advance.",
         "Ask: does a hawkish Fed limit the RBI's room to cut at the next MPC meeting?"],
    7: ["Write down your expectation (hike, hold or cut) before the decision.",
        "The Fed stops public comments about a week before the meeting (blackout), so the market's view is mostly set.",
        "On the day after, check the rupee, FPI flows, the 10-year G-Sec and Brent - and add a line to your MPC notes."],
}
FED_KEY = ["fedfunds", "us10y", "dxy", "usdinr", "fpi", "gsec10", "brent", "repo"]

COUNTDOWN_TODO = {
    30: ("1 month to go",
         ["Open the MPC decision panel and read where each pillar stands today.",
          "Note the releases below - each one is new evidence before the meeting.",
          "Start a short notebook: what would make you hike, hold or cut?"]),
    14: ("2 weeks to go",
         ["Add any values you are missing, so every pillar is up to date.",
          "Draft your view on inflation, growth, external conditions and risks in the vote worksheet.",
          "Check how the Fed and global yields have moved since the last meeting."]),
    7: ("1 week to go",
        ["Finalise your vote and the reasoning in the vote worksheet.",
         "Re-check the latest CPI, liquidity (LAF) and the rupee - they can change the case late.",
         "Generate your statement and save it, so you can compare with the RBI's decision."]),
}
KEY_INDICATORS = ["repo", "cpi", "core", "gdp", "real_rate", "laf", "usdinr", "fedfunds"]


def meeting_countdown(body_id, stage, start, end, left, inds):
    if body_id == "fomc":
        return fed_countdown(stage, start, end, left, inds)
    return mpc_countdown(stage, start, end, left, inds)


def _span(start, end):
    return (f"{start.day}-{end.day} {end.strftime('%b %Y')}" if start.month == end.month
            else f"{start.day} {start.strftime('%b')} - {end.day} {end.strftime('%b %Y')}")


def fed_countdown(stage, start, end, left, inds):
    title = COUNTDOWN_TODO[stage][0]
    proj = end.isoformat() in calendar_rules.FOMC_PROJECTIONS
    subject = f"🇺🇸 Fed (FOMC) meeting in {left} days ({_span(start, end)}) - {title}"
    steps = "".join(f"<li style='margin:4px 0'>{escape(t)}</li>" for t in FED_TODO[stage])
    extra = (" This meeting also publishes the Fed's economic projections (the 'dot plot' of expected rates)."
             if proj else "")
    intro = (f"<div style='font-size:13px;color:#666;text-transform:uppercase;letter-spacing:.5px'>"
             f"{escape(title)} · decision {end.strftime('%a %d %b')}, 2:00 PM US Eastern (around midnight IST)</div>"
             f"<div style='margin:10px 0;padding:14px 16px;background:#eef5ff;border-left:4px solid #1b64be;border-radius:6px'>"
             f"<b>Why it matters for India</b><br>The Fed sets the world's most important interest rate. A higher US rate "
             f"pulls money out of emerging markets, weakens the rupee and can push the RBI to keep rates higher.{escape(extra)}</div>"
             f"<div style='margin:10px 0;padding:14px 16px;background:#f2efff;border-left:4px solid #5b3fd1;border-radius:6px'>"
             f"<b>Get ready</b><ol style='margin:6px 0 0;padding-left:20px'>{steps}</ol></div>"
             + button("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "Fed meeting calendar ↗", True))
    nxt_mpc = calendar_rules.next_date("mpc", TODAY)
    note = (f"<p style='font-size:14px;color:#444;margin:14px 0 0'>Next RBI MPC decision: <b>{nxt_mpc.strftime('%a %d %b %Y')}</b>"
            f"{' - after this Fed decision' if nxt_mpc > end else ''}.</p>") if nxt_mpc else ""
    members = [inds[i] for i in FED_KEY if i in inds]
    body = (note + "<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%;margin-top:16px'>"
            "<tr><td colspan='3' style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;padding:0 10px 6px'>"
            "Where things stand</td></tr>" + "".join(compact(i) for i in members) + "</table>")
    return subject, wrap(f"Fed meeting in {left} days", intro, body, "fedcountdown")


def mpc_countdown(stage, start, end, left, inds):
    title, todo = COUNTDOWN_TODO[stage]
    span = _span(start, end)
    subject = f"🗳️ MPC meeting in {left} days ({span}) - {title}"
    steps = "".join(f"<li style='margin:4px 0'>{escape(t)}</li>" for t in todo)
    intro = (f"<div style='font-size:13px;color:#666;text-transform:uppercase;letter-spacing:.5px'>"
             f"{escape(title)} · decision on {end.strftime('%a %d %b, 10:00 AM IST')}</div>"
             f"<div style='margin:10px 0;padding:14px 16px;background:#f2efff;border-left:4px solid #5b3fd1;border-radius:6px'>"
             f"<b>Get ready</b><ol style='margin:6px 0 0;padding-left:20px'>{steps}</ol></div>"
             + button(f"{DASH}#mpc" if DASH else "#", "Open the MPC decision panel ↗", True))
    upcoming = []
    for eid, ev in calendar_rules.EVENTS.items():
        if eid in ("wss", "laf", "reservoir", "kharif", "mpc"):
            continue                                   # weekly items would crowd the list
        for d in calendar_rules.dates_for(eid, TODAY, start - timedelta(days=1)):
            upcoming.append((d, ev["name"], ev["time"]))
    upcoming.sort()
    def when(t):
        return "<span style='color:#888;font-size:12px'> · " + escape(t) + "</span>" if t else ""
    rows = "".join(
        f"<tr><td style='padding:7px 10px;border-top:1px solid #eceef1;white-space:nowrap;font-weight:600;font-size:14px'>{d.strftime('%a %d %b')}</td>"
        f"<td style='padding:7px 10px;border-top:1px solid #eceef1;font-size:14px'>{escape(n)}{when(t)}</td></tr>"
        for d, n, t in upcoming) or ("<tr><td style='padding:7px 10px;font-size:14px;color:#666'>"
                                     "No major releases before the meeting - the evidence is in.</td></tr>")
    members = [inds[i] for i in KEY_INDICATORS if i in inds]
    body = ("<div style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;margin:18px 0 6px'>"
            "Releases before the meeting</div>"
            f"<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%'>{rows}</table>"
            "<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%;margin-top:16px'>"
            "<tr><td colspan='3' style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;padding:0 10px 6px'>"
            "Where things stand</td></tr>" + "".join(compact(i) for i in members) + "</table>")
    return subject, wrap(f"MPC meeting in {left} days", intro, body, "countdown")


def policy_change(ind, old):
    subject = f"🏦 Policy change: {ind['name']} {fmt_val(ind, old)} → {fmt_val(ind, ind['last'])}"
    move = "raised" if ind["last"] > old else "cut"
    bps = abs(ind["last"] - old) * 100
    intro = (f"The RBI has <b>{move}</b> the {escape(ind['name'])} by <b>{bps:.0f} bps</b>, "
             f"from {fmt_val(ind, old)} to <b>{fmt_val(ind, ind['last'])}</b>.")
    return subject, wrap(f"{ind['name']}: {fmt_val(ind, old)} → {fmt_val(ind, ind['last'])}", intro, ind_block(ind), "policy")


def new_data(ind, inds, also=()):
    """One email per release: 'also' holds the other indicators published with it (headline CPI, core, food and fuel)."""
    subject = f"📊 New data: {ind['name']} {fmt_val(ind, ind['last'])} ({fmt_date(ind['last_date'], ind['freq'])})"
    intro = "A new figure has arrived automatically and your dashboard has been updated."
    if also:
        both = [ind, *also]
        subject = ("📊 New data: " + ", ".join(f"{i['name'].split(' (')[0]} {fmt_val(i, i['last'])}" for i in both)
                   + f" ({fmt_date(ind['last_date'], ind['freq'])})")
        intro = f"{len(both)} new figures have arrived automatically and your dashboard has been updated."
    # if it shares a chart with an indicator you type in yourself, ask for the same period now
    for pid in (ind.get("pair") or {}).get("ids", []):
        other = inds.get(pid)
        if other and pid != ind["id"] and other.get("by_hand") and (other.get("last_date") or "") < ind["last_date"]:
            when, todo = fmt_date(ind["last_date"], ind["freq"]), calendar_rules.EVENTS[calendar_rules.event_of(pid)]["todo"]
            intro += (f"<div style='margin:12px 0;padding:14px 16px;background:#fdf0f0;border-left:4px solid #b42324;border-radius:6px'>"
                      f"<b>✎ To fill manually: {escape(other['name'])} for {when}</b><br>{escape(todo)}</div>"
                      + button(other["source_url"], "Go to the RBI table ↗")
                      + (button(add_url(other), "Add the value ✎", True) if add_url(other) else ""))
    title = calendar_rules.EVENTS[calendar_rules.event_of(ind["id"])]["name"] if also else ind["name"]
    return subject, wrap(title, intro, "".join(ind_block(i) for i in (ind, *also)), "newdata")


def status_change(ind, old):
    new = ind["status"]
    subject = f"⚠️ Status change: {ind['name']} - {BADGE[old][2][2:]} → {BADGE[new][2][2:]}"
    intro = f"{escape(ind['name'])} has moved from {badge(old)} &nbsp;to&nbsp; {badge(new)}"
    return subject, wrap(f"{ind['name']}: {BADGE[old][2][2:]} → {BADGE[new][2][2:]}", intro, ind_block(ind), "status")


def overdue(late):
    """Weekly check: figures older than they should be, split into 'add by hand' and 'automatic, stuck'."""
    by_hand = [i for i in late if i.get("by_hand")]
    stuck = [i for i in late if not i.get("by_hand")]
    subject = f"🧾 Weekly check: {len(late)} indicator{'s' if len(late) != 1 else ''} need{'s' if len(late) == 1 else ''} a newer value"
    intro = ("These indicators have not had a new figure for longer than their usual release gap. "
             "The 'Next release' line on each card tells you when the next one is due.")

    def block(title, note, items):
        if not items:
            return ""
        return ("<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%;margin-top:16px'>"
                f"<tr><td colspan='3' style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;padding:0 10px 2px'>{title}</td></tr>"
                f"<tr><td colspan='3' style='font-size:13px;color:#555;padding:0 10px 6px'>{note}</td></tr>"
                + "".join(compact(i) for i in items) + "</table>")
    body = (block("Add these by hand", "No automatic source is giving these right now - add the latest figure from the release.", by_hand)
            + block("Automatic source seems stuck", "These normally update by themselves. Add the latest figure by hand for now; "
                    "the automatic update carries on once the source works again.", stuck))
    return subject, wrap("Weekly check", intro, body, "overdue")


def welcome(inds):
    upcoming = []
    for eid, ev in calendar_rules.EVENTS.items():
        for d in calendar_rules.dates_for(eid, TODAY, TODAY + timedelta(days=31)):
            upcoming.append((d, ev["name"], ev["time"]))
    upcoming.sort()
    def when(t):
        return "<span style='color:#888;font-size:12px'> · " + escape(t) + "</span>" if t else ""
    rows = "".join(
        f"<tr><td style='padding:8px 10px;border-top:1px solid #eceef1;white-space:nowrap;font-weight:600;font-size:14px'>{d.strftime('%a %d %b')}</td>"
        f"<td style='padding:8px 10px;border-top:1px solid #eceef1;font-size:14px'>{escape(n)}{when(t)}</td></tr>"
        for d, n, t in upcoming[:40])
    kinds = "".join(f"<tr><td style='padding:6px 0;font-size:14px'>{a}</td><td style='padding:6px 0 6px 10px;font-size:14px;color:#444'>{b}</td></tr>" for a, b in (
        ("📅 <b>Release day</b>", "what to add, with links to the source and to the file"),
        ("🗳️ <b>MPC countdown</b>", "1 month, 2 weeks and 1 week before each RBI MPC meeting"),
        ("🇺🇸 <b>Fed countdown</b>", "the same, before each US Federal Reserve (FOMC) meeting"),
        ("🏦 <b>Policy change</b>", "the RBI changes the repo rate, CRR or SLR"),
        ("📊 <b>New data</b>", "a new figure arrives automatically"),
        ("⚠️ <b>Status change</b>", "a market indicator moves between Good, Watch and Bad"),
        ("🧾 <b>Weekly check</b>", "on Mondays, anything whose latest figure is overdue")))
    subject = "✅ Your MPC dashboard email alerts are on"
    intro = ("From now on you will get one email per event:"
             f"<table role='presentation' cellpadding='0' cellspacing='0' style='margin-top:8px'>{kinds}</table>")
    body = ("<div style='font-size:12px;color:#777;text-transform:uppercase;letter-spacing:.5px;margin:18px 0 6px'>Releases in the next 31 days</div>"
            f"<table role='presentation' cellpadding='0' cellspacing='0' style='width:100%'>{rows}</table>")
    return subject, wrap("Email alerts are on", intro, body, "welcome")


# ------------------------------------------------------------------ sending
def send_all(emails, preview_dir):
    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        for k, (subj, html) in enumerate(emails, 1):
            with open(os.path.join(preview_dir, f"{k:02d}.html"), "w", encoding="utf-8") as f:
                f.write(f"<meta charset='utf-8'><p style='font-family:monospace'>Subject: {escape(subj)}</p><hr>{html}")
        print(f"Wrote {len(emails)} email preview(s) to {preview_dir}")
        return True
    addr = os.environ.get("GMAIL_ADDRESS", "").strip()
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = os.environ.get("ALERT_TO", "").strip() or addr
    if not (addr and pw):
        print("Email not configured (GMAIL_ADDRESS / GMAIL_APP_PASSWORD secrets missing) - nothing sent.")
        return False
    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx, timeout=60) as s:
        s.login(addr, pw)
        for subj, html in emails:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = subj, f"MPC Dashboard <{addr}>", to
            msg.set_content("This email is best viewed as HTML. " + (DASH or ""))
            msg.add_alternative(html, subtype="html")
            s.send_message(msg)
            print("sent:", subj)
    return True


# ------------------------------------------------------------------ main
def main():
    preview = sys.argv[sys.argv.index("--preview") + 1] if "--preview" in sys.argv else None
    with open(os.path.join(DATA, "dashboard.json"), encoding="utf-8") as f:
        inds = {i["id"]: i for i in json.load(f)["indicators"]}

    if "--test" in sys.argv:
        subj = "Test email from your MPC dashboard"
        html = wrap(subj, "If you can read this, email alerts are set up correctly. 🎉",
                    ind_block(inds["cpi"]) + ind_block(inds["repo"]))
        ok = send_all([(subj, html)], preview)
        sys.exit(0 if ok else 1)

    state = None
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)

    emails = []
    if state is None:
        emails.append(welcome(inds))
        state = {"ind": {}, "sent": {}}
    else:
        # 1. release-day reminders (once per event per day)
        for eid, ev in calendar_rules.EVENTS.items():
            key = f"{eid}:{TODAY.isoformat()}"
            if ev.get("auto") and not any(inds[i].get("by_hand") for i in ev["indicators"] if i in inds):
                continue                               # arrives by itself - the weekly check covers a stuck source
            if TODAY in calendar_rules.dates_for(eid, TODAY, TODAY) and key not in state["sent"]:
                emails.append(reminder(eid, inds))
                state["sent"][key] = TODAY.isoformat()
        # 1a. weekly check on Mondays: anything whose latest figure is overdue (typed-in or automatic)
        key = f"overdue:{TODAY.isoformat()}"
        if TODAY.weekday() == 0 and key not in state["sent"]:
            late = [i for i in inds.values() if i.get("stale") and i.get("n") and not i.get("derived")]
            if late:
                emails.append(overdue(late))
            state["sent"][key] = TODAY.isoformat()
        # 1b. RBI MPC and US Fed countdowns: 30, 14 and 7 days before each meeting (once per stage)
        for body_id, stage, start, end, left in calendar_rules.countdowns(TODAY):
            key = f"{body_id}_countdown:{end.isoformat()}:{stage}"
            if key not in state["sent"]:
                emails.append(meeting_countdown(body_id, stage, start, end, left, inds))
                state["sent"][key] = TODAY.isoformat()
        # 2. changes in the data (figures of the same release and date share one email)
        arrived = {}
        for iid, ind in inds.items():
            old = state["ind"].get(iid)
            if not old or ind.get("last") is None:
                continue
            if ind["step"]:
                if old.get("last") is not None and abs(ind["last"] - old["last"]) > 1e-9:
                    emails.append(policy_change(ind, old["last"]))
            elif ind["freq"] in ("D", "W") and ind.get("last_origin") not in TYPED:
                s_old, s_new = old.get("status"), ind.get("status")
                if s_old in ("good", "watch", "bad") and s_new in ("good", "watch", "bad") and s_old != s_new:
                    emails.append(status_change(ind, s_old))
            elif (not ind.get("derived") and ind.get("last_date") != old.get("last_date")
                  and ind.get("last_origin") not in TYPED):
                arrived.setdefault((calendar_rules.event_of(iid) or iid, ind["last_date"]), []).append(ind)
        emails += [new_data(group[0], inds, group[1:]) for group in arrived.values()]

    sent_ok = True
    if emails:
        try:
            sent_ok = send_all(emails, preview)
        except Exception as e:   # noqa: BLE001
            print("Sending failed:", e)
            sent_ok = False
    else:
        print("No alerts today.")

    # remember what we have seen (only advance if sending worked, so nothing is lost)
    if sent_ok or not emails:
        state["ind"] = {iid: {"last_date": i.get("last_date"), "last": i.get("last"), "status": i.get("status")}
                        for iid, i in inds.items()}
        cutoff = (TODAY - timedelta(days=60)).isoformat()
        state["sent"] = {k: v for k, v in state["sent"].items() if v >= cutoff}
        if not preview:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=1)


if __name__ == "__main__":
    main()
