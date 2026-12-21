"""
Release calendar: when each data release is expected.

Most Indian releases follow fixed rules (CPI on the 12th, IIP on the 28th ...).
If a date falls on a weekend it moves to the next working day. Public holidays
are not known to the script, so a release can occasionally come a day later.

MPC_DATES: the RBI publishes the MPC meeting schedule for each financial year
(usually in March/April). Add the DECISION day (last day of each meeting) below
when it is announced. The repo rate, RBI projections and household inflation
expectations are all released on that day.
"""
from datetime import date, timedelta

MPC_DATES = [
    "2027-02-05",   # MPC 3-5 Feb 2027 (announced in the 4-Dec-2026 resolution)
    # add the FY2027-28 schedule here when RBI announces it, e.g. "2027-04-09",
]

# event id -> definition
#   rule: ("monthly", day) | ("first_working_day",) | ("last_working_day", [months])
#         ("weekday", 0=Mon..4=Fri, [months or None]) | ("dates", [(month, day), ...]) | ("mpc",)
EVENTS = {
    "mpc": dict(name="RBI Monetary Policy decision", rule=("mpc",), time="10:00 AM IST",
                indicators=["repo", "rbi_cpi_proj", "rbi_gdp_proj", "infl_exp"],
                todo="The repo rate updates automatically. Add the RBI's new CPI and GDP projections (current FY) and the household inflation expectations (1-year ahead median) from the policy documents.",
                url="https://www.rbi.org.in/Scripts/Annualpolicy.aspx"),
    "cpi": dict(name="CPI inflation (MoSPI)", rule=("monthly", 12), time="4:00 PM IST",
                indicators=["cpi", "core", "food", "fuel"],
                todo="Add last month's headline CPI, food (CFPI) and fuel & light inflation. Core = RBI/analyst estimate (CPI excluding food & fuel) - add it when you see it.",
                url="https://www.mospi.gov.in/"),
    "iip": dict(name="Industrial production - IIP (MoSPI)", rule=("monthly", 28), time="4:00 PM IST",
                indicators=["iip"], todo="Add the IIP year-on-year growth for the latest month.",
                url="https://www.mospi.gov.in/"),
    "pmi": dict(name="HSBC India Manufacturing PMI", rule=("first_working_day",), time="10:30 AM IST",
                indicators=["pmi"], todo="Add last month's headline Manufacturing PMI.",
                url="https://www.pmi.spglobal.com/Public/Release/PressReleases"),
    "fpi": dict(name="FPI flows - monthly total (NSDL)", rule=("first_working_day",), time="evening",
                indicators=["fpi"], todo="Add last month's net FPI flow (equity + debt) in US$ billion (negative for outflows).",
                url="https://www.fpi.nsdl.co.in/"),
    "trade": dict(name="Merchandise trade data (Commerce Ministry)", rule=("monthly", 15), time="afternoon",
                  indicators=["trade"], todo="Add last month's merchandise trade deficit in US$ billion (as a positive number).",
                  url="https://commerce.gov.in/"),
    "gdp": dict(name="GDP quarterly estimate (MoSPI)", rule=("last_working_day", [2, 5, 8, 11]), time="4:00 PM IST",
                indicators=["gdp"], todo="Add real GDP growth (YoY) for the latest quarter, dated on the quarter's last day (e.g. 2026-12-31 for Oct-Dec).",
                url="https://www.mospi.gov.in/"),
    "wss": dict(name="RBI Weekly Statistical Supplement", rule=("weekday", 4, None), time="5:00 PM IST",
                indicators=["fxres", "credit", "m3"],
                todo="Add the forex reserves (US$ bn, weekly). Bank credit growth and M3 growth are fortnightly - add them when this week's WSS includes them.",
                url="https://www.rbi.org.in/Scripts/WSSView.aspx"),
    "laf": dict(name="Weekly liquidity check (LAF / WACR)", rule=("weekday", 0, None), time="",
                indicators=["laf"], todo="Add the latest LAF net position (positive = surplus, in ₹ lakh crore) from RBI's daily Money Market Operations press release.",
                url="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx"),
    "reservoir": dict(name="CWC reservoir storage bulletin", rule=("weekday", 3, None), time="",
                      indicators=["reservoir"], todo="Add live storage as % of total live capacity.",
                      url="https://cwc.gov.in/en/reservoir-level-storage-bulletin"),
    "kharif": dict(name="Kharif sowing progress (Agriculture Ministry)", rule=("weekday", 4, [6, 7, 8, 9]), time="",
                   indicators=["kharif"], todo="Add total kharif area sown, % change vs the same date last year.",
                   url="https://agriwelfare.gov.in/"),
    "monsoon": dict(name="IMD monsoon forecast", rule=("dates", [(4, 15), (5, 27)]), time="date approximate",
                    indicators=["monsoon"], todo="Add IMD's forecast of June-September rainfall as % of the Long Period Average.",
                    url="https://mausam.imd.gov.in/"),
    "fsr": dict(name="RBI Financial Stability Report", rule=("dates", [(6, 28), (12, 29)]), time="date approximate",
                indicators=["gnpa"], todo="Add the gross NPA ratio of scheduled commercial banks (latest quarter-end in the report).",
                url="https://www.rbi.org.in/Scripts/FsReports.aspx"),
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


def event_of(indicator_id):
    for eid, ev in EVENTS.items():
        if indicator_id in ev["indicators"]:
            return eid
    return None
