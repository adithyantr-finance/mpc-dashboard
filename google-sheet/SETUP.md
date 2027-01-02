# Google Sheet data hub - setup (about 15 minutes, once)

Your Sheet will hold every indicator's history since 2000, refresh itself every 6 hours,
and be the place you add values the dashboard can't fetch automatically.

**Do step 0 first, and wait for the green tick before step 1.**

## 0. Upload the new files to GitHub
Upload the changed files (see the chat instructions), then wait for **Actions** to show a green ✔.
This creates `data/history.json`, which the Sheet reads.

## 1. Create the Sheet and paste the script
1. Go to https://sheets.new (signed in to your Google account). Name it **MPC Dashboard Data**.
2. Menu **Extensions → Apps Script**. A code editor opens in a new tab.
3. Delete everything in `Code.gs`, paste the whole of `google-sheet/Code.gs` from this repository, and click **Save** (💾).
4. Close the Apps Script tab and **reload the Sheet**. A new menu **MPC Dashboard** appears (after a few seconds).

## 2. Run setup
1. **MPC Dashboard → 1. Set up this Sheet**.
2. Google asks for permission: **Continue → choose your account**.
   You'll see *"Google hasn't verified this app"*. That's normal for your own script:
   click **Advanced → Go to (unsafe)**, then **Allow**.
   It asks to edit this spreadsheet, connect to the web (to read your dashboard's data) and run on a schedule.
3. Wait about a minute. You get the tabs **Entry, Latest, History, Monthly, Indicators, How to use**.

## 3. Set your passcode
**MPC Dashboard → 2. Set or change passcode**. Use at least 8 characters, and nothing you use elsewhere.
Keep it safe: you'll type it in the dashboard's Add value form and save it as a GitHub secret.

## 4. Turn on the web app (lets the dashboard save to your Sheet)
1. **Extensions → Apps Script → Deploy (blue button, top right) → New deployment**.
2. Click the ⚙ next to *Select type* → **Web app**.
3. Description: `MPC data hub`. Execute as: **Me**. Who has access: **Anyone**.
   ("Anyone" lets the dashboard reach it. Nothing can be read or saved without your passcode.)
4. Click **Deploy**, approve the permission again if asked, then **copy the Web app URL**
   (it starts with `https://script.google.com/macros/s/` and ends with `/exec`).

## 5. Connect the dashboard to the Sheet
1. Open `https://github.com/adithyantr-finance/mpc-dashboard/edit/main/assets/config.js`
2. Paste the URL between the quotes: `sheetWebApp: "https://script.google.com/macros/s/…/exec"`
3. **Commit changes**.

## 6. Let GitHub read your entries
Add a repository secret at
`https://github.com/adithyantr-finance/mpc-dashboard/settings/secrets/actions/new`:
- Name: `SHEET_PASSCODE`
- Secret: the passcode from step 3

## 7. Test it
1. Open the dashboard, click any manual indicator (for example Manufacturing PMI) → **＋ Add value**.
2. Enter the month, value and passcode → **Save to Sheet**. The row appears in the **Entry** tab.
3. **Actions → Update data and publish dashboard → Run workflow**. When it's green, the value is on the dashboard.

## 8. Let the Sheet start the update (values show in 5 to 15 minutes)
GitHub's own timer skips most of its runs. With this step your Sheet tells GitHub about a new value itself.

**Make a key on GitHub**
1. Open this page (name, 1 year and the one permission are already filled in):
   https://github.com/settings/personal-access-tokens/new?name=MPC+Dashboard+Sheet&description=Lets+my+Google+Sheet+start+the+dashboard+update&expires_in=366&actions=write
2. **Repository access → Only select repositories →** choose **mpc-dashboard**.
3. Under **Permissions**, check that **Actions** says **Read and write**.
4. **Generate token**, then copy the key. It starts with `github_pat_` and GitHub shows it only once.

**Give it to the Sheet**
1. In the Sheet: **MPC Dashboard → 3. Connect to GitHub (faster updates)**.
2. Paste the key and press **OK**. You should see **Connected ✔**, and one test update starts.

Good to know:
- The key can only start, stop or clear runs of this one repository. It cannot change your files.
- Treat it like a password: never put it in a cell, a chat or a screenshot.
- It is kept in the script's settings. People with **Viewer** access cannot see it, but an **Editor** could, so share the Sheet as Viewer only.
- Cell **H1** of the Entry tab shows the last result. When the key expires after a year, H1 says so: make a new one the same way.
- To stop it, choose the same menu item and type `OFF`, then delete the key on GitHub.

## Everyday use
- Add values with **＋ Add value** on the dashboard, or type them in the **Entry** tab:
  `Date` (2026-12 or 2026-12-31) · `Indicator` (pick from the list) · `Value` (number only) · `Note`.
- Fix a mistake by editing or deleting the row. **File → Version history** shows every change.
- Don't type in Latest, History, Monthly or Indicators: they are rebuilt every 6 hours. Make your own tabs for analysis.
- Changed your passcode? Update the `SHEET_PASSCODE` secret on GitHub as well.
- Changed `Code.gs`? Apps Script → **Deploy → Manage deployments → ✏ Edit → Version: New version → Deploy**
  (the URL stays the same).
