"""GitHub email notices for the WC6 Replay dashboard (run in the GitHub Action; a notice problem never fails the update).

Three issues, each mentioning the owner so GitHub emails them:
- "WC6 Replay plan out of date": a tracked workflow was edited / unpublished, or sends not in the plan are going out.
- "WC6 Replay: workflow not on the dashboard yet": a workflow that looks like this campaign (name says Replay / Seg N, or
  created on/after Dec 19; published or draft) isn't in config.json. Never counted until PJ confirms the segment.
- "WC6 Replay update failed" (python3 -I scripts/plan_notice.py --failed): the Action run failed, so the page keeps the
  last good numbers. Closed again by the next successful run.

Open + list changed -> a comment (another email). Same list as last time -> nothing (no repeat emails 4 times a day).
Problem gone -> the issue is closed with a note. Only workflow names go into issues; no contact data.
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = "pj807"
T_PLAN = "WC6 Replay plan out of date"
T_NOD = "WC6 Replay: workflow not on the dashboard yet"
T_FAIL = "WC6 Replay update failed"
RUN = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"


def gh(*a):
    r = subprocess.run(["gh", *a], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    return r.stdout


def open_issue(title):
    rows = json.loads(gh("issue", "list", "--state", "open", "--search", f'"{title}" in:title',
                         "--json", "number,title,body,comments") or "[]")
    rows = [i for i in rows if i["title"] == title]
    return rows[0] if rows else None


def notice(title, active, body, sig, close_note):
    issue = open_issue(title)
    if not active:
        if issue:
            gh("issue", "close", str(issue["number"]), "--comment", f"{close_note} Run: {RUN}")
            print(f"Closed #{issue['number']} ({title}).")
        else:
            print(f"{title}: nothing to report.")
        return
    body = f"{body}\n\nRun: {RUN}\n<!-- sig:{sig} -->"
    if not issue:
        gh("issue", "create", "--title", title, "--body", body)
        print(f"Opened '{title}' (GitHub emails @{OWNER}).")
        return
    seen = [issue.get("body") or ""] + [c.get("body") or "" for c in issue.get("comments") or []]
    if any(f"<!-- sig:{sig} -->" in s for s in seen):
        print(f"#{issue['number']} already lists this. No new email.")
        return
    gh("issue", "comment", str(issue["number"]), "--body", body)
    print(f"Added the change to #{issue['number']} (GitHub emails @{OWNER}).")


def main():
    if "--failed" in sys.argv:
        notice(T_FAIL, True,
               f"@{OWNER} the WC6 Replay dashboard update failed, so the page keeps the last good numbers and will show "
               f"\"Data out of date\" once the update is 45 minutes late. Open the run for the reason (GHL error, short data, "
               f"a sent count that went down, or the privacy scan). The next scheduled run tries again; this issue closes itself when one works.",
               "failed", "")
        return
    D = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
    notice(T_FAIL, False, "", "", "The update ran successfully again.")
    pc = D.get("plan_check") or {}
    items = pc.get("items") or []
    notice(T_PLAN, bool(pc.get("stale")),
           f"@{OWNER} the WC6 Replay dashboard found changes in GoHighLevel since the plan was read "
           f"(folder \"{pc.get('folder')}\"). What's left and some counts may be too low until the plan is re-read.\n\n"
           + "\n".join(f"- {i['text']}" for i in items)
           + f"\n\nPlan last read {pc.get('read_label')}. To update, use **⧉ Copy update command** on the page and paste it into Claude Code.",
           "|".join(sorted(i["text"] for i in items)),
           f"Plan re-read (last read {pc.get('read_label')}). The warning is cleared on the page.")
    nd = (D.get("not_on_dashboard") or {}).get("items") or []
    ch = {"sms": "Text", "email": "Email"}
    notice(T_NOD, bool(nd),
           f"@{OWNER} these GoHighLevel workflows look like part of the WC6 Replay campaign but aren't on the dashboard yet "
           f"(published or draft). Their sends aren't counted until you confirm the segment.\n\n"
           + "\n".join(f"- **{i['name']}** · {i['status']} · created {i['created_label']} · suggested: "
                       f"{i.get('suggested_label') or 'segment unclear'}, {ch.get(i.get('suggested_ch'), 'channel unclear')}" for i in nd)
           + "\n\nTo add them, use **⧉ Copy update command** in the amber box on the page and paste it into Claude Code. "
             "Claude will ask which segment each one is (never guessed).",
           "|".join(sorted(i["id"] + ":" + str(i["status"]) for i in nd)),
           "Every replay workflow is on the dashboard (or excluded) now.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:   # a notice problem must never fail the update
        print(f"::warning title=Notice not sent::{e}")
        sys.exit(0)
