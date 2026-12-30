// Settings for the dashboard page.
// githubRepo:  "owner/repo" - used for links to the data files and the "update now" button.
// sheetWebApp: the Web app URL of your Google Sheet (Extensions > Apps Script > Deploy).
//              When set, each indicator gets an "Add value" form that saves to your Sheet.
//              It is safe to be public: every save needs your passcode.
window.DASH_CONFIG = {
  githubRepo: "adithyantr-finance/mpc-dashboard",
  branch: "main",
  sheetWebApp: "https://script.google.com/macros/s/AKfycbyQLLu83NZQ7-xjPVmd-evb8D4Kw5oqginGACObbYQBKABH5rh7UbsVxhnamyLFi4kpLg/exec"
};
