"""
Release calendar: when each data release is expected.

Most Indian releases follow fixed rules (CPI on the 12th, IIP on the 28th ...).
If a date falls on a weekend it moves to the next working day. Public holidays
are not known to the script, so a release can occasionally come a day later.

MPC_MEETINGS: the RBI publishes the MPC meeting schedule for each financial year
(usually in late March). Add each meeting as (first day, decision day) when it is
announced. The repo rate, RBI projections and household inflation expectations are
released on the decision day; the minutes follow 14 days later. You get reminder
emails 30, 14 and 7 days before each meeting starts.

auto=True on an event below: its data now arrives by itself, so there is no release-day
email (the dashboard still shows the date) unless one of its indicators needs typing in at
the moment. If an automatic source stops working, the weekly Monday check email lists the
indicator so you can add the value by hand.

FOMC_MEETINGS: US Federal Reserve (FOMC) meetings as (first day, decision day), from
https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm . The decision comes
at 2:00 PM US Eastern on the second day (around midnight IST); minutes follow 3 weeks
later. Same 30/14/7-day reminder emails. The Fed usually publishes the next year's
dates in the summer - add them here.
"""
from datetime import date, timedelta

MPC_MEETINGS = [
    ("2027-02-03", "2027-02-05"),   # FY2026-27 schedule (RBI, 23 Mar 2026, as reported) - verify on rbi.org.in
    # add the FY2027-28 schedule when the RBI announces it (late March 2027), e.g. ("2027-04-07", "2027-04-09"),
]
MPC_DATES = [end for _, end in MPC_MEETINGS]          # decision days

FOMC_MEETINGS = [    # Fed press release of 12 Nov 2026 "revised tentative schedule ... in 2027"
    ("2027-01-26", "2027-01-27"),
    ("2027-03-16", "2027-03-17"),   # with economic projections (dot plot)
    ("2027-04-27", "2027-04-28"),
    ("2027-06-08", "2027-06-09"),   # with projections
    ("2027-07-27", "2027-07-28"),
    ("2027-09-14", "2027-09-15"),   # with projections
    # 26-27 Oct 2027 is a strategy meeting with NO policy decision - left out on purpose
    ("2027-11-16", "2027-11-17"),   # with projections
    ("2028-01-25", "2028-01-26"),
]
FOMC_DECISIONS = [end for _, end in FOMC_MEETINGS]
FOMC_PROJECTIONS = {"2027-03-17", "2027-06-09", "2027-09-15", "2027-11-17"}

COUNTDOWN_DAYS = (30, 14, 7)                           # reminder emails before each meeting
MEETINGS = {"mpc": MPC_MEETINGS, "fomc": FOMC_MEETINGS}

