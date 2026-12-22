---
name: "Daily Rundown Engine"
description: "Editorial briefing desk for one operator on an Indian equities sales-trading desk, with broadsheet page-one discipline in light and dark modes."
---

# DESIGN.md: Daily Rundown Engine

A briefing desk for one operator. It reads 17 sources, hides noise, groups reworded stories, sorts into four sections, sets a deliberate reading order, and produces one plain-text note. It never sends anything. Design for a person who has about 25 minutes before 07:00 and must trust every number on screen.

## 1. Brand and editorial character
- Voice: a broadsheet's page-one discipline inside a research workspace. Calm, exact, unhurried.
- The headline is the hero. Chrome recedes; the story text carries the page.
- Density is a feature (140+ candidates a day), but only one density per screen. Rank by type size and ink, never by decoration.
- Tone of copy: plain, precise, no exclamation marks, no emoji, no marketing language. Counts are stated, never celebrated.
- Compliance posture: the UI never implies advice or recommendation. No "top", "best", "must-read", "hot" or "trending" anywhere.

## 2. Color system
Light is the default. Dark is a full peer, not an inversion.

Surfaces (light / dark)
- bg.page: #F7F5F0 / #0F1115
- bg.panel: #FFFFFF / #161A21
- bg.sunken (table header, inputs): #F0EDE6 / #1B2028
- bg.selected row: #EEF1F9 / #1C2438
- border.hairline (1px): #E2DED5 / #262B35
- border.strong (section rules, focus): #CFC9BC / #3A4150

Ink
- ink.1 (headlines, values): #16181D / #ECEAE5
- ink.2 (body, labels): #4A4F5A / #B4B8C0
- ink.3 (metadata, captions): #7A7F8A / #8A909B
- ink.4 (disabled, placeholders): #A3A7AF / #5C626D

Action
- primary (one per card): #1D3B8B / #8FB0FF, text on primary #FFFFFF / #0F1115
- focus ring: 2px primary, 2px offset

Category accents. Used only as a 3px left rule on a section's block, a 6px dot, or the section code text. Never as a fill.
- ECO #1F5F5B / #5FB3AC
- INT #8A3B2C / #D98A78
- IND #8A6A1F / #D1B15F
- QUA #5B3F7A / #B79AD6
- Uncategorised: ink.3 with a dashed 1px outline

Status (text and 6px dot, tinted background at 8% only on banners)
- fresh (fetched under 2 h ago): #2F7D4F / #6CC38F
- stale (2 h or more): #A66A12 / #E0A44A
- included in note: #2F7D4F / #6CC38F
- excluded or hidden: ink.3
- error / blocks export: #A32D2D / #F08A8A
- warning: #A66A12 / #E0A44A
- info: primary

Relevance is shown as a 48x3px bar in ink.2 on a hairline track. Fill length is the score (0 to 1). Never colour it red/amber/green. A score is "unknown" at exactly 0.5 until 150 skipped headlines exist; show "n/a" in that case.

```yaml
colors:
  light:
    bg-page: "#F7F5F0"
    bg-panel: "#FFFFFF"
    bg-sunken: "#F0EDE6"
    bg-selected: "#EEF1F9"
    border-hairline: "#E2DED5"
    border-strong: "#CFC9BC"
    ink-1: "#16181D"
    ink-2: "#4A4F5A"
    ink-3: "#7A7F8A"
    ink-4: "#A3A7AF"
    primary: "#1D3B8B"
    on-primary: "#FFFFFF"
    eco: "#1F5F5B"
    int: "#8A3B2C"
    ind: "#8A6A1F"
    qua: "#5B3F7A"
    fresh: "#2F7D4F"
    stale: "#A66A12"
    error: "#A32D2D"
    warning: "#A66A12"
    banner-info: "#EEF1F9"
    banner-warning: "#FBF5EB"
    banner-error: "#F9EFEF"
    banner-fresh: "#EFF7F2"
  dark:
    bg-page: "#0F1115"
    bg-panel: "#161A21"
    bg-sunken: "#1B2028"
    bg-selected: "#1C2438"
    border-hairline: "#262B35"
    border-strong: "#3A4150"
    ink-1: "#ECEAE5"
    ink-2: "#B4B8C0"
    ink-3: "#8A909B"
    ink-4: "#5C626D"
    primary: "#8FB0FF"
    on-primary: "#0F1115"
    eco: "#5FB3AC"
    int: "#D98A78"
    ind: "#D1B15F"
    qua: "#B79AD6"
    fresh: "#6CC38F"
    stale: "#E0A44A"
    error: "#F08A8A"
    warning: "#E0A44A"
    banner-info: "#192033"
    banner-warning: "#262015"
    banner-error: "#29171A"
    banner-fresh: "#15241C"
```

## 3. Typography
- Headlines and note voice: Newsreader (400, 500, 600), optical size on.
- UI: IBM Plex Sans (400, 500, 600).
- Data: IBM Plex Mono (400, 500), tabular figures for every timestamp, count, score, F&O symbol and link.

