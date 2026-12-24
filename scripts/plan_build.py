"""Build plan.json (the replay send plan) from a read-only Chrome plan read (scripts/plan_read_chrome.js).

Usage:
  python3 -I scripts/plan_build.py data/raw/<date>_plan-read.json            # dry run: shows what would change
  python3 -I scripts/plan_build.py data/raw/<date>_plan-read.json --write    # writes plan.json
  ... --write --new <workflow-id>=<seg>:<email|sms>:"<label>"               # adds a workflow PJ labelled to config.json

Every email/text step in a known workflow becomes a plan row, matched later by its step ID (emails) or its text (texts).
Each step's date comes from the wait step(s) before it; a step with no wait sends on enrollment (the campaign start).
A wait this script can't read prints CHECK BY HAND: fix the date in plan.json by hand.
Workflows in the folder that aren't in config.json (and aren't excluded) are listed for PJ to label. Never guessed.
"""
import collections, json, os, re, sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH, PLAN_PATH = os.path.join(ROOT, "config.json"), os.path.join(ROOT, "plan.json")
CFG = json.load(open(CFG_PATH))
ET = ZoneInfo(CFG["display_timezone"])
MSG = ("email", "sms")


def norm(s):
    return " ".join((s or "").lower().split())


def ordered(templates):
    """Steps in run order: follow parentKey/next links from the first step; fall back to 'order'."""
    by_id = {t["id"]: t for t in templates}
    nxt = {t["id"]: t.get("next") for t in templates}
    has_parent = {n for n in nxt.values() if n}
    starts = [t for t in templates if t["id"] not in has_parent]
    if len(starts) == 1:
        out, cur, seen = [], starts[0]["id"], set()
        while cur and cur in by_id and cur not in seen:
            seen.add(cur); out.append(by_id[cur]); cur = nxt.get(cur)
        if len(out) == len(templates):
            return out
    return sorted(templates, key=lambda t: t.get("order") or 0)


DATE_RX = re.compile(r"(20\d\d-\d\d-\d\d)(?:[T ](\d\d:\d\d))?")


def wait_moment(a):
    """(date 'YYYY-MM-DD' in ET, 'HH:MM' ET or None) from a wait step's attributes, or None if it can't be read."""
    if a.get("type") == "specific_date" and isinstance(a.get("specificDate"), str) and re.match(r"20\d\d-\d\d-\d\d$", a["specificDate"]):
        # "Wait until date/time" (GHL builder): date + 12-hour clock, in the workflow's timezone (ET for this campaign;
        # the step names say "... AM ET" and are cross-checked below)
        h = a.get("specificTimeHour")
        if isinstance(h, int):
            h = h % 12 + (12 if str(a.get("specificTimePeriod", "")).upper() == "PM" else 0)
            return a["specificDate"], f"{h:02d}:{int(a.get('specificTimeMinute') or 0):02d}"
        return a["specificDate"], None
    blob = json.dumps(a)
    tz = ZoneInfo(a.get("timezone") or a.get("timeZone") or CFG["display_timezone"]) if isinstance(a.get("timezone") or a.get("timeZone"), str) else ET
    # epoch milliseconds (GHL sometimes stores the wait-until moment this way)
    for k in ("startAfter", "dateTime", "date", "waitUntil", "value"):
        v = a.get(k)
        if isinstance(v, (int, float)) and v > 1.6e12:
            t = datetime.fromtimestamp(v / 1000, timezone.utc).astimezone(ET)
            return t.date().isoformat(), t.strftime("%H:%M")
        if isinstance(v, dict):
            r = wait_moment(v)
            if r:
                return r
    m = DATE_RX.search(blob)
    if not m:
        return None
    d, hm = m.group(1), m.group(2)
    if not hm:
        t = re.search(r'"(?:time|hour)"\s*:\s*"?(\d{1,2}:\d\d)', blob)
        hm = t.group(1).zfill(5) if t else None
    if hm and m.group(0).endswith("Z") is False and tz is not ET:
        t = datetime.fromisoformat(f"{d}T{hm}").replace(tzinfo=tz).astimezone(ET)
        d, hm = t.date().isoformat(), t.strftime("%H:%M")
    return d, hm


