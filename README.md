# Daily Rundown Engine v2

Builds the Daily Rundown from article links. It fetches headlines, cleans them,
shortens links, assigns sections and orders them, then checks everything and
exports the text you paste into the Apps Script. **It never sends anything.**

Everything runs in the cloud (Streamlit Community Cloud + GitHub). Nothing is
installed on your work computer.

## How it fits together

| Piece | Where | What it does |
|---|---|---|
| `app.py` + `core/` | Streamlit Cloud, deployed from the code branch | The app |
| `collector/` + `.github/workflows/collect.yml` | GitHub Actions, 05:47 IST Mon–Fri | Collects candidate headlines into `data/candidates/<date>.json` |
| `data` branch | Same repo | Everything the app writes: drafts, `history.csv`, `review_log.csv`, F&O list, aliases, candidates |
| `rundown_config.toml` | Code branch | Sections, tiers, publisher tags, triggers, users. Edit in GitHub; the app redeploys |

App data lives on its own branch. Saving a draft therefore never triggers a redeploy,
and the code history stays clean.

Daily flow: **1 Add articles → 2 Review → 3 Order → 4 Export → paste into the Apps Script.**

## One-time setup (about 45 minutes, browser only)

### Step 1 – Put the code on GitHub
1. Unzip `rundown-engine.zip` on your computer.
2. In your existing repo on github.com, open the branch menu, type `v2` and choose **Create branch: v2**.
   Your current app keeps running from `main` while you test this one.
3. On branch `v2`, choose **Add file → Upload files**. Drag in **everything inside** the unzipped folder,
   including the `.github` and `.streamlit` folders. Then click **Commit changes**.
   - If GitHub skips the `.github` folder, use **Add file → Create new file**. Type
     `.github/workflows/collect.yml` as the name, paste in the file's contents, and repeat for `tests.yml`.
4. Open the **Actions** tab. The **Tests** workflow should run and go green.
   If Actions is disabled, enable it on that tab.

### Step 2 – GitHub token for the app
1. Go to github.com → your avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Fill in:
   - Name: `rundown-engine`
   - Expiry: up to 1 year (put a calendar reminder to renew it)
   - Repository access: **Only select repositories →** this repo
   - Permissions: **Contents: Read and write**. Nothing else.
3. Copy the token. You will paste it once, in Step 4.

### Step 3 – Gemini API key
1. In Google AI Studio, choose **Get API key → Create API key**.
2. Check the model list there and note the current Flash model name.
   The default in `rundown_config.toml` is `gemini-3.8-flash`.

### Step 4 – Deploy on Streamlit Community Cloud
1. On share.streamlit.io, choose **Create app → Deploy from GitHub**. Set:
   - Repo: this repo
   - Branch: `v2`
   - Main file: `app.py`
2. Under **Advanced settings**:
   - Python: 3.12
   - Secrets: paste the block below, filled in

   ```toml
   GITHUB_TOKEN = "github_pat_..."
   GITHUB_REPO = "your-username/your-repo"
   DATA_BRANCH = "data"
   GEMINI_API_KEY = "..."
   GEMINI_MODEL = "gemini-3.8-flash"
   ```
3. Deploy. On first start the app creates the `data` branch. Check that it now appears in your repo's branch list.
4. Go to **App settings → Sharing** and make the app private.
   Invite Vedang (and anyone else) by email. Only invited people can open it.

### Step 5 – Load reference data (Admin tab)
1. **F&O list:** download NSE's permitted lot size file (CSV), the same file your `Lot Sizes` master comes from.
   Upload it and click **Save F&O list**. Re-upload it whenever NSE changes the F&O list.
2. **Aliases:** review the starter list and click **Save aliases**.
   Add short names whenever a headline names an F&O company in a way the tool doesn't recognise.
   Example: `Mahindra & Mahindra Fin,M&MFIN`.
3. **Past rundowns:** upload `Daily_Rundown_labelled_Jul-Dec_2026.csv` and click **Merge into history**.
   These past headlines become the examples Gemini learns your sections from.

### Step 6 – Turn on the collector
1. Open **Actions → Collect rundown candidates → Run workflow**, choose branch `v2`, and run it once by hand.
2. When it finishes, the app's **Add articles** tab shows today's candidates.
3. If the push step fails, go to **Settings → Actions → General → Workflow permissions** and set **Read and write**.
4. Scheduled runs only start after `v2` is merged into the default branch (Step 8).
   Until then, run it by hand when you want candidates.

### Step 7 – Run both versions side by side for a week
Build each rundown in v2 and compare it with what you would have sent.
- **Before the first real send:** paste v2's export into the Apps Script on a test run.
  The results heading is now `QUARTERLY RESULTS - Q2 2026:`. If your Apps Script looks for
  exact heading text, it needs updating to match.
- **Compare exports:** check that v2's export has the same layout as your current Streamlit output:
  heading line, then a headline line and a link line per item, with a blank line between sections.

### Step 8 – Switch over
Open a pull request from `v2` into `main` and merge it. Then point the Streamlit app at `main`
(App settings → General) and delete the old app.

## Daily use
1. **Prepared by:** pick your name. Check the date.
2. **Add articles:**
   - Tick candidates from the collector and click **Add selected**, and/or
   - Paste links (Telegram picks, TabCopy) and click **Fetch headlines**.
   - Links that are blocked or paywalled get the `action_required` flag. Type their headline on the Review tab.
3. **Review:** fix sections, headlines and F&O tags; untick anything you are dropping.
   - Anything Gemini couldn't place shows as `UNCATEGORIZED` with the real error. It is never put in ECO by default.
4. **Order:** the standard order is applied automatically. Drag to adjust, or drag between sections.
5. **Save draft** whenever you stop. A colleague can then open the same date and click **Load saved version**.
6. **Export:** all checks must pass. Then copy the text into the Apps Script as today.
   - Click **Finalise and save to GitHub** to record the day in `history.csv` and `review_log.csv`.

### Two people on the same day
Drafts are stored per date. If both of you save the same date, the second save is stopped
with **Someone else saved this date** and asks whether to load theirs or overwrite.
Nothing is silently lost.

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

## Data and compliance
- The repo holds public headlines and links only: no client names, recipients, holdings or trades.
- The app produces text. Delivery stays with the Apps Script and your approval.
- Treat Gemini output as a suggestion. Every section and order is yours to confirm before export.

## Tests
`python -m pytest -q` runs on every push (Actions → Tests). The tests cover:
- quarter labels
- headline clean-up and duplicate detection
- F&O matching
- classification with a mocked Gemini, including the error path
- ordering, export format and validation, using the defects found in past emails
- GitHub storage conflicts
- the collector
