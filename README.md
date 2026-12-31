# Daily Rundown Engine v2

Builds the Daily Rundown from article links. It fetches headlines, cleans them,
shortens links, assigns sections and orders them (no AI service or API key needed), then checks everything and
exports the text you paste into the Apps Script. **It never sends anything.**

Everything runs in the cloud (Streamlit Community Cloud + GitHub). Nothing is
installed on your work computer.

## How it fits together

| Piece | Where | What it does |
|---|---|---|
| `app.py` + `core/` + `components/order_list_frontend/` | Streamlit Cloud, deployed from the code branch | The app (`components/order_list` is the Order tab list: plain HTML/JS, no build step) |
| `data` branch | Same repo | Everything the app writes: drafts, `history.csv` (past rundowns), `review_log.csv`, F&O list, aliases, fetched candidates, `reference_meta.json` |
| `rundown_config.toml` | Code branch | Sections, tiers, news window, NSE holidays, sources, triggers, users. Edit in GitHub; the app redeploys |
| `.streamlit/config.toml` | Code branch | Light and dark themes and fonts |
| `DESIGN.md` + `core/ui.py` | Code branch | Design rules (colours, type, spacing) and the stylesheet that applies them |

App data lives on its own branch. Saving a draft therefore never triggers a redeploy,
and the code history stays clean.

Daily flow: **1 Fetch and add → 2 Review → 3 Order → 4 Export → paste into the Apps Script.**

## One-time setup (about 45 minutes, browser only)

### Step 1 – Put the code on GitHub
1. Unzip `rundown-engine.zip` on your computer.
2. Use a new repo (e.g. `daily-rundown-engine-v2`) or a `v2` branch of your existing one.
   Either way, your current app keeps running while you test this one.
3. Choose **Add file → Upload files**. Drag in **everything inside** the unzipped folder,
   including the `.github` and `.streamlit` folders. `app.py` must sit at the top level of the repo,
   not inside a `rundown-engine` folder. Then click **Commit changes**.
   - If GitHub skips the `.github` folder, use **Add file → Create new file**. Type
     `.github/workflows/tests.yml` as the name and paste in the file's contents.
4. Tests do not run on commits. To run them, open **Actions → Tests → Run workflow**.

### Step 2 – GitHub token for the app
1. Go to github.com → your avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Fill in:
   - Name: `rundown-engine`
   - Expiry: up to 1 year (put a calendar reminder to renew it)
   - Repository access: **Only select repositories →** this repo
   - Permissions: **Contents: Read and write**. Nothing else.
3. Copy the token. You will paste it once, in Step 4.

### Step 3 – Deploy on Streamlit Community Cloud
1. On share.streamlit.io, choose **Create app → Deploy from GitHub**. Set:
   - Repo: this repo
   - Branch: the one you uploaded to
   - Main file: `app.py`
2. Under **Advanced settings**:
   - Python: 3.12
   - Secrets: paste the block below, filled in

   ```toml
   GITHUB_TOKEN = "github_pat_..."
   GITHUB_REPO = "your-username/your-repo"
   DATA_BRANCH = "data"
   ```
   Until these secrets are set, the app shows **Local mode** and saves nothing to GitHub.
   Anything uploaded in Local mode is lost when the app restarts.
3. Deploy. On first start the app creates the `data` branch. Check that it now appears in your repo's branch list.
4. Go to **App settings → Sharing** and make the app private.
   Invite Vedang (and anyone else) by email. Only invited people can open it.

### Step 4 – Load reference data (sidebar → Reference data)
These are stored in the `data` branch and load automatically every session. Upload them once, and again only when they change.
1. **F&O list:** download NSE's permitted lot size file (CSV), the same file your `Lot Sizes` master comes from.
   Open **F&O list**, upload it and click **Save F&O list**. Re-upload it whenever NSE changes the F&O list.
2. **Aliases:** review the starter list and click **Save aliases**.
   Add short names whenever a headline names an F&O company in a way the tool doesn't recognise.
   Example: `Mahindra & Mahindra Fin,M&MFIN`.
