# Changelog

The version only changes when the page itself changes. Daily data refreshes keep the same version.
New features go up a minor number (1.1, 1.2). Fixes go up a patch number (1.0.1).
The "What's new" panel on the page reads `changelog.json`, so update both files together.

## v1.2 · Seg 3 on 1.13 / 1.14 · Dec 24, 2026

- **Seg 3 moved to new workflows:** from Dec 24, Seg 3 emails come from 1.14 (reachable contacts only) and texts from 1.13. Dec 20 – 23 numbers from 1.11 / 1.12 are unchanged.
- **No double counting:** 1.11 / 1.12's later steps are gone from What's left. If either is published again, or men get the same text twice, the amber box and a GitHub issue say so.
- **Sign-ups:** Seg 1 men who have the replay tag now show in the table and report, so the rows add up to the total. Sign-ups tagged all at once are pointed out, since their real day may be earlier.

## v1.1.2 · Text matching fix · Dec 22, 2026

- Texts are matched by each step's own link code alone, so editing a text's wording never drops it. GHL gives no step ID on a text.
- False "Plan out of date" fixed: an old WC6 text (link wc-day26) was flagged because the contact code in its link happened to contain "wC6". Links are no longer searched for words, and other campaigns' links are ignored.
- An unmatched text keeps the amber flag, which now names the segment it went to.

## v1.1.1 · Send times in 12-hour ET · Dec 20, 2026

- Message by message shows send times as 9:00 AM ET / 2:00 PM ET (was 09:00 / 14:00).

## v1.1 · Dec 20 – 29 sends + out-of-date flags · Dec 20, 2026

- **Dec 20 – 29 sends added:** workflows 1.7 – 1.12 (Seg 1/2/3 × Email/Text), 10 sends each, read from GHL step by step (wait-until date + time, cross-checked with the step names). Last send found: Dec 29, 7:00 AM ET. Plan: 66 steps in 12 workflows.
- **Draft sends:** steps in a Draft workflow show "Draft — not sending yet" in What's left and the report, never as missed sends or "plan out of date".
- **Data out of date banner** (top of the page): shown when the newest data is older than the last scheduled update (1/7am, 1/7pm ET) and that update is 45+ minutes late, or when today's 7am ET update didn't happen. Shows the last update in ET. The report strip (Ready to send / Not updated yet / Out of date) is unchanged.
- **Failed run → GitHub issue** "WC6 Replay update failed" tagging @pj807; closed by the next good run.
- **Not on the dashboard yet:** every run lists workflows whose name says Replay or Seg 1/2/3, or that were created on/after Dec 19 (published or draft). Any not in `config.json` → amber box (name, status, created, suggested segment) + GitHub issue tagging @pj807 + copy-paste update command. Never counted until PJ confirms the segment. TEST workflows are left out by ID (6bb11b51, 9151ab55, ac1282a2) and by name; the old WC5 "2.2 … WC5 Replay Experience" draft is excluded by ID.
- **Text matching** is by link code first (each day has its own wc-replayN-decDD), so two texts that open with the same words (Dec 29 Seg 1 and Seg 3) can't be mixed up. The Dec 25 Seg 1 text has no link and matches by its words.
- **Text clicks** mapped per segment and day from the redirects (pending until the key has `funnels/redirect.readonly`).
- **Seg 3 email reach** note: of 230,037, about 98,600 have email DND on and about 20,500 an invalid email (account-wide read-only counts), so ~110,000 were reachable and 108,487 got the email.

## v1.0 · WarriorCon 6 Replay dashboard · Dec 20, 2026

- **New dashboard** for the WC6 Replay campaign (first sends Dec 19, 2:00 PM ET), copied from the WC6 KPI dashboard (v1.8): same look, same sections in the same order, same daily report, same 4-a-day schedule, safety checks and privacy scan. The WC6 KPI dashboard, its repo and its Action were not changed.
- **Segment switch:** All / Seg 1 (WC6 ticket holders, 341) / Seg 2 (One Pivot, no WC6, 108) / Seg 3 (general database, 230,037). Tiles, the by-segment tables, sign-ups, the chart and the message list follow it. A new segment in `config.json` gets its own button, table, card and report line.
- **Tiles:** Replay sign-ups · Emails (sent, opened) · Texts (sent, delivered) · Clicks (email + text). They follow the date filter too.
- **Replay sign-ups** (30-day free trial, then $95/month): contacts whose `wc6_home_study_course` tag was added since the first send. Split by segment plus "not in a segment". Seg 1 links to the One Pivot app, so it shows "Sign-ups happen in the app — not tracked". No revenue tile yet ($0 billed until mid-January).
- **Texts:** sent, delivered and not delivered from each text's status in the conversation history, split into GHL's Texas SMS safeguard vs carrier / other. Text link clicks (redirects wc-replay1/2/3) show "pending" until the key has the `funnels/redirect.readonly` permission.
- **Message by message:** one row per email or text step, matched by GHL step ID.
- **What's left + auto-detect:** the plan is read from the folder "2.0 - New Campaign". Each run flags edited workflows, new replay workflows, email sends from steps not in the plan, and replay texts that don't match a planned step (amber box + GitHub notice).
- Garrett's report is ready by 7:00am ET (8:00pm Manila) every day until Jan 3 (covering Jan 2).
