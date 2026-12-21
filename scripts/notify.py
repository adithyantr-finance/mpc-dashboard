"""
Email alerts for the MPC dashboard. Runs after update.py (GitHub Actions does this automatically).

Sends one email per event:
  * Release-day reminder   - on the day a release is expected (from calendar_rules.py),
                             with what to add and direct links to the source and to the CSV file.
  * Policy change          - repo rate / CRR / SLR changed (read from the RBI website).
  * New automatic data     - a new monthly/quarterly/annual figure arrived from FRED / World Bank etc.
  * Status change          - a daily market indicator (Brent, rupee, US yields ...) moved
                             between Good / Watch / Bad.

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
ICON = {"good": "✅ Good", "watch": "⚠️ Watch", "bad": "❌ Bad", "info": "ℹ️ Info", "nodata": "○ No data"}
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


def links(ind):
    parts = []
    if DASH:
        parts.append(f'<a href="{DASH}#{ind["id"]}">Open on dashboard</a>')
    parts.append(f'<a href="{escape(ind["source_url"])}">Original source ({escape(ind["source_name"])})</a>')
    if REPO and ind.get("manual"):
        parts.append(f'<a href="https://github.com/{REPO}/edit/main/data/manual/{ind["id"]}.csv">Add a value on GitHub</a>')
    return " &nbsp;·&nbsp; ".join(parts)


def ind_block(ind, headline=None):
    if ind.get("last") is None:
        rows = [("Latest", "No value yet - add the first one using the link below")]
    else:
        rows = [("Latest", f"{fmt_val(ind, ind['last'])} &nbsp;<span style='color:#666'>({fmt_date(ind.get('last_date'), ind['freq'])})</span>")]
    if ind.get("prev") is not None:
        rows.append(("Previous", f"{fmt_val(ind, ind['prev'])} &nbsp;<span style='color:#666'>({fmt_date(ind.get('prev_date'), ind['freq'])})</span>"))
    st = ind.get("status") or "nodata"
    rows.append(("Status", f"{ICON.get(st, st)} - {escape(ind.get('status_text') or '')}"))
    if ind.get("signal") in LEAN:
        rows.append(("Textbook MPC lean", LEAN[ind["signal"]]))
    up = {"good": "A rise is GOOD for the economy", "bad": "A rise is BAD for the economy",
          "depends": "Good or bad depends on context"}[ind["up"]]
    rows.append(("Is a rise good?", f"{up}. {escape(ind['up_text'])}"))
    table = "".join(f"<tr><td style='padding:4px 12px 4px 0;color:#555;vertical-align:top;white-space:nowrap'>{k}</td>"
                    f"<td style='padding:4px 0'>{v}</td></tr>" for k, v in rows)
    return (f"<div style='border:1px solid #ddd;border-radius:8px;padding:12px 16px;margin:12px 0'>"
            f"<div style='font-size:16px;font-weight:600'>{escape(headline or ind['name'])}</div>"
            f"<table style='font-size:14px;margin-top:6px;border-collapse:collapse'>{table}</table>"
            f"<div style='font-size:13px;margin-top:8px'>{links(ind)}</div></div>")


def wrap(title, intro, body):
    foot = f"<p style='color:#777;font-size:12px'>Sent by your MPC dashboard{(' - ' + DASH) if DASH else ''}.<br>" \
           f"Status colours are learning aids based on RBI targets and long-run ranges, not official assessments.</p>"
    return (f"<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px;color:#191919'>"
            f"<h2 style='margin:0 0 6px'>{escape(title)}</h2><p style='margin:0 0 8px'>{intro}</p>{body}{foot}</div>")


# ------------------------------------------------------------------ alert builders
def reminder(eid, inds):
    ev = calendar_rules.EVENTS[eid]
    members = [inds[i] for i in ev["indicators"] if i in inds]
    when = f" ({ev['time']})" if ev["time"] else ""
    intro = (f"<b>{escape(ev['name'])}</b> is due today{escape(when)}.<br>"
             f"<b>What to do:</b> {escape(ev['todo'])}<br>"
             f"<a href='{escape(ev['url'])}'>Go to the release page</a>")
    body = "".join(ind_block(i) for i in members)
    subject = f"📅 Release today: {ev['name']}{when}"
    return subject, wrap(subject[2:].strip(), intro, body)


def policy_change(ind, old):
    subject = f"🏦 Policy change: {ind['name']} {fmt_val(ind, old)} → {fmt_val(ind, ind['last'])}"
    move = "raised" if ind["last"] > old else "cut"
    intro = f"The RBI has <b>{move}</b> the {escape(ind['name'])} from {fmt_val(ind, old)} to <b>{fmt_val(ind, ind['last'])}</b>."
    return subject, wrap(subject[2:].strip(), intro, ind_block(ind))


def new_data(ind):
    subject = f"📊 New data: {ind['name']} {fmt_val(ind, ind['last'])} ({fmt_date(ind['last_date'], ind['freq'])})"
    intro = "A new figure has arrived automatically and the dashboard has been updated."
    return subject, wrap(subject[2:].strip(), intro, ind_block(ind))


def status_change(ind, old):
    subject = f"⚠️ Status change: {ind['name']} - {ICON[old].split(' ', 1)[1]} → {ICON[ind['status']].split(' ', 1)[1]}"
    intro = f"{escape(ind['name'])} moved from <b>{ICON[old]}</b> to <b>{ICON[ind['status']]}</b>."
    return subject, wrap(subject.split(" ", 1)[1], intro, ind_block(ind))


def welcome(inds):
    upcoming = []
    for eid, ev in calendar_rules.EVENTS.items():
        for d in calendar_rules.dates_for(eid, TODAY, TODAY + timedelta(days=31)):
            upcoming.append((d, ev["name"]))
    upcoming.sort()
    lis = "".join(f"<li>{d.strftime('%a %d %b')}: {escape(n)}</li>" for d, n in upcoming[:40])
    subject = "✅ Your MPC dashboard email alerts are on"
    intro = ("You will get one email for each data release (with links to the source and to the file where you add the value), "
             "an email whenever the RBI changes the repo rate, CRR or SLR, when new automatic data arrives, and when a market "
             "indicator moves between Good / Watch / Bad.")
    body = f"<h3 style='margin:16px 0 4px'>Releases in the next 31 days</h3><ul style='font-size:14px'>{lis}</ul>"
    if DASH:
        body += f"<p><a href='{DASH}'>Open the dashboard</a></p>"
    return subject, wrap("Email alerts are on", intro, body)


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
        for eid in calendar_rules.EVENTS:
            key = f"{eid}:{TODAY.isoformat()}"
            if TODAY in calendar_rules.dates_for(eid, TODAY, TODAY) and key not in state["sent"]:
                emails.append(reminder(eid, inds))
                state["sent"][key] = TODAY.isoformat()
        # 2. changes in the data
        for iid, ind in inds.items():
            old = state["ind"].get(iid)
            if not old or ind.get("last") is None:
                continue
            if ind["step"]:
                if old.get("last") is not None and abs(ind["last"] - old["last"]) > 1e-9:
                    emails.append(policy_change(ind, old["last"]))
            elif ind["freq"] in ("D", "W") and ind.get("last_origin") not in (None, "manual"):
                s_old, s_new = old.get("status"), ind.get("status")
                if s_old in ("good", "watch", "bad") and s_new in ("good", "watch", "bad") and s_old != s_new:
                    emails.append(status_change(ind, s_old))
            elif (not ind.get("derived") and ind.get("last_date") != old.get("last_date")
                  and ind.get("last_origin") not in (None, "manual")):
                emails.append(new_data(ind))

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
