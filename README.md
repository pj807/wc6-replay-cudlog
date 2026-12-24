# WarriorCon 6 Replay campaign dashboard

A one-page scoreboard for the WC6 Replay campaign: the replay emails and texts to three segments, and replay sign-ups
(WC6 Home Study: 30-day free trial, then $95/month). First sends Dec 19, 2026, 2:00 PM ET; planned sends run to **Jan 2**.

Built as a copy of the WC6 KPI dashboard (v1.8, `assets/code/wc6-kpi-dashboard/`): same look, sections, daily report,
schedule, safety checks and privacy scan. The WC6 KPI dashboard, its repo and its Action were not changed.

| Segment | Who | Contacts | Email workflow | Text workflow | Link |
|---|---|---|---|---|---|
| Seg 1 | WC6 ticket holders | 341 | 1.0, 1.7 | 1.1, 1.8 | One Pivot app (App Store); text link wc-replay1 |
| Seg 2 | One Pivot subscribers, no WC6 | 108 | 1.2, 1.9 | 1.3, 1.10 | warriorcon6.com/on-demand#invitation; wc-replay2 |
| Seg 3 | General database | 230,037 | 1.4, 1.11 (to Dec 23), 1.14 (from Dec 24) | 1.5, 1.12 (to Dec 23), 1.13 (from Dec 24) | warriorcon6.com/on-demand#invitation; wc-replay3 |

All in the GHL folder **"2.0 - New Campaign"** (Wake Up Warrior sub-account). 1.0 – 1.5 sent Dec 19, 2:00 PM ET; 1.7 – 1.12 send Dec 20 (9:30 AM ET) to Dec 29 (7:00 AM ET), one email + one text per
segment per day, links wc-replayN-decDD. 1.6 (auto-remove buyers) and the TEST workflows send nothing to the campaign and are left out. Workflow IDs are in `config.json`; step IDs in `plan.json`.

## How it updates

- **4 times a day:** the GitHub Action "Daily refresh" puts fresh numbers on the page by 7am, 1pm, 7pm and 1am Eastern
  (7am ET = 8pm Manila). Each run starts 45 minutes early (11:15, 17:15, 23:15, 05:15 UTC). If a pull stops, it waits 3 minutes and tries once more.
- **Backup:** if an update hasn't produced fresh data 30 minutes later (1:30am, 7:30am, 1:30pm, 7:30pm ET), the Action "Backup check" starts it again,
  and once more 30 minutes after that. GitHub starts timed runs late, so it looks about every 10 minutes and can itself be late.
  It stops by itself after the Jan 3, 7:00 AM ET report.
- **Any time:** on GitHub, Actions tab → Daily refresh → Run workflow.
- **From your Mac:** `./refresh.sh` in this folder (`FULL=1 ./refresh.sh` re-reads every text since Dec 19).

Each update reads GHL (read-only, Keychain key `ghl-wuw-kpi` / secret `GHL_TOKEN`), runs the privacy scan, and publishes
`data.json`, `summary.json` and `report.txt`. If GHL errors, returns short data, or a sent count goes down, the run stops and the page keeps the last good numbers.

**Garrett's report** is set by the first run of each Pacific day (the 7am ET run) and stays fixed until the next morning.
Its "To date" lines run through the end of yesterday. The page shows "✓ Ready to send" once today's 7am update has arrived.

## Turning it off

After the **Jan 3, 7:00 AM ET report** (which covers Jan 2, the last planned day), disable the Action:

```
gh workflow disable "Daily refresh" -R pj807/wc6-replay-cudlog
```

## How the numbers work

- **Emails** (1.0, 1.2, 1.4): GHL's per-step email statistics, matched by **workflow step ID**, never by subject (the TEST
  workflow uses the same subjects). Rates are out of delivered; bounces out of sent. The workflow's own total is read too:
  if it's higher than its planned steps, the extra sends show as a "Not in the plan yet" row in that segment until the plan is re-read.
- **Emails per day:** GHL gives email numbers per step, not per day, so sends are counted from run to run: new sends since
  the last update go to the day of that update. The Dec 19/20 split of the first emails was read once from the message export.
  For a date range, opens/clicks/unsubs/bounces count only emails with 95%+ of their sends inside it (same as WC6).
