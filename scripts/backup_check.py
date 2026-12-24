"""Backup for the 4 daily updates (run by .github/workflows/backup-check.yml). Tests: python3 -I scripts/backup_check.py --test

For the latest update time (config.json -> update_times_et): if data.json isn't fresh 30 minutes later, start "Daily refresh";
if it still isn't fresh 30 minutes after that, start it once more. Never more than twice per update time, and never while an
update is already running. Fresh = the page's own rule: data from 45 minutes before the update time or later.
The 1am backup stops at 2:50am ET: from 3am ET a run would set the new day's report, which is the 7am update's job.
"""
import json, os, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json")))
ET = ZoneInfo(CFG["display_timezone"])
LEAD, STEP, MAX_TRIES, MAX_WAIT = timedelta(minutes=45), timedelta(minutes=30), 2, timedelta(minutes=35)


def at(day, hm):
    h, m = map(int, hm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ET)


def slots(now):
    d, last = now.astimezone(ET).date(), at(datetime.fromisoformat(CFG["report_end"]).date(), "07:00")
    return [s for s in sorted(at(d + timedelta(days=k), hm) for k in (-1, 0, 1) for hm in CFG["update_times_et"]) if s <= last]


def decide(now, generated, tries, running):
    """('run' | 'wait' | 'done', moment to look again, reason). tries = start times of "Run workflow" runs, oldest first."""
    S = slots(now)
    past = [s for s in S if s <= now]
    nxt = next((s for s in S if s > now), None)
    idle = ("wait", nxt + STEP, "next check") if nxt else ("done", None, "no more updates planned")
    if not past:
        return idle
    s = past[-1]
    end = at(s.date(), "02:50") if s.hour == 1 else (nxt - LEAD if nxt else s + timedelta(hours=5))
    if generated >= s - LEAD:
        return (idle[0], idle[1], f"the {s:%-I:%M %p} ET update is in")
    if now >= end:
        return (idle[0], idle[1], f"too late to back up the {s:%-I:%M %p} ET update")
    mine = [t for t in tries if t >= s + STEP]
    if len(mine) >= MAX_TRIES:
        return (idle[0], idle[1], f"already tried {MAX_TRIES} times for {s:%-I:%M %p} ET")
    due = max(s + STEP * (len(mine) + 1), mine[-1] + STEP if mine else s)
    if due >= end:
        return (idle[0], idle[1], f"too late to back up the {s:%-I:%M %p} ET update")
    if now < due:
        return "wait", due, f"waiting on the {s:%-I:%M %p} ET update"
    if running:
        return "wait", now + timedelta(minutes=5), "an update is running"
    return "run", None, f"no fresh data for {s:%-I:%M %p} ET: backup {len(mine) + 1} of {MAX_TRIES}"


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True, check=True, cwd=ROOT).stdout


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main():
    while True:
        sh("git", "fetch", "-q", "--depth=1", "origin", "main")
        gen = ts(json.loads(sh("git", "show", "FETCH_HEAD:data.json"))["generated_at"])
        runs = json.loads(sh("gh", "run", "list", "--workflow", "daily-refresh.yml", "--limit", "20", "--json", "event,status,createdAt"))
        now = datetime.now(timezone.utc)
        what, when, why = decide(now, gen, sorted(ts(r["createdAt"]) for r in runs if r["event"] == "workflow_dispatch"),
                                 any(r["status"] != "completed" for r in runs))
        print(f"{now.astimezone(ET):%b %-d, %-I:%M %p} ET · data from {gen.astimezone(ET):%b %-d, %-I:%M %p} ET · {what}: {why}", flush=True)
        if what == "run":
            sh("gh", "workflow", "run", "daily-refresh.yml", "--ref", "main")
            print("Started Daily refresh.", flush=True)
            time.sleep(60)
        elif what == "done" or when - now > MAX_WAIT:
            return
        else:
            time.sleep(max(5, (when - now).total_seconds() + 5))


def test():
    n = 0
    def t(s): return datetime.fromisoformat(s).replace(tzinfo=ET)
    def ck(name, got, want):
        nonlocal n
        if got != want:
            raise SystemExit(f"FAIL {name}: {got} != {want}")
        n += 1
    D = "2026-12-25 "
    for hm, a, b in (("01:00", "01:30", "02:00"), ("07:00", "07:30", "08:00"), ("13:00", "13:30", "14:00"), ("19:00", "19:30", "20:00")):
        s = t(D + hm); old = s - timedelta(hours=3); T1, T2 = t(D + a), t(D + b); m = timedelta(minutes=1)
        ck(hm + " waits for :30", decide(T1 - m, old, [], False)[:2], ("wait", T1))
        ck(hm + " first backup", decide(T1, old, [], False)[0], "run")
        ck(hm + " not while running", decide(T1, old, [], True)[0], "wait")
        ck(hm + " fresh: nothing", decide(T1, s - timedelta(minutes=40), [], False)[0:2][1] > T2, True)
        ck(hm + " waits for second", decide(T1 + 5 * m, old, [T1], False)[:2], ("wait", T2))
        ck(hm + " second backup", decide(T2, old, [T1], False)[0], "run")
        ck(hm + " never a third", decide(T2 + 35 * m, old, [T1, T2], False)[0], "wait")
        ck(hm + " earlier manual run isn't a try", decide(T1, old, [s - timedelta(hours=2)], False)[0], "run")
    ck("late check still helps", decide(t(D + "09:10"), t(D + "01:10"), [], False)[0], "run")
    ck("1am backup never after 2:50am", decide(t(D + "03:20"), t("2026-12-24 22:00"), [], False)[0], "wait")
    ck("last report is backed up", decide(t("2027-01-03 07:30"), t("2027-01-03 01:10"), [], False)[0], "run")
    ck("then it stops", decide(t("2027-01-03 13:30"), t("2027-01-03 07:10"), [], False)[0], "done")
    ck("and stays stopped", decide(t("2027-01-05 07:30"), t("2027-01-03 07:10"), [], False)[0], "done")
    print(f"Backup check: all {n} checks passed.")


if __name__ == "__main__":
    test() if "--test" in sys.argv else main()