def is_test(name):
    """TEST workflows (test sends to PJ/Garrett only) are never campaign sends: by name as well as by ID."""
    return bool(re.match(r"\s*test\b", name or "", re.I))


MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def name_date(name, near):
    """'Email - Dec 21 - Seg 1' -> '2026-12-21' (year from the nearest date to 'near')."""
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{1,2})\b", name or "", re.I)
    if not m:
        return None
    y = int(near[:4])
    cands = [f"{yy}-{MON[m.group(1).lower()]:02d}-{int(m.group(2)):02d}" for yy in (y - 1, y, y + 1)]
    return min(cands, key=lambda c: abs((datetime.fromisoformat(c) - datetime.fromisoformat(near)).days))


def build(read, cfg):
    known = {w["id"]: w for w in cfg["workflows"]}
    excluded = cfg["excluded"]
    wfs, check, unknown, dropped = [], [], [], collections.Counter()
    start_et = datetime.fromisoformat(cfg["campaign_start_utc"].replace("Z", "+00:00")).astimezone(ET)
    for f in read.get("folder", []):
        if f.get("type") == "directory":
            unknown.append((f["id"], f["name"], "a sub-folder (not read)"))
            continue
        if f["id"] in known or f["id"] in excluded or is_test(f.get("name")):
            continue
        w = read["workflows"].get(f["id"]) or {}
        msgs = [t for t in w.get("templates", []) if t["type"] in MSG]
        unknown.append((f["id"], f["name"], f"{f.get('status')}, {len(msgs)} email/text steps "
                        f"({', '.join(sorted({t['type'] for t in msgs})) or 'none'}), created {w.get('createdAt', '?')[:10]}"))
    for wid, meta in known.items():
        w = read["workflows"].get(wid)
        if not w:
            check.append(f"{meta['label']} ({wid}) wasn't in the read: not in the folder any more?")
            continue
        steps, date, hm, on_enroll = [], start_et.date().isoformat(), start_et.strftime("%H:%M"), True
        for t in ordered(w["templates"]):
            a = t.get("attributes") or {}
            if t["type"] in ("wait", "wait_until", "event_start_date", "go_to") or "wait" in (t["type"] or ""):
                r = wait_moment(a)
                if not r:
                    check.append(f"CHECK BY HAND: {w['name']} · wait step '{t['name']}' — couldn't read its date: {json.dumps(a)[:300]}")
                    date, hm = None, None
                else:
                    date, hm = r[0], r[1] or hm
                on_enroll = False
                continue
            if t["type"] not in MSG:
                continue
            if meta.get("retired_after") and date and date > meta["retired_after"]:
                dropped[meta["label"]] += 1   # replaced by another workflow from the next day on
                continue
            row = {"id": t["id"], "name": t["name"], "ch": t["type"], "date": date, "time": hm, "on_enroll": on_enroll}
            nd = name_date(t["name"], date or start_et.date().isoformat())
            if nd and date and nd != date:
                check.append(f"CHECK BY HAND: {w['name']} · step '{t['name']}' — its name says {nd}, its wait step says {date}.")
            if t["type"] == "email":
                row["subject"] = a.get("subject") or ""
            else:
                body = a.get("body") or a.get("message") or ""
                row["text"] = " ".join(body.split())[:160]
                row["key"] = norm(body)[:50]
                code = re.search(r"wc-[a-z0-9]+(?:-[a-z0-9]+)*", body, re.I)
                row["code"] = code.group(0).lower() if code else None
            if t["type"] != meta["ch"]:
                check.append(f"{w['name']}: step '{t['name']}' is {t['type']}, but the workflow is labelled {meta['ch']} (emails and texts live in separate workflows).")
            steps.append(row)
        keys = collections.Counter(x["key"][:25] for x in steps if x.get("key"))
        for x in steps:
            if x.get("key") and keys[x["key"][:25]] > 1 and not x.get("code"):
                check.append(f"CHECK BY HAND: {w['name']} · '{x['name']}' has no link code and starts like another text: texts may be matched to the wrong day.")
        wfs.append({"id": wid, "name": w["name"], "label": meta["label"], "seg": meta["seg"], "ch": meta["ch"],
                    "version": w.get("version"), "updated_at": w.get("updatedAt"), "status": w.get("status"), "steps": steps})
    for lab, n in dropped.items():
        print(f"{lab}: {n} later steps left out (retired; replaced by another workflow)")
    plan = {"read_at_utc": read["read_at_utc"], "folder_id": read.get("folder_id"), "folder_name": read.get("folder_name"),
            "folder_ids": sorted(f["id"] for f in read.get("folder", [])), "workflows": wfs}
    return plan, check, unknown


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    read = json.load(open(args[0]))
    cfg = json.load(open(CFG_PATH))
    write = "--write" in args
    for a in args:
        if a.startswith("--new"):
            continue
    news = [args[i + 1] for i, a in enumerate(args) if a == "--new" and i + 1 < len(args)]
    segs = {s["key"] for s in cfg["segments"]}
    for n in news:
        m = re.match(r"([0-9a-f-]{36})=([a-z0-9_]+):(email|sms):(.+)$", n)
        if not m:
            raise SystemExit(f"--new must look like <workflow-id>=<seg>:<email|sms>:\"<label>\", got {n}")
        wid, seg, ch, label = m.groups()
        if seg not in segs:
            raise SystemExit(f"Segment '{seg}' isn't in config.json → segments. Add the new segment there first.")
        if wid not in {w['id'] for w in cfg["workflows"]}:
            cfg["workflows"].append({"id": wid, "seg": seg, "ch": ch, "label": label.strip('"')})
    plan, check, unknown = build(read, cfg)
    old = json.load(open(PLAN_PATH)) if os.path.exists(PLAN_PATH) else {"workflows": []}
    oldsteps = {s["id"]: (w["id"], s) for w in old.get("workflows", []) for s in w["steps"]}
    print(f"Plan read {read['read_at_utc']} · folder '{read.get('folder_name')}' · {len(read.get('folder', []))} workflows in it")
    for w in plan["workflows"]:
        print(f"\n{w['label']} · {w['name']} · v{w['version']} · {w['status']}")
        for s in w["steps"]:
            tag = "" if s["id"] in oldsteps else "  NEW"
            when = f"{s['date']} {s['time'] or '?'} ET" + (" (on enrollment)" if s["on_enroll"] else "")
            print(f"  {s['ch']:5} {when:32} {s.get('subject') or s.get('text', '')[:70]}{tag}")
    gone = [s for sid, (_, s) in oldsteps.items() if sid not in {x['id'] for w in plan['workflows'] for x in w['steps']}]
    for s in gone:
        print(f"  REMOVED since last read: {s['ch']} {s['date']} {s.get('subject') or s.get('text', '')[:60]}")
    if unknown:
        print("\nIn the folder but not labelled (ask PJ: Seg 1 / 2 / 3 / new segment, or exclude — never guess):")
        for wid, name, what in unknown:
            print(f"  {wid}  {name}  · {what}")
    for c in check:
        print("! " + c)
    if not write:
        print("\nDry run: nothing written. Add --write to save plan.json" + (" and config.json." if news else "."))
        return
    json.dump(plan, open(PLAN_PATH, "w"), indent=1)
    if news:
        json.dump(cfg, open(CFG_PATH, "w"), indent=2)
        print("config.json updated with the new workflow(s).")
    print(f"plan.json written: {sum(len(w['steps']) for w in plan['workflows'])} steps in {len(plan['workflows'])} workflows.")


if __name__ == "__main__":
    main()