- **Texts** (1.1, 1.3, 1.5): each text's status in the conversation history (message export), matched to its plan step by
  the step's **own link code** (one per step), so rewording a text never drops it. GHL's message records carry no workflow or
  step ID (checked Dec 22), so the link code stands in for it; the Dec 25 Seg 1 text has no link and matches by its opening words.
  Texts with another campaign's link (wc-dayNN etc.) are ignored. Check: `python3 -I scripts/test_text_match.py`. Not GHL's SMS Stats panel, which under-counts failures. **Not delivered** = failed + undelivered, split into
  **GHL's Texas SMS safeguard** and **carrier / other**. Opt-outs = a STOP reply within 24 hours. Each run re-reads the last 3 days.
- **Text clicks:** the click counts on the GHL redirects wc-replay1/2/3 (direct 301s, totals only, not tied to people).
  **Pending:** the read-only key needs the GHL permission `funnels/redirect.readonly` (HTTP 401 today). Add it with PJ's OK;
  the next run fills the numbers in with no code change.
- **Replay sign-ups:** contacts whose `wc6_home_study_course` tag was added since Dec 19, 2:00 PM ET (Weston's checkout adds
  it; there is no GHL order). The tag had 0 contacts before the send.
  - **Date:** GHL gives no tag-added date. The sign-up day is the first time the 3.0 access email ("How to open your
    WarriorCon 6 Home Study", sent when the tag is added) went to that man. Without one, the first update that saw the tag
    (the 7am update counts it for the day before). The page says which method dated how many.
  - **Segment:** the replay emails/texts the man got (the segments don't overlap). None = "not in a segment".
  - **Seg 1** links to the One Pivot app, so its sign-ups happen in the app and aren't tracked ("not tracked" on the page).
  - **Cross-check:** the 3.0 access email's send count is shown next to it (it includes 2 test sends on Dec 19).
  - **Team/test contacts** are left out by email address. The list is kept OUT of the repo: GitHub secret `TEAM_TEST_EMAILS`
    and `data/raw/team_test_emails.txt` on the Mac (comma or line separated). A local run prints every tagged contact in the
    Terminal (never in the GitHub log) so PJ can confirm.
  - $0 is billed until the 30-day trials end (from mid-January), so there's no revenue tile yet.
- **Seg 3** includes about 857 contacts tagged spam. They're noted, not removed.
- **Men reached** (top strip): per segment, the most men any single email or text reached (delivered), added up. A floor.
- **Summary rules** (`config.json` → `summary_rules`): Headline = sign-ups yesterday. Win = the segment with the best email
  click rate (100+ delivered). Watch = the number furthest past its red line (`thresholds`), naming the main cause of text
  failures when one is half or more.

## What's left and the plan auto-detect

`plan.json` is the send plan, read from GHL in Chrome (read-only GETs). Runs never change it. Each step's date comes from
the wait step before it; a step with no wait sends on enrollment (Dec 19, 2:00 PM ET). A step counts as sent at 10+ sends.

**Every run** checks, through the official API, and flags:

- **Plan out of date** (amber box in What's left + GitHub issue "WC6 Replay plan out of date" tagging @pj807): a planned workflow
  edited after the plan was read (new steps, e.g. the Jan 2 sends, show up this way), or unpublished after being live;
  email sends from a step not in the plan; replay texts that fit no planned step (the flag names the segment they went to); a planned send that hasn't gone
  out 3 hours after its time (published workflows only).
- **Not on the dashboard yet** (amber box at the top + GitHub issue "WC6 Replay: workflow not on the dashboard yet" tagging @pj807):
  any workflow whose name says Replay or Seg 1/2/3, **or** that was created on/after Dec 19, published **or draft**, that
  isn't in `config.json` → `workflows` or `excluded`. Shows name, status, created date and a suggested segment from its name.
  Never counted until PJ confirms the segment. TEST workflows are left out by ID and by any name starting with "TEST".
  The official API has no folders, so this is by name/date; the Chrome re-read checks the folder itself.
- **Replaced workflows** (`config.json` → `retired_after`: 1.11 and 1.12, Draft since Dec 24): the plan keeps their steps up to that day only.
  If one is published again (its ~230,000 contacts are still parked in it), or 10+ men get the same text twice, it's flagged as double sends.
- **Drafts:** steps of a workflow that's still Draft show "Draft — not sending yet" (never "missed"). Numbers start when contacts are enrolled.

### Data out of date + failed runs

- The page shows a red **Data out of date** banner when the newest data is older than the last scheduled update
  (1am / 7am / 1pm / 7pm ET) and that update is 45+ minutes late, or today's 7am ET update didn't happen. It shows the last update in ET.
- The report strip still says ✓ Ready to send / Not updated yet / Out of date (7am ET run only).
- A failed run opens (or comments on) the GitHub issue **"WC6 Replay update failed"** tagging @pj807. The next good run closes it.

### Re-read the WC6 Replay plan (what Claude Code does for "Re-read the WC6 Replay plan: …")

Read-only in GHL. Never create or change anything there.

1. `git pull`. Look at `data.json` → `plan_check.items`.
2. Start `python3 -I scripts/plan_receive.py data/raw/<YYYY-MM-DD>_plan-read.json` in the background (port 8766).
3. In Chrome (WUW profile), open `https://app.gohighlevel.com/v2/location/BDeGaczWUBVqlvyWoI7l/automation/workflows`.
   Check the domain, the location ID and the sub-account name "Wake Up Warrior". Run `scripts/plan_read_chrome.js` in the javascript tool.
   It lists the folder "2.0 - New Campaign" and reads every workflow's steps.
4. `python3 -I scripts/plan_build.py data/raw/<read>.json` (dry run). It prints every step with its date and lists
   workflows in the folder that aren't labelled. **For each new one, tell PJ its name, ID, steps and first send date and
   ask which segment it belongs to (Seg 1 / 2 / 3 / new segment) or whether to exclude it. Don't guess.**
   A new segment needs an entry in `config.json` → `segments` first (it then gets its own button, table, card and report line).
5. `python3 -I scripts/plan_build.py data/raw/<read>.json --write [--new <id>=<seg>:<email|sms>:"<label>"]`. Fix any
   CHECK BY HAND line in `plan.json` by hand. To exclude a workflow, add it to `config.json` → `excluded`.
6. `python3 -I scripts/privacy_scan.py plan.json config.json`, commit, push, then `gh workflow run "Daily refresh" -R pj807/wc6-replay-cudlog`.
   Confirm the warning cleared and report the new "X left of Y" per segment and the next send.

## Files

| File | What it is |
|---|---|
| `index.html` | The page |
| `data.json` | Every number the page shows, per day (Pacific days). Totals only. |
| `summary.json` | The morning snapshot (Garrett's numbers) |
| `report.txt` | Garrett's report, the same text as the Copy button |
| `config.json` | Segments, workflows, folder watch, sign-up rule, thresholds, summary rules |
| `plan.json` | The send plan (steps, dates), from the Chrome read |
| `changelog.json` / `CHANGELOG.md` | Version history ("What's new" reads `changelog.json`) |
| `scripts/pull.py` | Reads GHL and builds the data files |
| `scripts/privacy_scan.py` | The privacy check |
| `scripts/plan_read_chrome.js`, `plan_receive.py`, `plan_build.py` | The plan re-read |
| `scripts/plan_notice.py` | The GitHub issue for the plan check |
| `.github/workflows/daily-refresh.yml` | The Action |
| `data/raw/` | Private, never published (`.gitignore`): plan reads, the email backfill, `state.json` |

## Keeping it private

- Totals only on the page, in the repo and in the report. **No per-person IDs, hashed or not**, in any published file.
  The only per-person state (when a sign-up was first seen) is `data/raw/state.json`: gitignored on the Mac, and kept
  between GitHub runs in the Action cache (not public).
- The privacy scan blocks emails, phone numbers, keys, contact-ID-shaped strings and hash-like IDs, before every push and in every run.
- The page has `noindex` and `robots.txt` blocks search engines. Anyone with the link can still open it, so don't share it.

## Versions

Page changes bump `PAGE_VERSION` in `index.html` plus `changelog.json` and `CHANGELOG.md`. Data refreshes don't.
