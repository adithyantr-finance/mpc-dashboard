# Student MPC Dashboard - India

A free, self-updating dashboard of 39 macroeconomic indicators for Monetary Policy Committee practice.
It runs on GitHub, needs no paid service, and keeps working without Claude.

- **Website**: GitHub Pages (free)
- **Data refresh**: GitHub Actions, by itself. Your Google Sheet starts an update within 5 minutes of a new value (after the one-time link in [google-sheet/SETUP.md](google-sheet/SETUP.md), step 8). GitHub's own timer also fetches all sources a few times a day. It is set for every hour, but GitHub skips most of those runs. An update also starts every time you edit a data file
- **Data**: Yahoo Finance, RBI website, FRED, World Bank and IMF (automatic), plus CSV files you update by hand for releases that have no free feed

---

## 1. One-time setup (about 10 minutes, all in your web browser)

> **Never share your GitHub password with anyone, including Claude.** You do every step below yourself while logged in to GitHub.

1. **Create the repository**
   - Go to <https://github.com/new>.
   - Repository name: `mpc-dashboard`.
   - Choose **Public**. GitHub Pages is free only for public repositories. The dashboard holds only public economic data.
   - Click **Create repository**.

2. **Upload the files**
   - On the new repository page, click **uploading an existing file**.
   - Unzip `mpc-dashboard.zip` on your computer. Open the `mpc-dashboard` folder, select **everything inside it** (including the `.github` folder), and drag it into the upload box.
   - Click **Commit changes**.
   - Check that a `.github/workflows/update.yml` file appears in the repository. If the `.github` folder did not upload, click **Add file → Create new file**, type `.github/workflows/update.yml` as the name, paste in the contents of that file from the zip, and commit.

3. **Turn on the website**
   - In the repository, go to **Settings → Pages**.
   - Under **Build and deployment → Source**, choose **GitHub Actions**.

4. **Run the first update**
   - Go to the **Actions** tab. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
   - Click **Update data and publish dashboard → Run workflow → Run workflow**.
   - After 2-3 minutes it shows a green tick. Your dashboard is now live at
     `https://<your-github-username>.github.io/mpc-dashboard/`
   - This first run on GitHub's servers also downloads the 10-year history from FRED and the IMF forecasts. Those sites block the computer the project was built on, so they will fill in now.

5. **Optional: enable "edit on GitHub" links.** Open `assets/config.js` on GitHub (pencil icon), set
   `githubRepo: "<your-username>/mpc-dashboard"`, and commit. Each manual indicator's detail page then gets a one-click link to its data file.

---

## 2. Adding a new value (manual indicators)

Indicators with a red **✎ Fill manually** button have no free automatic feed (manufacturing PMI, reservoirs and operating profit growth).
You get an email when each one is due. Then use **＋ Add value** on the indicator (or your Google Sheet), or edit its file:

1. Open the indicator's file in `data/manual/` on GitHub, for example `data/manual/pmi.csv`, and click the pencil icon.
2. Add **one line at the bottom**: `date,value,note`

   ```
   2026-12,55.9,HSBC PMI release 01-Jan-2027
   ```

   - Monthly figures: `YYYY-MM` (for example `2026-12` = December 2026)
   - Quarterly: the quarter's last day, for example `2026-12-31` for Oct-Dec
   - Everything else: the exact date, `YYYY-MM-DD`
   - Value: the number only (no % sign). Trade deficit as a positive number. LAF: positive = surplus.
3. Click **Commit changes**. The dashboard rebuilds itself within about 3 minutes.

A value added with **＋ Add value** or in the Google Sheet shows by itself, usually in 5 to 15 minutes. If it does not, look at cell H1 of the Sheet's Entry tab, or open **Actions → Update data and publish dashboard → Run workflow**.

Each indicator's detail page shows its exact file name and an example line.

---

## 3. What is automatic and what is manual