3. **Past rundowns:** upload `Daily_Rundown_labelled_Jul-Dec_2026.csv` and click **Merge into past rundowns**.
   After that the file updates itself every time a rundown is finalised. Download the latest copy from the same
   panel, or from the `data` branch on GitHub (`data/history.csv`).
   The classifier learns your sections from these headlines. Without them, everything stays UNCATEGORIZED.

### Step 5 – Check the holiday list
NSE holidays are in `[holidays.dates]` of `rundown_config.toml`, taken from NSE's trading-holiday circular.
Each December, when NSE publishes next year's circular, add its dates there. Add any extra closure NSE
notifies during the year too. The sidebar warns when the rundown date's year has no holidays loaded.

### Step 6 – Run both versions side by side for a week
Build each rundown in v2 and compare it with what you would have sent.
- **Before the first real send:** paste v2's export into the Apps Script on a test run.
  The results heading is now `QUARTERLY RESULTS - Q2 2026:`. If your Apps Script looks for
  exact heading text, it needs updating to match.
- **Compare exports:** check that v2's export has the same layout as your current Streamlit output:
  a title line (`Daily Rundown: December 16, 2026`) and a blank line, then per section a
  heading line, a headline line and a link line per item, with a blank line between sections.
  If your Apps Script reads the first line as a section heading, it needs to skip the title.

### Step 7 – Switch over
- **New repo:** once you are happy with it, delete the old app.
- **`v2` branch:** merge `v2` into `main`, point the Streamlit app at `main` (App settings → General),
  then delete the old app.

## Daily use
1. **Prepared By:** shows Vishal Jambhale by default (`default_user` in `[app]`). Anyone else clicks **Change User**
   and types their name. The app link then ends in `?user=<name>`; bookmark it to open under that name next time.
   Check the date.
2. **Fetch and add:**
   - **News window:** defaults to 09:00 IST on the last trading day before the rundown date, to 06:00 IST on
     the rundown date. A Monday rundown covers Friday 09:00 to Monday 06:00; holidays widen it the same way.
     The status line at the top shows it. Click **Window: Default** to change the dates and times;
     **Reset to Default** inside it puts them back.
   - Click **Fetch Headlines**. Each source in `[fetch] sources` is read from its own RSS feeds first. Google News
     (limited to that site) is used when a source has no feed, its feeds fail, or they do not reach back to the
     window start. Reworded versions of the same story are grouped into one row under the preferred source
     (`[fetch] priority`). The Source column shows `+N` for the others; tick a row to see every version in the
     **Story Inspector** on the right, or tick a version under **All Versions of Grouped Stories**.
     The figures strip shows what was found and what was left out; **Source Details** shows each source's route. The list is saved,
     so a colleague opening the same date sees it too.
   - **Noise is hidden, not deleted.** Headlines that never make the rundown are hidden and counted by reason:
     non-article pages (slideshows, live blogs, videos, quote pages), investment calls and analyst views,
     technical or chart-based stock lists, domestic index moves, live updates and price tickers, and off-topic
     news (crime, sports, entertainment, social media). Turn on **Show Hidden Headlines** to see them, with the
     reason, and tick any you want. The rules are in `[noise]` of `rundown_config.toml`.
   - **Relevance** shows how closely a headline matches what made past rundowns. When a day is finalised, the
     candidates you saw but did not pick are saved to `data/not_picked.csv`, and the score learns from them.
     Hiding by score starts only after 150 such headlines (`min_not_picked`), roughly the first few working days.
   - Tick the headlines you want and click **Add Selected**. Ticks are kept when you switch between the section filters.
     Paywalled sources are marked in the Note column.
   - **Add links by hand** takes Telegram picks or TabCopy output.
   - Links that are blocked or paywalled get the `action_required` flag. Type their headline on the Review tab.