Scale (px / line height)
- Page title: Newsreader 600, 28 / 34
- Card title: IBM Plex Sans 600, 15 / 20
- Story headline in lists: Newsreader 500, 16 / 22
- Story headline in note preview: Newsreader 400, 17 / 26
- Body and controls: Plex Sans 400, 14 / 20
- Labels (Title Case): Plex Sans 500, 12 / 16, ink.2
- Captions and metadata: Plex Sans 400, 12 / 16, ink.3
- Data: Plex Mono 400, 12.5 / 16

Measure: headlines in lists wrap at 68ch (about 640px). The note preview column is 60ch (about 560px). Never let a headline run the full table width.
Case: Title Case for tabs, buttons, field labels and card titles (the owner's decision). Sentence case for captions, messages and help text. Section headings inside the exported note stay ALL CAPS because that is the export text.

```yaml
typography:
  page-title:
    fontFamily: "Newsreader"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 34px
  card-title:
    fontFamily: "IBM Plex Sans"
    fontSize: 15px
    fontWeight: 600
    lineHeight: 20px
  story-headline:
    fontFamily: "Newsreader"
    fontSize: 16px
    fontWeight: 500
    lineHeight: 22px
  note-preview:
    fontFamily: "Newsreader"
    fontSize: 17px
    fontWeight: 400
    lineHeight: 26px
  note-heading:
    fontFamily: "Newsreader"
    fontSize: 17px
    fontWeight: 600
    lineHeight: 26px
  body-md:
    fontFamily: "IBM Plex Sans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
  label-md:
    fontFamily: "IBM Plex Sans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
  caption:
    fontFamily: "IBM Plex Sans"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 16px
  data:
    fontFamily: "IBM Plex Mono"
    fontSize: 12.5px
    fontWeight: 400
    lineHeight: 16px
  stat-numeral:
    fontFamily: "IBM Plex Mono"
    fontSize: 22px
    fontWeight: 400
    lineHeight: 28px
```

## 4. Spacing, grid and density
- Unit: 4px. Use 4, 8, 12, 16, 24, 32, 48.
- Canvas 1440. Left rail 256px, hairline right border. Main area padding 40px sides, 32px top. Content width about 1104px.
- Cards: bg.panel, 1px hairline, 6px radius, 20px padding, 24px between cards. No shadows. Elevation is a border and a surface step, nothing else.
- Table rows: 56px for two-line headlines, 44px for one line. Row separators are hairlines. No zebra.
- Per screen limits: one primary button per card, at most 6 figures in the stat strip, at most one banner at a time, at most 2 chip styles.
- Each tab opens with one thing to do. Fetch: set the window and fetch. Review: fix what is flagged. Order: set the sequence. Export: clear the checks.

```yaml
spacing:
  unit-1: 4px
  unit-2: 8px
  unit-3: 12px
  unit-4: 16px
  unit-5: 20px
  unit-6: 24px
  unit-8: 32px
  unit-10: 40px
  unit-12: 48px
  rail: 256px
  note-sheet: 560px
rounded:
  none: 0px
  sm: 4px
  DEFAULT: 6px
  md: 6px
  full: 9999px
motion:
  state-change:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-out
  disclosure:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## 5. Components and flows

Page frame
- Top: page title "Rundown for Tue, 13 Oct 2026" in Newsreader, section counts as quiet text (ECO 12 · INT 6 · IND 14 · QUA 9 · Uncategorised 0) with the section dot, and Save Draft aligned right.
- Below: a full-width four-step tab bar with an underline for the active tab: 1. Fetch and Add, 2. Review, 3. Order, 4. Export. Active tab keeps ink.1 and a 2px primary underline. No pills.

Left rail (admin, quiet)
- Prepared By (name, Change User), Rundown Date, Results Quarter, Draft status, Reference Data (F&O List, Past Rundowns, Company Aliases, each with last update, download, replace), Holidays. Labels in 12px Title Case. Sections divided by hairlines, collapsed by default.

News window
- One horizontal strip inside a card: From Date, From Time, a 1px 16px arrow rule, To Date, To Time, Span (read-only mono), Reset to Default (secondary), Fetch Headlines (primary). Default and Custom shown as plain text next to the card title, not a coloured badge.
- Arrow is vertically centred on the inputs, never on the labels.

Fetch summary and source controls
- Replace metric cards with one stat strip: six figures in a single ruled row, mono numerals at 22px, labels beneath at 12px. Figures: Sources Read, Headlines Found, In Window, To Review, Hidden as Noise, Grouped Together.
- Under it, one line: who fetched, time, window, and age ("Fetched by Vishal Jambhale at 05:42 IST (3 h 20 min ago)"). At 2 h or more the line takes the stale colour with a one-sentence prompt to fetch again.
- Clear Fetched List is a text-weight secondary button at the right of the card title. It opens an inline confirmation row, never a modal.
- Source Details is a disclosure listing 17 sources with group (All Sections, International, Company News), route (own feed or Google News), count, and any error as a plain line. Sources are configured in the repo; do not draw per-source on/off switches.

Relevance and noise controls
- Show Hidden Headlines is a single toggle with a count. When on, hidden rows appear in ink.3 with a "Hidden Because" line, using the app's real reasons: Not a news article; Outside the business, markets and economy sections; Investment call or analyst view; Technical or chart-based stock list; Domestic index move or market update; Live update or price ticker; Off-topic; Too short to be a headline; Low relevance score.
- Relevance is the bar plus a mono score. Header tooltip: "How closely the headline matches what made past rundowns. Improves as days are finalised."

Category filters
- A single segmented control: All, ECO, INT, IND, QUA, Uncategorised, each with a count. Selections persist across filters, shown by "N selected across all filters".

Candidate rows
- Columns: Add (checkbox), Section (code in accent ink), Headline (Newsreader), Source with "Also in 2" when grouped, Published (mono), Relevance, F&O (mono symbol), Note, Link.
- Selected rows take bg.selected. Grouped stories expand inline to list other sources, preferred source first.
- Footer bar, sticky: "7 selected across all filters", Clear Selection, Add 7 Selected (primary).
- Add Links by Hand is a collapsed card.

Review
- Editable table: Include, Section, Tier, Headline, F&O, Flags, Confidence, Short Link, Source Link. Flags are plain mono words (suffix_removed, possible_duplicate, low_confidence, action_required, google_news_link, sent_recently), not colour chips, except action_required, which uses the error colour.
- Actions: Categorise N Remaining, Re-categorise All. Possible Duplicates is a disclosure with a similarity percentage.

Order (the deliberate reading order)
- A section switcher (ECO, INT, IND, QUA, Uncategorised) with counts, and Reset to Standard Order at the right.
- Two columns, 7 : 3. Left: the section's headlines grouped under tier subheads in the standard order (Trade & Diplomacy, Policy & Budget, Macro Data, RBI & Liquidity, States, Other for ECO). Each row has a drag handle, position number in mono, headline, F&O symbol, and move controls (top, up, down, bottom) that appear on hover and selection. Selected row shows a 3px primary rule.
- Right: Selected Headline card (position "3 of 9", section, tier, Move to Position, Move to Section, Tier) and a Preview card showing the exact export text for that section.
- If the drag list cannot load, show the app's fallback: a warning line and a position-number table.

News note preview and export
- Left of centre column of 560px on a bg.panel sheet with a 1px border, Newsreader. The note is shown exactly as exported: title line, a blank line, then each section heading in ALL CAPS with a colon, headline line, tinyurl line.
- Validation panel above or beside it: "Fix these before exporting:" followed by plain bullets (uncategorised items, missing headline, publisher suffix, link not matching tinyurl pattern, duplicate links). When clear: "All checks passed."
- Actions: Download Clean Text, Download Reference Text (secondary), Finalise and Save (primary). Copy guidance beside them: "Copy this into the Apps Script as before. Nothing is sent from this app."
- Uncompiled state: the sheet is shown with a dashed border and the text "No note yet. Add and categorise headlines first."

States
- Empty (nothing fetched): "Nothing fetched for this date yet. Check the news window and select Fetch Headlines."
- Empty (filtered): "No headlines to show. Everything here is already in today's list, or the filter hides it."
- Closed day: full-width info banner, "Sun, 27 Dec 2026 is a weekend. No rundown is sent on this day."
- Loading: a thin 2px primary progress line under the tab bar plus text "Reading 17 sources…". Table rows show 3 skeleton lines in bg.sunken, no shimmer.
- Partial failure: warning line, "2 source route(s) could not be read. Other sources are unaffected. Details under Source Details."
- Save failure: error line with the reason; nothing partial is hidden.
- Local mode: warning in the rail, "Local mode: GITHUB_TOKEN not set, nothing is saved to GitHub."

## 6. Do and don't
Do
- One accent hue (primary) plus four category inks. Everything else is ink on paper.
- 1px hairlines for every division. A surface step for raised areas.
- Mono for every number that can change. Right-align numerals.
- Keep every control labelled with a verb or a noun, in Title Case.
- Show status with text first, a 6px dot second.
- Give disabled controls ink.4 text and an explanation in a tooltip.

Don't
- No gradients, glows, glassmorphism, neon, or coloured shadows.
- No drop shadows beyond one 0 1px 0 hairline-colour underline.
- No metric cards with big coloured numbers, icons or trend arrows.
- No emoji, mascots, illustrations, or decorative icons. Icons are 16px line icons, used only for drag, move, disclosure, download.
- No pill or badge clutter: at most two chip styles per screen, none inside table rows except the section code.
- No red/amber/green relevance. No "AI", "smart", "insights" or sparkle wording.
- No modals for confirmation, no toasts that vanish before they can be read.
- No per-source switches, no shuffle button, no team or client toggle. The app has none.
- No centred body text. No headline set in sans. No all-caps UI labels (only the exported section headings).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
- **Tabs** → `@components/tabs.html` — `tabs-horizontal`, `tabs-with-icon`