| Automatic (no action needed) | Computed | Manual (red **✎ Fill manually** on the card) |
|---|---|---|
| USD/INR, US 10Y yield, Brent, DXY, India VIX (Yahoo Finance, daily) | Real policy rate | Manufacturing PMI (monthly) |
| Repo, CRR, SLR, 91-day T-bill, 10Y G-Sec (RBI homepage, daily) | Term spread | Reservoir storage (weekly) |
| Headline CPI, core, food and fuel inflation, industrial production IIP (MoSPI data service) | WACR-Repo spread | Corporate operating profit growth (quarterly, RBI data portal) |
| Real GDP growth (MoSPI's release on PIB and its data service, quarterly) | | |
| Merchandise trade deficit (Commerce Ministry release on PIB, later revised by FRED) | | |
| Kharif sowing (Agriculture Ministry's weekly report on PIB, July to October) | | |
| IMD monsoon forecast (IMD's April and May releases on PIB) | | |
| LAF, WACR, forex reserves, bank credit, corporate sales growth, RBI inflation and GDP projections, GNPA ratio (RBI press releases) | | |
| Broad money M3 (RBI weekly press release) | | |
| Household inflation expectations (RBI survey page) | | |
| FPI flows (NSDL) | | |
| US Fed funds rate (FRED), IMF GDP forecast (IMF DataMapper) | | |
| Current account % of GDP (World Bank, annual) | | |

A value you type in always wins over an automatic one for the same date.

Core inflation is not published by MoSPI. It is worked out from MoSPI's indices with RBI's definition (no food and beverages, no household fuel and, since January 2026, no petrol, diesel or CNG).

If MoSPI's data service, PIB or RBI's press releases ever stop answering for 10 days, the red **✎ Fill manually** button and the release-day email come back by themselves for the cards that depend on it. (GDP uses both, so it asks only if both are silent.) The two RBI projections ask for a figure if an MPC meeting has passed and none was found, and GNPA asks if its latest figure is more than about six and a half months old.

---

## 3b. Email alerts

GitHub sends the alerts through your Gmail (checked several times a day, at each full update):

| Email | When |
|---|---|
| 📅 **Release today** | On each expected release day, with what to add, a link to the source and a link to the CSV file |
| 🏦 **Policy change** | The repo rate, CRR or SLR changes on the RBI website |
| 📊 **New data** | A new monthly, quarterly or annual figure arrives automatically (FRED, World Bank) |
| ⚠️ **Status change** | A daily market indicator (Brent, rupee, US yield, DXY, VIX) moves between Good, Watch and Bad |
| 🗳️ **MPC countdown** | 30, 14 and 7 days before each RBI MPC meeting, with a checklist and where things stand |
| 🇺🇸 **Fed countdown** | 30, 14 and 7 days before each US Fed (FOMC) meeting, with why it matters for India |
| 📝 **Minutes** | When the RBI MPC minutes (about 14 days after) and the Fed minutes (21 days after) come out |

**Setup:** add three repository secrets under **Settings → Secrets and variables → Actions**:
`GMAIL_ADDRESS` (the sending Gmail), `GMAIL_APP_PASSWORD` (a Gmail app password, not your normal password) and `ALERT_TO` (where alerts go).
To test: **Actions → Update data and publish dashboard → Run workflow**, tick **Send a test email**, then **Run workflow**.

**Release and meeting dates** are in `scripts/calendar_rules.py`. When the RBI announces the MPC schedule for a new financial year, add each meeting's first and last day to `MPC_MEETINGS`. When the Fed publishes next year's calendar, add the meetings to `FOMC_MEETINGS` (and the ones with projections to `FOMC_PROJECTIONS`).

## 3b-2. Google Sheet data hub

Your own Google Sheet holds **every indicator's history since 2000** (the dashboard charts show 10 years) and refreshes itself every 6 hours.
It is also where you add values that have no automatic source: use **＋ Add value** on any indicator (protected by your passcode) or type in the Sheet's **Entry** tab.
Values in the Sheet take priority over every other source for the same date.

Setup steps: [google-sheet/SETUP.md](google-sheet/SETUP.md). The script to paste is [google-sheet/Code.gs](google-sheet/Code.gs).

Older repo-rate history (2004-2015) comes from RBI announcements in `data/seed/repo.csv`. Please verify it against the RBI's records.

## 3c. MPC decision panel

Open the **🗳️ MPC decision panel** tab (or add `#mpc` to the address). It shows:

- **Evidence balance**: every indicator's textbook lean (Hike +1, Hold 0, Cut −1), grouped into five pillars weighted 30/25/20/15/10 (inflation today, inflation outlook, growth, external & global, stance & liquidity), giving one score from −1 to +1.
- **Policy rule check**: a Taylor-type rule, r* + π + 0.5(π − 4) + 0.5(growth − potential), compared with today's repo rate. r*, potential growth and the inflation measure can be changed.
- **Where policy stands**: the repo rate, real rates against the neutral rate, and liquidity.
- **Your vote**: pick the repo decision and stance, write your notes, and get a ready-made member's statement (copy, download or print to PDF).
- **Past votes vs the RBI**: once the RBI announces its decision, each vote you made is marked as the same, the same direction, or different.

Use **⚖️ Adjust pillar weights** to set your own weights. The score, the lean and your statement update straight away.

Votes and notes are saved **in your browser only**: nothing is uploaded, and they don't move to another device. Open, edit or delete them under *Your past votes*. Clearing your browser's site data also erases them, so keep important statements with **Download .txt** or **Print / PDF**.

## 3d. Study notes

Every indicator has a study note by Adithyan T.R: what it is, what it affects, how it moves the repo rate and the stock market, how to use it before an MPC meeting, and its strengths and weaknesses. The notes are written to stay useful in any year; current values come from the dashboard.

- Open one from **📘 Study note** on any indicator, or see them all under **📘 Study notes** at the top (`notes/index.html`).
- Each note shows the latest value from the dashboard, links to related notes, prints cleanly, and has **Download as Word**.

To change a note, edit its text in `notes/src/<id>.md`, then rebuild the pages and Word files (needs Node.js):

```
npm install docx@9
node scripts/build_notes.js
```

## 4. Using it on your own computer

Double-click `index.html`. It opens in your browser with the last downloaded data, with no internet or server needed.
To refresh the data on your computer (needs Python 3):

```
python scripts/update.py
```

## 5. Files

```
index.html                 the dashboard page
assets/style.css, app.js   look and behaviour (themes, text size, charts)
assets/config.js           your GitHub repository name (optional)
data/manual/*.csv          values you enter by hand
data/auto/*.csv            cached automatic data (don't edit)
data/dashboard.js / .json  built data the page reads (don't edit)
data/fetch_log.txt         what each data source returned on the last full run, and typed values added since
scripts/catalog.py         indicator definitions: explanations, thresholds, sources
scripts/update.py          fetches data and builds the dashboard
scripts/notify.py          email alerts and countdowns
scripts/calendar_rules.py  release dates, RBI MPC and Fed meeting dates
scripts/build_notes.js     builds the study notes from notes/src
notes/src/*.md             study note text (edit these)
notes/*.html, notes/word/  built study note pages and Word files (don't edit)
notes/img/                 diagrams used in the notes
.github/workflows/update.yml  the automatic update (hourly look, full update every 5 hours or more)
```

To change a good/watch/bad threshold or an explanation, edit `scripts/catalog.py`.

---

*Status colours and "textbook MPC lean" are learning aids based on the RBI's 4% (2-6%) target and long-run ranges. They are not official RBI assessments or investment advice.*
