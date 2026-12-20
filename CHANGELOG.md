# Changelog

The version only changes when the page itself changes. Daily data refreshes keep the same version.
New features go up a minor number (1.1, 1.2). Fixes go up a patch number (1.0.1).
The "What's new" panel on the page reads `changelog.json`, so update both files together.

## v1.0 · WarriorCon 6 Replay dashboard · Dec 20, 2026

- **New dashboard** for the WC6 Replay campaign (first sends Dec 19, 2:00 PM ET), copied from the WC6 KPI dashboard (v1.8): same look, same sections in the same order, same daily report, same 4-a-day schedule, safety checks and privacy scan. The WC6 KPI dashboard, its repo and its Action were not changed.
- **Segment switch:** All / Seg 1 (WC6 ticket holders, 341) / Seg 2 (One Pivot, no WC6, 108) / Seg 3 (general database, 230,037). Tiles, the by-segment tables, sign-ups, the chart and the message list follow it. A new segment in `config.json` gets its own button, table, card and report line.
- **Tiles:** Replay sign-ups · Emails (sent, opened) · Texts (sent, delivered) · Clicks (email + text). They follow the date filter too.
- **Replay sign-ups** (30-day free trial, then $95/month): contacts whose `wc6_home_study_course` tag was added since the first send. Split by segment plus "not in a segment". Seg 1 links to the One Pivot app, so it shows "Sign-ups happen in the app — not tracked". No revenue tile yet ($0 billed until mid-January).
- **Texts:** sent, delivered and not delivered from each text's status in the conversation history, split into GHL's Texas SMS safeguard vs carrier / other. Text link clicks (redirects wc-replay1/2/3) show "pending" until the key has the `funnels/redirect.readonly` permission.
- **Message by message:** one row per email or text step, matched by GHL step ID.
- **What's left + auto-detect:** the plan is read from the folder "2.0 - New Campaign". Each run flags edited workflows, new replay workflows, email sends from steps not in the plan, and replay texts that don't match a planned step (amber box + GitHub notice).
- Garrett's report is ready by 7:00am ET (8:00pm Manila) every day until Jan 3 (covering Jan 2).