# event id -> definition
#   rule: ("monthly", day) | ("first_working_day",) | ("last_working_day", [months])
#         ("weekday", 0=Mon..4=Fri, [months or None]) | ("dates", [(month, day), ...]) | ("mpc",)
EVENTS = {
    "mpc": dict(name="RBI Monetary Policy decision", rule=("mpc",), time="10:00 AM IST",
                indicators=["repo", "rbi_cpi_proj", "rbi_gdp_proj", "infl_exp", "gnpa"],
                todo="Nothing to type in: the repo rate, the RBI's inflation and GDP growth projections, household inflation expectations and the banks' bad-loan ratio (GNPA, when a new quarter is out) update by themselves this evening. Read the resolution and compare it with your own vote. If a card shows the red button tomorrow, add that figure from the Monetary Policy Statement.",
                url="https://www.rbi.org.in/functions/monetary-policy/monetary-policy-statements"),
    "mpc_minutes": dict(name="RBI MPC minutes published", rule=("mpc_offset", 14), time="evening",
                        indicators=[],
                        todo="Read the minutes of the last MPC meeting: how each of the six members voted and why. Compare their reasoning with your own vote in the MPC decision panel.",
                        url="https://www.rbi.org.in/press-releases"),
    "fomc": dict(name="US Federal Reserve (FOMC) rate decision", rule=("list", "FOMC_DECISIONS"),
                 time="2:00 PM US Eastern - around midnight IST",
                 indicators=["fedfunds"],
                 todo="The Fed funds rate updates automatically. Tomorrow, check how the US 10-year yield, the dollar (DXY) and the rupee reacted - a hawkish Fed narrows the RBI's room to cut.",
                 url="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "fomc_minutes": dict(name="US Fed (FOMC) minutes published", rule=("list_offset", "FOMC_DECISIONS", 21),
                         time="2:00 PM US Eastern - around midnight IST", indicators=[],
                         todo="Read the Fed minutes: how worried members are about inflation versus jobs, and how many want to move rates. Markets often move the US 10-year yield and the dollar on them.",
                         url="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "cpi": dict(name="CPI inflation (MoSPI)", rule=("monthly", 12), time="4:00 PM IST", auto=True,
                indicators=["cpi", "core", "food", "fuel"],
                todo="These normally update by themselves, but MoSPI's data service has not answered lately. From MoSPI's press release, add last month's headline CPI, food (CFPI) and 'electricity, gas and other fuels' inflation. Core = CPI without food and fuel, as reported by RBI or analysts.",
                url="https://www.mospi.gov.in/"),
    "iip": dict(name="Industrial production - IIP (MoSPI)", rule=("monthly", 28), time="4:00 PM IST", auto=True,
                indicators=["iip"], todo="IIP normally updates by itself, but MoSPI's data service has not answered lately. Add the IIP year-on-year growth for the latest month from MoSPI's press release.",
                url="https://www.mospi.gov.in/"),
    "pmi": dict(name="HSBC India Manufacturing PMI", rule=("first_working_day",), time="10:30 AM IST",
                indicators=["pmi"], todo="Add last month's headline Manufacturing PMI.",
                url="https://www.pmi.spglobal.com/Public/Release/PressReleases"),
    "fpi": dict(name="FPI flows - monthly total (NSDL)", rule=("first_working_day",), time="evening", auto=True,
                indicators=["fpi"], todo="Updates automatically from NSDL once the month is over (net FPI flow, US$ billion).",
                url="https://www.fpi.nsdl.co.in/web/Reports/Yearwise.aspx?RptType=6"),
    "trade": dict(name="Merchandise trade data (Commerce Ministry)", rule=("monthly", 15), time="afternoon", auto=True,
                  indicators=["trade"], todo="The trade deficit normally updates by itself, but PIB's website has not answered lately. Add last month's merchandise trade deficit in US$ billion (as a positive number).",
                  url="https://commerce.gov.in/"),
    "gdp": dict(name="GDP quarterly estimate (MoSPI)", rule=("last_working_day", [2, 5, 8, 11]), time="4:00 PM IST", auto=True,
                indicators=["gdp"], todo="GDP growth normally updates by itself, but neither MoSPI's data service nor PIB's website has answered lately. Add real GDP growth (YoY) for the latest quarter, dated on the quarter's last day (e.g. 2026-12-31 for Oct-Dec).",
                url="https://www.mospi.gov.in/"),
    "corp": dict(name="Company sales and profit growth (RBI)", rule=("dates", [(2, 26), (6, 19), (8, 27), (11, 29)]), time="date approximate",
                 indicators=["corp_profit", "corp_sales"],
                 todo="Sales growth updates by itself within a day of RBI's release (check that it did). Add operating profit growth for all companies: on the RBI data page open table 1, choose the new quarter and press Run, then copy the 'Operating Profits' figure from the last 'Y-o-Y Growth' column. Date it on the quarter's last day (e.g. 31 Dec for Oct-Dec). If RBI shows a log-on page, close it and open the table again; it can take a few tries. If the new quarter is not listed yet, RBI is running a few days late.",
                 url="https://data.rbi.org.in/DBIE/#/dbie/reports/Statistics/Corporate%20Sector/Listed%20Non-Government%20Non-Financial%20Companies"),
    "wss": dict(name="RBI Weekly Statistical Supplement", rule=("weekday", 4, None), time="5:00 PM IST", auto=True,
                indicators=["fxres", "credit", "m3"],
                todo="Forex reserves, bank credit growth and broad money (M3) growth update automatically.",
                url="https://www.rbi.org.in/publications/weekly-statistical-supplement-extract"),
    "laf": dict(name="Weekly liquidity check (LAF / WACR)", rule=("weekday", 0, None), time="", auto=True,
                indicators=["laf"], todo="LAF and the call rate (WACR) update automatically from RBI's daily Money Market Operations press release.",
                url="https://www.rbi.org.in/press-releases"),
    "reservoir": dict(name="CWC reservoir storage bulletin", rule=("weekday", 3, None), time="",
                      indicators=["reservoir"], todo="Add live storage as % of live capacity from this week's bulletin: the all-India summary on page 3 gives the storage in BCM and the % (CWC's site refuses GitHub's servers, so this one stays manual).",
                      url="https://rsms.cwc.gov.in/"),
    "kharif": dict(name="Kharif sowing progress (Agriculture Ministry)", rule=("weekday", 4, [7, 8, 9]), time="", auto=True,
                   indicators=["kharif"], todo="Kharif sowing normally updates by itself, but PIB's website has not answered lately. Add total kharif area sown, % change vs the same date last year.",
                   url="https://agriwelfare.gov.in/"),
    "monsoon": dict(name="IMD monsoon forecast", rule=("dates", [(4, 15), (5, 27)]), time="date approximate", auto=True,
                    indicators=["monsoon"], todo="The forecast normally updates by itself, but PIB's website has not answered lately. Add IMD's forecast of June-September rainfall as % of the Long Period Average.",
                    url="https://mausam.imd.gov.in/"),
    "fsr": dict(name="RBI Financial Stability Report", rule=("dates", [(6, 28), (12, 29)]), time="date approximate",
                indicators=[], todo="Nothing to type in. Skim the overview and the stress tests: are banks strong enough to pass on a rate change? The banks' bad-loan ratio (GNPA) updates by itself from the Governor's statement on MPC day.",
                url="https://www.rbi.org.in/publications/financial-stability-report"),
    "imf": dict(name="IMF World Economic Outlook", rule=("dates", [(1, 20), (4, 14), (7, 22), (10, 13)]), time="date approximate",
                indicators=["imf_gdp"], todo="Add the IMF's India GDP growth forecast for the current year (date it YYYY, e.g. 2027,6.4).",
                url="https://www.imf.org/en/Publications/WEO"),
}