3. **Review:** opens on **Needs Attention** (missing headlines, possible duplicates, low confidence,
   uncategorised), pinned to the top. Switch to **All** for every headline. Change a section with one click on its
   **ECO / INT / IND / QUA** box; the boxes work like radio buttons, so the old tick clears. Fix headlines and
   F&O tags; untick **Include** for anything you are dropping. The table shows every row at once, so the page
   keeps its place after each change.
   - **Possible Duplicates:** **Keep Left** or **Keep Right** unticks Include on the other headline (nothing is
     deleted); **Keep Both** stops flagging that pair.
   - The classifier's section is a suggestion. `low_confidence` flags the ones worth a second look.
   - Nothing is ever put in ECO by default.
4. **Order:** the standard order is applied automatically. Pick a section, then drag a headline by its ⋮⋮ handle
   or use the arrows (⤒ ⤓ move to the top or bottom of its tier group; ↑ ↓ step one place and cross into the next
   group at its edge). Click a headline to move it to a position number, another section or another tier.
   The whole section is shown at once in compact rows (about 20 headlines in 700px), so you can judge each
   headline against the rest. The preview shows the section exactly as it will export.
5. **Save Draft** (top right) whenever you stop. It shows an error if nothing has been added yet. A colleague can then open the same date and click **Load saved version**.
6. **Export:** all checks must pass. Then copy the text into the Apps Script as today.
   - Click **Finalise and save** to record the day in past rundowns (`history.csv`) and `review_log.csv`.

### Two people on the same day
Drafts are stored per date. If both of you save the same date, the second save is stopped
with **Someone else saved this date** and asks whether to load theirs or overwrite.
Nothing is silently lost.

## How sections and order are decided
- **Section:** a classifier trained on `data/history.csv` (your past rundowns). It retrains every time it runs,
  so each finalised day improves it. It needs no API key and no outside service.
  Tested on 1,012 past headlines, leaving out one day at a time: 83% correct overall
  (ECO 88%, INT 86%, IND 77%, QUA 94%). That is before the fixed rules below.
- **Tier (order block):** keyword lists in `[tier_keywords]` of `rundown_config.toml`.
  Add a word there when a headline keeps landing in `other`.

## Rules the tool applies

| Rule | Where to change it |
|---|---|
| QUA = results of NSE F&O companies only. Other results go to IND with the `results_not_fno` flag, and you can move them back by hand | `[rules]`, F&O list |
| SEBI / IRDAI / NSE / BSE / MSCI → IND, top tier | `[rules] ind_regulator_terms` |
| Order: tier, then F&O names first, then the order you added them | `[tiers]` |
| Results heading: `QUARTERLY RESULTS - Q<n> <year>`, the quarter being reported on the rundown date. Editable in the sidebar | `[quarter] year_style` |
| Every relevant headline stays: no limits per section | — |
| Duplicates and links sent in the last 3 days are flagged, never removed | `[app]`, `[cleaning]` |

Quarter mapping (`quarter_end` style):
- Jul–Sep → Q1 of the same year
- Oct–Dec → Q2
- Jan–Mar → Q3 of the previous year
- Apr–Jun → Q4

## Light and dark mode
Open the app menu (⋮, top right) → **Settings** → **Theme** and choose Light, Dark or the system setting.
Widget colours and fonts are set in `.streamlit/config.toml`; the rest of the look (hairlines, type, the note
sheet) comes from `core/ui.py`, following `DESIGN.md`. After switching theme, the custom parts pick up the new
colours on your next click. Fonts (Newsreader, IBM Plex Sans, IBM Plex Mono) load from Google Fonts; if that is
blocked, the app falls back to standard fonts and works the same.

## Data and compliance
- The repo holds public headlines and links only: no client names, recipients, holdings or trades.
- The app produces text. Delivery stays with the Apps Script and your approval.
- Headlines are processed inside the app only; nothing is sent to an AI service.
- Every section and order is yours to confirm before export.

## Tests
Run them by hand from **Actions → Tests → Run workflow**; commits do not trigger them. The tests cover:
- quarter labels
- headline clean-up and duplicate detection
- F&O matching
- the classifier, the fixed rules and the tier keywords, including the no-history case
- ordering, export format and validation, using the defects found in past emails
- GitHub storage conflicts
- the news window, NSE holidays and source fetching
- the UI helpers (escaping of feed text, link safety, theme tokens)
- a run of the whole app, tab by tab, against a stand-in for Streamlit