def _working(d):
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _last_working(y, m):
    d = date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def dates_for(event_id, start, end):
    """All expected release dates of an event between start and end (inclusive)."""
    rule = EVENTS[event_id]["rule"]
    out = set()
    kind = rule[0]
    if kind == "mpc":
        out = {date.fromisoformat(s) for s in MPC_DATES}
    elif kind == "mpc_offset":
        out = {date.fromisoformat(s) + timedelta(days=rule[1]) for s in MPC_DATES}
    elif kind == "list":
        out = {date.fromisoformat(s) for s in globals()[rule[1]]}
    elif kind == "list_offset":
        out = {date.fromisoformat(s) + timedelta(days=rule[2]) for s in globals()[rule[1]]}
    elif kind == "weekday":
        d = start
        while d <= end:
            if d.weekday() == rule[1] and (rule[2] is None or d.month in rule[2]):
                out.add(d)
            d += timedelta(days=1)
    else:
        for y in range(start.year - 1, end.year + 2):
            for m in range(1, 13):
                if kind == "monthly":
                    out.add(_working(date(y, m, min(rule[1], 28 if m == 2 else rule[1]))))
                elif kind == "first_working_day":
                    out.add(_working(date(y, m, 1)))
                elif kind == "last_working_day" and m in rule[1]:
                    out.add(_last_working(y, m))
            if kind == "dates":
                out |= {_working(date(y, mm, dd)) for mm, dd in rule[1]}
    return sorted(d for d in out if start <= d <= end)


def next_date(event_id, today):
    ds = dates_for(event_id, today, today + timedelta(days=400))
    return ds[0] if ds else None


def countdowns(today):
    """Countdown reminders due today: list of (body, stage_days, first_day, decision_day, days_left),
    body = "mpc" or "fomc". Stage 30 covers 30..15 days before, 14 covers 14..8, 7 covers 7..1,
    so a missed run still sends the reminder on the next run (once per stage)."""
    due = []
    for body, meetings in MEETINGS.items():
        for start_s, end_s in meetings:
            start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
            left = (start - today).days
            for k, t in enumerate(COUNTDOWN_DAYS):
                nxt = COUNTDOWN_DAYS[k + 1] if k + 1 < len(COUNTDOWN_DAYS) else 0
                if nxt < left <= t:
                    due.append((body, t, start, end, left))
    return due


def event_of(indicator_id):
    for eid, ev in EVENTS.items():
        if indicator_id in ev["indicators"]:
            return eid
    return None
