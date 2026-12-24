"""WC6 Replay campaign dashboard: reads GHL (read-only) and writes data.json, summary.json and report.txt.

Totals only: no names, emails, phone numbers or contact IDs (hashed or not) are ever written to a published file.
The only per-person state (when a sign-up was first seen, for sign-ups GHL can't date) lives in data/raw/state.json,
which is gitignored and kept between GitHub runs in the Action cache.

- Emails: GHL per-step email stats, matched by workflow step ID (plan.json), never by subject. The workflow's own total
  is read too, so sends from steps added after the last plan read still count (row "not in the plan yet").
- Texts: the conversation message export (the real status of every text; GHL's SMS Stats panel under-reports),
  matched to plan steps by each step's own link code (GHL gives no step ID on a text). Not delivered = failed + undelivered, split into GHL's Texas SMS safeguard
  and carrier / other.
- Sign-ups: contacts with the wc6_home_study_course tag (Weston's checkout adds it). Dated by the 3.0 access email.

If GHL errors, returns short data, or a number goes down, the run stops and the page keeps the last good numbers.
"""
import collections, hashlib, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date as Date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
CFG = json.load(open(os.path.join(ROOT, "config.json")))
PLAN = json.load(open(os.path.join(ROOT, "plan.json")))
TZ = ZoneInfo(CFG["timezone"])            # "yesterday" = midnight to midnight Pacific (same as WC6)
ET = ZoneInfo(CFG["display_timezone"])    # every time shown is Eastern
LOC = CFG["location_id"]
BASE = "https://services.leadconnectorhq.com"
TH, SR, SAFE, SU = CFG["thresholds"], CFG["summary_rules"], CFG["safety"], CFG["signups"]
SEGS = CFG["segments"]
SEG = {s["key"]: s for s in SEGS}
START_UTC = CFG["campaign_start_utc"]
ON_ACTIONS = bool(os.environ.get("GITHUB_ACTIONS"))
REPORT_FORMAT = 1
STOP_WORDS = {"stop", "stopall", "stop all", "unsubscribe", "cancel", "end", "quit", "optout", "opt out", "revoke"}
KEEP = "Nothing published; the page keeps the last good numbers."
FLAGS = []
RETIRED = {w["id"]: w for w in CFG["workflows"] if w.get("retired_after")}   # replaced workflows: must stay Draft
BATCH_MIN, BATCH_GAP_S = 5, 60   # 5+ sign-ups tagged under a minute apart = added together, so the day may not be the sign-up day


def log(*a):
    print(*a, flush=True)


def norm(s):
    return " ".join((s or "").lower().split())


def token():
    if os.environ.get("GHL_TOKEN"):
        return os.environ["GHL_TOKEN"].strip()
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", "ghl-wuw-kpi", "-w"], capture_output=True, text=True)
        return r.stdout.strip() or None
    except FileNotFoundError:
        return None


class Refused(Exception):
    pass


class ShortRead(Exception):
    pass


def where(path):   # no IDs in the public run log
    return re.sub(r"/[A-Za-z0-9-]{16,}", "/…", path)


class API:
    def __init__(self, tok):
        self.tok = tok

    def req(self, method, path, params=None, body=None, version="2021-07-28", soft=False):
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode() if body is not None else None
        for i in range(6):
            r = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Bearer " + self.tok, "Version": version, "Accept": "application/json",
                "Content-Type": "application/json", "User-Agent": "wc6-replay-kpi/1.0"})
            try:
                with urllib.request.urlopen(r, timeout=180) as resp:
                    return json.loads(resp.read() or b"{}")
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    time.sleep(3 * (i + 1)); continue
                if soft and e.code in (401, 403, 404, 422):
                    raise Refused(e.code)
                if e.code in (401, 403):
                    raise SystemExit(f"Stopped: GoHighLevel refused the key (HTTP {e.code}) on {where(path)}. "
                                     f"The GHL_TOKEN secret may be expired. {KEEP}")
                raise SystemExit(f"Stopped: GoHighLevel returned HTTP {e.code} on {where(path)}. {KEEP}")
            except urllib.error.URLError:
                time.sleep(3 * (i + 1))
        raise SystemExit(f"Stopped: no answer from GoHighLevel for {where(path)} after 6 tries. {KEEP}")

    def workflows(self):
        return self.req("GET", "/workflows/", {"locationId": LOC}).get("workflows", [])

    def email_stats(self, wf, step=None):
        for attempt in range(3):   # GHL sometimes returns a one-off 404 here
            try:
                s = self.req("GET", f"/emails/locations/{LOC}/campaigns/stats/workflow-campaigns/{wf}",
                             {"subSourceId": step} if step else None, version="v3", soft=True).get("stats", {})
                return {k: int(s.get(k) or 0) for k in ("sent", "delivered", "opened", "clicked", "unsubscribed", "complained", "permanentFail")}
            except Refused as e:
                log(f"  retrying email stats (HTTP {e})")
                time.sleep(5 * (attempt + 1))
        return None

    def export(self, channel, since, until=None, contact=None):
        """Every message of a channel in [since, until) (optionally one contact). Raises ShortRead if GHL returns short."""
        out, cur, total = [], None, None
        while True:
            p = {"locationId": LOC, "channel": channel, "limit": 1000, "startDate": since, "sortOrder": "asc"}
            if until:
                p["endDate"] = until
            if contact:
                p["contactId"] = contact
            if cur:
                p["cursor"] = cur
            r = self.req("GET", "/conversations/messages/export", p)
            ms = r.get("messages", [])
            if total is None and isinstance(r.get("total"), int):
                total = r["total"]
            out += ms
            cur = r.get("nextCursor")
            if not cur or not ms:
                break
        if total is not None and len(out) < total - max(10, 0.005 * total):
            raise ShortRead(f"{channel} export returned {len(out):,} of {total:,} records")
        return [m for m in out if not until or (m.get("dateAdded") or "") < until]

    def contacts_with_tag(self, tag):
        """[{id, email, tags}] for every contact with this tag (contact search is a lookup; it changes nothing)."""
        out, page = [], 1
        while page < 100:
            d = self.req("POST", "/contacts/search", body={"locationId": LOC, "pageLimit": 500, "page": page,
                         "filters": [{"field": "tags", "operator": "eq", "value": tag}]})
            cs = d.get("contacts", [])
            out += [{"id": c["id"], "email": (c.get("email") or "").lower(), "tags": c.get("tags") or []} for c in cs if tag in (c.get("tags") or [])]
            if len(cs) < 500:
                total = d.get("total")
                if isinstance(total, int) and len(out) < total:
                    raise SystemExit(f"Stopped: the {tag} tag search returned {len(out)} of {total} contacts. {KEEP}")
                return out
            page += 1
        return out

    def redirects(self):
        d = self.req("GET", "/funnels/lookup/redirect/list", {"locationId": LOC, "limit": 100, "offset": 0, "search": "wc-replay"}, soft=True)
        return d.get("data", {}).get("data") if isinstance(d.get("data"), dict) else d.get("data") or d.get("redirects") or []


# ---------------------------------------------------------------- helpers
def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def pt_day(s):
    return ts(s).astimezone(TZ).date().isoformat()


def pt_midnight_utc(day):
    d = Date.fromisoformat(day)
    return datetime(d.year, d.month, d.day, tzinfo=TZ).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def day_label(day, weekday=True):
    d = Date.fromisoformat(day)
    return (d.strftime("%a ") if weekday else "") + f"{d.strftime('%b')} {d.day}"


def clock(hm):   # "14:00" -> "2:00 PM ET"
    if not hm:
        return "time not set"
    h, m = map(int, hm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'} ET"


def send_at(day, hm):
    d = Date.fromisoformat(day)
    h, m = map(int, (hm or "00:00").split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=ET)


def et_stamp(t):   # "Dec 20, 7:04am ET"
    t = t.astimezone(ET)
    return f"{t.strftime('%b')} {t.day}, {t.strftime('%-I:%M%p').lower()} ET"


def pct(a, b, nd=1):
    return f"{(100 * a / b if b else 0.0):.{nd}f}"


def fmt(n):
    return f"{int(n):,}"


def pl(n, w):
    return f"{fmt(n)} {w}" + ("" if n == 1 else "s")


def anon(cid):   # only used inside data/raw/state.json (gitignored), never in a published file
    return hashlib.sha256(cid.encode()).hexdigest()[:16]


def team_test_emails():
    raw = os.environ.get("TEAM_TEST_EMAILS") or ""
    p = os.path.join(RAW, "team_test_emails.txt")
    if os.path.exists(p):
        raw += "," + open(p).read()
    return {e.strip().lower() for e in re.split(r"[,\s]+", raw) if "@" in e}


# ---------------------------------------------------------------- plan lookups
STEPS = []          # every planned email/text step, with its workflow's segment
for w in PLAN["workflows"]:
    for s in w["steps"]:
        STEPS.append({**s, "wf": w["id"], "wf_label": w["label"], "seg": w["seg"]})
SUBJ = collections.defaultdict(set)   # normalised subject -> segments (for sign-up segment lookup only)
for s in STEPS:
    if s["ch"] == "email":
        SUBJ[norm(s["subject"])].add(s["seg"])
SMS_BY_CODE = collections.defaultdict(list)
for s in STEPS:
    if s["ch"] == "sms" and s.get("code"):
        SMS_BY_CODE[s["code"]].append(s)
CODE_RX = re.compile(r"wc-replay[a-z0-9-]*", re.I)


def sms_step(body):
    """The plan step a text belongs to. GHL's message records carry no workflow or step ID (checked 2026-12-22), so the
    step's own link code (wc-replayN or wc-replayN-decDD, one per step) stands in for it: rewording a text never drops it.
    The words are only used if two steps ever share a code. A text whose code isn't in the plan is never matched by words.
    Texts with no link (e.g. Dec 25 Seg 1) match only plan steps that have no link, by their opening words, and only
    if exactly one step fits (two Dec 29 texts open with the same words)."""
    t = norm(body)
    m = CODE_RX.search(t)
    if m:
        c = SMS_BY_CODE.get(m.group(0).lower().rstrip("-."), [])
        hits = c if len(c) == 1 else [s for s in c if t.startswith(s["key"][:12])]
        return hits[0] if len(hits) == 1 else None
    hits = [s for s in STEPS if s["ch"] == "sms" and not s.get("code") and s.get("key") and t.startswith(s["key"])]
    return hits[0] if len(hits) == 1 else None


URL_RX = re.compile(r"(?:https?://)?go\.wakeupwarrior\.com/\S*|https?://\S+", re.I)
OTHER_CODE_RX = re.compile(r"go\.wakeupwarrior\.com/wc-(?!replay)[a-z0-9-]+", re.I)   # another campaign's link (wc-dayNN, wc-pmNN, wc-bybNN)
REPLAY_WORDS = re.compile(r"\bwarriorcon 6\b|\bwc6\b|\breplay\b", re.I)


def unplanned_label(m):
    """Label for a workflow text that looks like this campaign but fits no step, or None. Links are removed before looking for
    words: a link's contact code can contain 'wC6' by chance (that raised a false flag on 2026-12-21)."""
    body = m.get("body") or ""
    code = CODE_RX.search(body)
    if code:
        return code.group(0).lower().rstrip("-.")
    if m.get("source") != "workflow" or OTHER_CODE_RX.search(body):
        return None
    words = norm(URL_RX.sub(" ", body))
    return words[:40] if REPLAY_WORDS.search(words) else None


def unplanned_seg(label, contact_seg):
    """Segment of an unmatched text: from its link code (wc-replayN), else from the contact's other replay texts, else None."""
    m = re.match(r"wc-replay(\d)", label)
    k = f"s{m.group(1)}" if m else contact_seg
    return k if k in SEG else None


# ---------------------------------------------------------------- texts
def read_sms_days(api, first_day, last_day, known_days):
    """Texts one Pacific day at a time (GHL's export sometimes skips a page or returns empty, so each day must match
    GHL's own total, and a day that had texts before must not come back empty)."""
    out, d = [], Date.fromisoformat(first_day)
    while d.isoformat() <= last_day:
        a = max(pt_midnight_utc(d.isoformat()), START_UTC)
        b = pt_midnight_utc((d + timedelta(days=1)).isoformat())
        rows = None
        for attempt in range(5):
            try:
                rows = api.export("SMS", a, until=b)
                if not rows and (d.isoformat() < last_day or d.isoformat() in known_days) and attempt < 4:
                    raise ShortRead("export came back empty")
                break
            except ShortRead as e:
                log(f"  texts {d.isoformat()}: {e}; reading again")
                time.sleep(15 * (attempt + 1))
        if rows is None:
            raise SystemExit(f"Stopped: texts for {d.isoformat()} never read completely. {KEEP}")
        out += rows
        log(f"  texts {d.isoformat()}: {len(rows):,} records read")
        d += timedelta(days=1)
    return out


def sms_days(rows):
    """Per plan step, per Pacific day: [sent, delivered, not delivered, Texas-blocked, opt-outs]. Unplanned replay texts by (label, segment)."""
    per = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0, 0, 0, 0]))
    unplanned = collections.Counter()
    last_text = {}   # contact -> (time, step id) of the latest replay text, for STOP replies within 24 hours
    rows = sorted(rows, key=lambda m: m.get("dateAdded") or "")
    contact_seg = {}
    for m in rows:
        if m.get("direction") == "outbound" and m.get("contactId"):
            s = sms_step(m.get("body") or "")
            if s:
                contact_seg[m["contactId"]] = s["seg"]
    for m in rows:
        if m.get("dateAdded", "") < START_UTC:
            continue
        body = m.get("body") or ""
        if m.get("direction") == "outbound":
            s = sms_step(body)
            if not s:
                label = unplanned_label(m)
                if label:
                    unplanned[(label, unplanned_seg(label, contact_seg.get(m.get("contactId"))))] += 1
                continue
            d = pt_day(m["dateAdded"])
            v = per[s["id"]][d]
            v[0] += 1
            st = m.get("status")
            if st in ("delivered", "read"):
                v[1] += 1
            elif st in ("failed", "undelivered"):
                v[2] += 1
                if "texas" in (m.get("error") or "").lower():
                    v[3] += 1
            if m.get("contactId"):
                last_text[m["contactId"]] = (m["dateAdded"], s["id"], d)
        elif m.get("direction") == "inbound" and norm(body) in STOP_WORDS:
            lt = last_text.get(m.get("contactId"))
            if lt and ts(m["dateAdded"]) - ts(lt[0]) <= timedelta(hours=24):
                per[lt[1]][lt[2]][4] += 1
                last_text.pop(m.get("contactId"), None)   # one opt-out per text
    return per, unplanned


def double_texts(rows):
    """{step id: men who got the same planned text twice}, only for steps with 10+ such men. Two workflows share the Seg 3
    link codes (1.12 and 1.13), so this is the only way to see both sending. Counted in memory; no contact is written anywhere."""
    seen = collections.Counter()
    for m in rows:
        if m.get("direction") == "outbound" and m.get("contactId") and m.get("dateAdded", "") >= START_UTC:
            s = sms_step(m.get("body") or "")
            if s:
                seen[(s["id"], m["contactId"])] += 1
    out = collections.Counter(sid for (sid, _), n in seen.items() if n > 1)
    return {sid: n for sid, n in out.items() if n >= CFG["sent_min"]}


def tag_batch(times):
    """The biggest group of sign-ups whose access emails went out under a minute apart, if it's 5+ men; else None."""
    best, cur = [], []
    for t in sorted(times):
        cur = cur + [t] if cur and (ts(t) - ts(cur[-1])).total_seconds() <= BATCH_GAP_S else [t]
        if len(cur) > len(best):
            best = cur
    return {"n": len(best), "day": pt_day(best[0]), "label": et_stamp(ts(best[0]))} if len(best) >= BATCH_MIN else None


# ---------------------------------------------------------------- sign-ups
def signups(api, prev_state, today, yday, first_run_of_day):
    """Totals only. Returns (summary dict, new state). Sign-up day = first 3.0 access email on/after the campaign start;
    without one, the run that first saw the tag (the first run of a Pacific day counts it for the day before)."""
    tagged = api.contacts_with_tag(SU["tag"])
    tests = team_test_emails()
    seen = dict(prev_state.get("signups_seen") or {})
    since = (ts(START_UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    acc = norm(SU["access_subject"])
    out = {"by_day": collections.Counter(), "by_seg": collections.Counter(), "by_day_seg": collections.defaultdict(collections.Counter),
           "dated_by": collections.Counter(), "before_start": 0, "team_tests": 0}
    local_list, access_times = [], []
    for c in tagged:
        if c["email"] in tests:
            out["team_tests"] += 1
            local_list.append(("team test (left out)", c))
            continue
        emails = api.export("Email", since, contact=c["id"])
        texts = api.export("SMS", since, contact=c["id"])
        firsts = sorted(m["dateAdded"] for m in emails if m.get("direction") == "outbound" and norm(m.get("subject")) == acc)
        segs = set()
        for m in emails:
            if m.get("direction") == "outbound" and m.get("dateAdded", "") >= START_UTC:
                segs |= SUBJ.get(norm(m.get("subject")), set())
        for m in texts:
            if m.get("direction") == "outbound" and m.get("dateAdded", "") >= START_UTC:
                s = sms_step(m.get("body"))
                if s:
                    segs.add(s["seg"])
        h = anon(c["id"])
        if firsts and firsts[0] < START_UTC:
            out["before_start"] += 1
            continue
        if firsts:
            day = pt_day(firsts[0]); access_times.append(firsts[0]); out["dated_by"]["access email"] += 1
        else:
            day = seen.get(h) or (yday if first_run_of_day else today)
            out["dated_by"]["first run that saw the tag"] += 1
        seen[h] = day
        seg = sorted(segs)[0] if len(segs) == 1 else "none"
        if len(segs) > 1:
            FLAGS.append("A sign-up got replay messages from more than one segment; counted once, under 'not in a segment'.")
            seg = "none"
        out["by_day"][day] += 1
        out["by_seg"][seg] += 1
        out["by_day_seg"][day][seg] += 1
        local_list.append((f"sign-up {day} · {seg}", c))
    if not ON_ACTIONS and local_list:   # names stay on your Mac: never printed in the public GitHub log
        log("Tagged contacts (local only — check for team/test contacts):")
        for what, c in local_list:
            log(f"  {what:32} {c['email'] or '(no email)'}")
    total = sum(out["by_day"].values())
    acc_stats = api.email_stats(SU["access_workflow"], SU["access_step"]) or {}
    res = {
        "status": "ok", "tag": SU["tag"], "to_date": total,
        "yesterday": out["by_day"].get(yday, 0), "today": out["by_day"].get(today, 0),
        "to_yday": sum(n for d, n in out["by_day"].items() if d <= yday),
        "by_seg": {k: out["by_seg"].get(k, 0) for k in [s["key"] for s in SEGS] + ["none"]},
        "by_seg_yday": {k: sum(c[k] for d, c in out["by_day_seg"].items() if d <= yday) for k in [s["key"] for s in SEGS] + ["none"]},
        "yesterday_by_seg": {k: out["by_day_seg"].get(yday, {}).get(k, 0) for k in [s["key"] for s in SEGS] + ["none"]},
        "by_day": {d: {"n": n, **dict(out["by_day_seg"][d])} for d, n in sorted(out["by_day"].items())},
        "dated_by": dict(out["dated_by"]), "team_tests_left_out": out["team_tests"], "tagged_before_start": out["before_start"],
        "access_emails_sent": acc_stats.get("sent"), "batch": tag_batch(access_times),
    }
    log(f"Sign-ups: {total} to date · {res['yesterday']} yesterday · by segment {res['by_seg']} · team tests left out {out['team_tests']} · "
        f"3.0 access emails sent {res['access_emails_sent']} (cross-check; includes the 2 Dec 19 test sends to PJ and Garrett)")
    return res, {"signups_seen": seen}


# ---------------------------------------------------------------- plan check
def is_test(name):
    """TEST workflows send only to PJ/Garrett: left out by ID (config 'excluded') and by name."""
    return (name or "").strip().upper().startswith(CFG.get("exclude_name_prefix", "TEST").upper())


def suggest(name):
    """Segment and channel a workflow's name points to ('... Seg 2 Text' -> s2, sms). A suggestion for PJ only."""
    m = re.search(r"\bseg(?:ment)?[ -]?([0-9])\b", name or "", re.I)
    seg = f"s{m.group(1)}" if m and f"s{m.group(1)}" in SEG else None
    ch = "sms" if re.search(r"\b(text|sms)\b", name or "", re.I) else "email" if re.search(r"\bemails?\b", name or "", re.I) else None
    return seg, ch


def not_on_dashboard(wfs):
    """Every workflow that could belong to this campaign (name looks like it OR created on/after the campaign start;
    published or draft) and isn't in config.json. Never counted until PJ confirms its segment."""
    known = {w["id"] for w in CFG["workflows"]}
    excluded = set(CFG["excluded"])
    rx = re.compile(CFG["watch_name"], re.I)
    out = []
    for w in sorted(wfs, key=lambda w: w.get("createdAt") or ""):
        if w["id"] in known or w["id"] in excluded or is_test(w.get("name")):
            continue
        if not ((w.get("createdAt") or "") >= CFG["watch_created_since"] or rx.search(w.get("name") or "")):
            continue
        seg, ch = suggest(w.get("name"))
        out.append({"id": w["id"], "name": w.get("name") or "", "status": w.get("status") or "?",
                    "created": w.get("createdAt"), "created_label": et_stamp(ts(w["createdAt"])) if w.get("createdAt") else "?",
                    "suggested_seg": seg, "suggested_label": SEG[seg]["short"] if seg else None, "suggested_ch": ch})
    return out


def check_workflows(api, wfs, email_extra, unplanned_sms, double_texts, step_rows, now):
    items = []
    by_id = {w["id"]: w for w in wfs}
    for pw in PLAN["workflows"]:
        w = by_id.get(pw["id"])
        if not w:
            items.append({"kind": "missing", "id": pw["id"], "name": pw["name"], "text": f"{pw['name']} is no longer in GoHighLevel"})
            continue
        if pw["id"] in RETIRED:   # edits to a retired draft don't matter; publishing it again does (its contacts are still parked in it)
            rt = RETIRED[pw["id"]]
            if w.get("status") == "published":
                n = email_extra.get(pw["id"], 0)
                items.append({"kind": "republished", "id": pw["id"], "name": w["name"], "count": n,
                              "text": f"DOUBLE SENDS RISK: {w['name']} is published again. It was replaced by {rt['replaced_by']} after {day_label(rt['retired_after'], False)}"
                                      + (" and it's sending" if n else "") + ". Set it back to Draft"})
            continue
        newer_v = isinstance(w.get("version"), int) and isinstance(pw.get("version"), int) and w["version"] > pw["version"]
        newer_u = bool(w.get("updatedAt") and pw.get("updated_at") and ts(w["updatedAt"]) > ts(pw["updated_at"]))
        if newer_v or newer_u:
            items.append({"kind": "edited", "id": pw["id"], "name": w["name"],
                          "text": f"{w['name']} was edited on {et_stamp(ts(w['updatedAt']))} after the plan was read (new steps?)"})
        if w.get("status") != "published" and pw.get("status") == "published":
            items.append({"kind": "status", "id": pw["id"], "name": w["name"], "text": f"{w['name']} is now '{w.get('status')}', not published"})
    for wid, n in email_extra.items():
        pw = next(p for p in PLAN["workflows"] if p["id"] == wid)
        items.append({"kind": "unplanned_email", "id": wid, "name": pw["name"],
                      "count": n, "text": f"{pw['name']} is sending emails from a step not in the plan (counted in its segment as 'Not in the plan yet')"})
    for (code, seg), n in sorted(unplanned_sms.items(), key=str):
        to = f"sent to {SEG[seg]['short']}, {SEG[seg]['name']}" if seg else "segment unknown"
        items.append({"kind": "unplanned_sms", "id": None, "name": code, "seg": seg,
                      "count": n, "text": f"Replay texts ({code}) that don't match a planned step are going out, {to} (not counted until the plan is re-read)"})
    for sid, n in sorted(double_texts.items()):
        s = next(x for x in STEPS if x["id"] == sid)
        items.append({"kind": "double_texts", "id": s["wf"], "name": s["wf_label"],
                      "text": f"DOUBLE SENDS: {day_label(s['date'])} text ({SEG[s['seg']]['short']}) went to some men twice. Is a replaced workflow live again?"})
    for r in step_rows:
        if r["status"] == "scheduled" and r.get("date") and not r.get("on_enroll") and now > send_at(r["date"], r.get("time")) + timedelta(hours=3):
            items.append({"kind": "not_sent", "id": r["wf"], "name": r["wf_label"],
                          "count": r["sent"], "text": f"{r['wf_label']} {'email' if r['ch'] == 'email' else 'text'} planned {day_label(r['date'])}, {clock(r.get('time'))} hasn't gone out (under {CFG['sent_min']} sends 3 hours later)"})
    return items


# ---------------------------------------------------------------- main
def main():
    tok = token()
    if not tok:
        raise SystemExit(f"Stopped: no GoHighLevel key found (the GHL_TOKEN secret is missing or empty). {KEEP}")
    api = API(tok)
    now = datetime.now(timezone.utc)
    today = now.astimezone(TZ).date().isoformat()
    yday = (now.astimezone(TZ).date() - timedelta(days=1)).isoformat()
    today_et = now.astimezone(ET).date()
    data_path = os.path.join(ROOT, "data.json")
    prev = json.load(open(data_path)) if os.path.exists(data_path) else None
    state_path = os.path.join(RAW, "state.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    first_run_of_day = bool(prev and prev.get("today") == yday)
    log(f"Run at {et_stamp(now)} · Pacific today {today} · yesterday {yday}")

    wfs = api.workflows()
    if not wfs:
        raise SystemExit(f"Stopped: GoHighLevel returned no workflows at all. {KEEP}")

    prev_msgs = {m["id"]: m for m in (prev or {}).get("messages", [])}
    rows = []

    # ---- emails: per-step stats + the workflow's own total (catches steps added since the plan read)
    email_extra = {}
    for pw in [w for w in PLAN["workflows"] if w["ch"] == "email"]:
        wf_tot = api.email_stats(pw["id"])
        if wf_tot is None:
            raise SystemExit(f"Stopped: GHL wouldn't return email stats for {pw['label']}. {KEEP}")
        step_sum = 0
        for s in pw["steps"]:
            v = api.email_stats(pw["id"], s["id"])
            if v is None:
                raise SystemExit(f"Stopped: GHL wouldn't return stats for {pw['label']} {s['name']}. {KEEP}")
            step_sum += v["sent"]
            rows.append(email_row(pw, s, v, prev_msgs.get(s["id"]), today))
        extra = wf_tot["sent"] - step_sum
        if extra >= CFG["sent_min"]:
            email_extra[pw["id"]] = extra
            ex = {k: wf_tot[k] - sum(r[k2] for r in rows if r["wf"] == pw["id"] for k2 in [MAPK[k]]) for k in MAPK}
            rows.append(email_row(pw, {"id": pw["id"] + ":unplanned", "name": "Not in the plan yet", "date": None, "time": None,
                                       "subject": "Emails from a step added after the last plan read"}, ex, prev_msgs.get(pw["id"] + ":unplanned"), today, unplanned=True))
        log(f"{pw['label']}: workflow sent {fmt(wf_tot['sent'])} · planned steps {fmt(step_sum)}")

    # ---- texts: re-read the last 3 Pacific days (statuses change for a while); older days come from data.json
    have_prev_sms = bool(prev and any(m["ch"] == "sms" for m in prev.get("messages", [])))
    full = os.environ.get("FULL") == "1" or not have_prev_sms
    first = CFG["campaign_start"] if full else max(CFG["campaign_start"], (Date.fromisoformat(today) - timedelta(days=3)).isoformat())
    known_days = {d for m in (prev or {}).get("messages", []) if m["ch"] == "sms" for d in m.get("days", {})}
    log(f"Texts: reading {first} to {today}" + (" (full read)" if full else ""))
    sms_rows = read_sms_days(api, first, today, known_days)
    per, unplanned_sms = sms_days(sms_rows)
    for pw in [w for w in PLAN["workflows"] if w["ch"] == "sms"]:
        for s in pw["steps"]:
            old = (prev_msgs.get(s["id"]) or {}).get("days", {})
            days = {d: v for d, v in old.items() if d < first}
            days.update({d: v for d, v in per.get(s["id"], {}).items()})
            rows.append(sms_row(pw, s, days))
    for (code, seg), n in unplanned_sms.items():
        log(f"! {n} replay texts not matched to a planned step ({code}, {SEG[seg]['short'] if seg else 'segment unknown'})")

    # ---- safety: nothing may go down
    stop = safety_check(prev, rows)
    if stop:
        raise SystemExit(stop)

    wf_status = {w["id"]: w.get("status") for w in wfs}
    for r in rows:
        r["wf_status"] = wf_status.get(r["wf"]) or "missing"
        if r["sent"] >= CFG["sent_min"] or (r.get("unplanned") and r["sent"]):
            r["status"] = "sent"
        elif r["wf_status"] == "draft":
            r["status"] = "draft"     # workflow still Draft: "Draft — not sending yet", never a missed send
        else:
            r["status"] = "scheduled"

    plan_items = check_workflows(api, wfs, email_extra, unplanned_sms, double_texts(sms_rows), rows, now)
    new_wfs = not_on_dashboard(wfs)
    for n in new_wfs:
        log(f"! Not on the dashboard yet: {n['name']} ({n['status']}, created {n['created_label']}) — suggested {n['suggested_label'] or 'segment unclear'}")

    # ---- sign-ups + text clicks
    su, new_state = signups(api, state, today, yday, first_run_of_day)
    clicks = text_clicks(api, prev)

    # ---- totals
    segs = [s["key"] for s in SEGS]
    todate = {k: {"email": etot([r for r in rows if r["seg"] == k and r["ch"] == "email"]),
                  "sms": stot([r for r in rows if r["seg"] == k and r["ch"] == "sms"])} for k in segs}
    to_yday = {k: {"email": etot([r for r in rows if r["seg"] == k and r["ch"] == "email"], upto=yday, whole_rates=True),
                   "sms": stot([r for r in rows if r["seg"] == k and r["ch"] == "sms"], upto=yday)} for k in segs}
    ytot = {k: {"email": etot([r for r in rows if r["seg"] == k and r["ch"] == "email"], only=yday),
                "sms": stot([r for r in rows if r["seg"] == k and r["ch"] == "sms"], only=yday)} for k in segs}
    left = compute_left(rows, now)
    days = day_list(rows, su, today)
    summary = pick_summary(todate, ytot, su, yday)
    t0 = {"signups": su["today"], "emails": sum(r["days"].get(today, 0) for r in rows if r["ch"] == "email"),
          "texts": sum(r["days"].get(today, [0])[0] for r in rows if r["ch"] == "sms")}

    # ---- frozen morning snapshot: the first run of each Pacific day (the 7am ET run) sets Garrett's report
    frozen = (prev or {}).get("frozen") or {}
    if frozen.get("yesterday") != yday or frozen.get("format") != REPORT_FORMAT:
        frozen = {"format": REPORT_FORMAT, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "as_of": et_stamp(now), "yesterday": yday,
                  "yesterday_totals": ytot, "to_yday": to_yday, "left": left, "summary": summary, "clicks": clicks,
                  "signups": {k: su[k] for k in ("to_date", "yesterday", "to_yday", "by_seg_yday", "yesterday_by_seg", "batch")}}
        log("Morning snapshot set: today's report is fixed until tomorrow's 7am run.")
    frozen["report"] = render_report(frozen, today_et)

    start = Date.fromisoformat(CFG["campaign_start"])
    end = Date.fromisoformat(CFG["campaign_end"])
    data = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "as_of": et_stamp(now),
        "today": today, "yesterday": yday, "campaign_start": CFG["campaign_start"], "campaign_end": CFG["campaign_end"],
        "days_to_go": max(0, (end - today_et).days), "update_times_et": CFG["update_times_et"],
        "thresholds": TH, "email_whole_send_share": SR["email_whole_send_share"],
        "segments": [{k: s.get(k) for k in ("key", "name", "short", "contacts", "link", "signups_tracked", "note", "email_note")} for s in SEGS],
        "workflow_links": {w["id"]: f"{CFG['ghl_links']['base']}/automation/workflow/{w['id']}" for w in PLAN["workflows"]},
        "signup_offer": SU["offer"], "price_per_month": SU["price_per_month"], "trial_days": SU["trial_days"],
        "todate": todate, "yesterday_totals": frozen["yesterday_totals"], "messages": rows, "days": days,
        "signups": {k: v for k, v in su.items()}, "text_clicks": clicks, "summary": summary, "left": left,
        "today_so_far": t0,
        "not_on_dashboard": {"count": len(new_wfs), "items": new_wfs, "rule": "name contains Replay / Seg N (or similar), or created on/after "
                             + day_label(CFG["watch_created_since"], False) + "; TEST workflows and 1.6 auto-remove left out"},
        "schedule": {"update_times_et": CFG["update_times_et"], "stale_after_min": CFG.get("stale_after_min", 45)},
        "plan_check": {"stale": bool(plan_items), "items": plan_items, "read_at_utc": PLAN["read_at_utc"],
                       "read_label": et_stamp(ts(PLAN["read_at_utc"])), "folder": CFG["folder"]["name"]},
        "flags": sorted(set(FLAGS)), "frozen": frozen, "report": frozen["report"], "report_as_of": frozen["as_of"],
    }
    for f in [i["text"] for i in plan_items] + FLAGS:
        log("! " + f)
    json.dump(data, open(data_path, "w"), indent=1)
    open(os.path.join(ROOT, "report.txt"), "w").write(frozen["report"] + "\n")
    json.dump({"as_of": frozen["as_of"], "yesterday": yday, "yesterday_totals": frozen["yesterday_totals"], "to_yday": frozen["to_yday"],
               "signups": frozen["signups"], "summary": frozen["summary"]}, open(os.path.join(ROOT, "summary.json"), "w"), indent=1)
    os.makedirs(RAW, exist_ok=True)
    json.dump(new_state, open(state_path, "w"))
    log("Wrote data.json, summary.json, report.txt")


# One-time split of the first emails by Pacific day (read once from the message export on the Mac, Dec 20, totals only).
# Used only when data.json has no days yet for a step; after that, days come from data.json.
_bf = os.path.join(RAW, "email_days_backfill.json")
BACKFILL = json.load(open(_bf)) if os.path.exists(_bf) else {}

MAPK = {"sent": "sent", "delivered": "delivered", "opened": "opened", "clicked": "clicked", "unsubscribed": "unsub",
        "permanentFail": "bounced", "complained": "complaints"}


def email_row(pw, s, v, old, today, unplanned=False):
    """One email step. Sends per Pacific day are counted run to run (GHL gives email numbers per step, not per day):
    new sends since the last run go to the day of this run."""
    days = dict((old or {}).get("days") or BACKFILL.get(s["id"]) or {})
    before = sum(n for d, n in days.items() if d != today)
    if v["sent"] - before > 0:
        days[today] = v["sent"] - before
    else:
        days.pop(today, None)
    r = {"id": s["id"], "wf": pw["id"], "wf_label": pw["label"], "seg": pw["seg"], "ch": "email", "name": s["name"],
         "text": s.get("subject") or "", "date": s.get("date"), "time": s.get("time"), "on_enroll": s.get("on_enroll", False),
         "sent": v["sent"], "delivered": v["delivered"], "opened": v["opened"], "clicked": v["clicked"],
         "unsub": v["unsubscribed"], "bounced": v["permanentFail"], "complaints": v["complained"], "days": days}
    r["day"] = min(days) if days else s.get("date")
    if unplanned:
        r["unplanned"] = True
    return r


def sms_row(pw, s, days):
    t = [sum(v[i] for v in days.values()) for i in range(5)]
    return {"id": s["id"], "wf": pw["id"], "wf_label": pw["label"], "seg": pw["seg"], "ch": "sms", "name": s["name"],
            "text": s.get("text") or "", "code": s.get("code"), "date": s.get("date"), "time": s.get("time"),
            "on_enroll": s.get("on_enroll", False), "sent": t[0], "delivered": t[1], "failed": t[2], "blocked_tx": t[3],
            "optouts": t[4], "days": dict(sorted(days.items())), "day": min(days) if days else s.get("date")}


def etot(rows, upto=None, only=None, whole_rates=False):
    """Email totals. Sends are per day; opens/clicks/unsubs/bounces come per step, so a step counts for those only if
    95%+ of its sends fall inside the dates (same rule as WC6)."""
    t = {k: 0 for k in ("sent", "rated", "delivered", "opened", "clicked", "unsub", "bounced", "ghl_sent", "emails", "whole")}
    for r in rows:
        tot = r["sent"]
        inr = sum(n for d, n in r["days"].items() if (only is None or d == only) and (upto is None or d <= upto))
        if not inr:
            continue
        t["sent"] += inr
        t["emails"] += 1
        # whole_rates (Garrett's "to date" lines): a step's own rates count once any of its sends are in the dates
        if tot and inr / tot >= SR["email_whole_send_share"] or (upto is None and only is None) or whole_rates:
            t["whole"] += 1; t["rated"] += inr
            for k, k2 in (("delivered", "delivered"), ("opened", "opened"), ("clicked", "clicked"), ("unsub", "unsub"), ("bounced", "bounced")):
                t[k] += r[k2]
            t["ghl_sent"] += tot
    return t


def stot(rows, upto=None, only=None):
    t = {"sent": 0, "delivered": 0, "failed": 0, "blocked_tx": 0, "optouts": 0, "texts": 0}
    for r in rows:
        hit = False
        for d, v in r["days"].items():
            if (only is None or d == only) and (upto is None or d <= upto):
                t["sent"] += v[0]; t["delivered"] += v[1]; t["failed"] += v[2]; t["blocked_tx"] += v[3]; t["optouts"] += v[4]
                hit = hit or v[0] > 0
        t["texts"] += hit
    return t


def safety_check(prev, rows):
    if not prev:
        return None
    old = {m["id"]: m for m in prev.get("messages", [])}
    for r in rows:
        o = old.get(r["id"])
        if not o:
            continue
        drop = o["sent"] - r["sent"]
        if r["ch"] == "email":
            ok = max(SAFE["sent_drop_ok_count"], o["sent"] * SAFE["sent_drop_ok_pct"] / 100)
        else:
            ok = max(SAFE["texts_drop_ok_count"], o["sent"] * SAFE["texts_drop_ok_pct"] / 100)
        if drop > ok:
            return (f"Stopped: {r['wf_label']} ({r['ch']}) sends went down from {fmt(o['sent'])} to {fmt(r['sent'])}. "
                    f"GHL may have returned partial data. {KEEP}")
        if drop > 0:
            FLAGS.append(f"{r['wf_label']} sends went down by {drop} (GHL re-count, within the safety margin).")
    return None


def text_clicks(api, prev):
    """Redirect clicks, totals only: wc-replayN (Dec 19) and wc-replayN-decDD (one per segment per day). N = segment."""
    crx = re.compile(CFG["text_clicks"]["code_rx"])
    want = {s["code"]: s for s in STEPS if s["ch"] == "sms" and s.get("code") and crx.match(s["code"])}
    try:
        rd = api.redirects()
    except Refused as e:
        log(f"Text clicks: pending — the key can't read redirects (HTTP {e}; needs {CFG['text_clicks']['scope']}).")
        return {"status": "pending", "why": f"The read-only key needs the GHL permission {CFG['text_clicks']['scope']} (HTTP {e})."}
    by_code = {}
    for r in rd or []:
        path = (r.get("path") or r.get("slug") or "").strip("/").lower()
        n = r.get("clicks") if r.get("clicks") is not None else r.get("clickCount") if r.get("clickCount") is not None else r.get("hits")
        if crx.match(path) and isinstance(n, int):
            by_code[path] = n
    live = [c for c in want if c in by_code]
    if not live:
        log("Text clicks: GHL returned no click counts for the replay redirects; pending.")
        return {"status": "pending", "why": "GHL's redirect list didn't include a click count."}
    by_seg, by_day, by_step = collections.Counter(), collections.defaultdict(collections.Counter), {}
    for c in live:
        st = want[c]
        by_seg[st["seg"]] += by_code[c]; by_day[st["date"]][st["seg"]] += by_code[c]; by_step[st["id"]] = by_code[c]
    log(f"Text clicks (redirects): {dict(by_seg)} · {len(live)} of {len(want)} redirects found")
    return {"status": "ok", "by_seg": dict(by_seg), "by_day": {d: dict(v) for d, v in sorted(by_day.items())}, "by_step": by_step,
            "missing": sorted(set(want) - set(live))}


def compute_left(rows, now):
    """Per segment: planned emails/texts up to the campaign end, how many sent, and the next send. From plan.json."""
    out = {}
    for s in SEGS:
        k = s["key"]
        planned = [r for r in rows if r["seg"] == k and not r.get("unplanned")]
        L = {}
        for ch in ("email", "sms"):
            p = [r for r in planned if r["ch"] == ch and (not r.get("date") or r["date"] <= CFG["campaign_end"])]
            sent = [r for r in p if r["status"] == "sent"]
            L[ch] = {"planned": len(p), "sent": len(sent), "left": len(p) - len(sent), "draft": sum(r["status"] == "draft" for r in p),
                     "last": max((r["date"] for r in p if r.get("date")), default=None)}
        nxt = sorted([r for r in planned if r["status"] != "sent" and r.get("date")], key=lambda r: (r["date"], r.get("time") or ""))
        n = nxt[0] if nxt else None
        L["next"] = {"date": n["date"], "time": n.get("time"), "label": f"{day_label(n['date'])}, {clock(n.get('time'))}",
                     "ch": n["ch"], "text": n["text"][:90], "step": n["wf_label"], "draft": n["status"] == "draft"} if n else None
        L["upcoming"] = [{"date": r["date"], "label": f"{day_label(r['date'])}, {clock(r.get('time'))}", "ch": r["ch"], "text": r["text"][:90],
                          "step": r["wf_label"], "draft": r["status"] == "draft"}
                         for r in nxt]
        out[k] = L
    return {"until": CFG["campaign_end"], "plan_read_at": PLAN["read_at_utc"], "segments": out}


def day_list(rows, su, today):
    d, end, out = Date.fromisoformat(CFG["campaign_start"]), min(Date.fromisoformat(today), Date.fromisoformat(CFG["campaign_end"])), []
    while d <= end:
        k = d.isoformat()
        e = sum(r["days"].get(k, 0) for r in rows if r["ch"] == "email")
        t = sum(r["days"].get(k, [0])[0] for r in rows if r["ch"] == "sms")
        c = sum(r["clicked"] for r in rows if r["ch"] == "email" and r.get("day") == k)
        out.append({"d": k, "e": e, "t": t, "c": c, "su": (su["by_day"].get(k) or {}).get("n", 0)})
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- summary (fixed rules, no AI)
def batch_note(su):
    b = su.get("batch")
    return f"{b['n']} of these were tagged together on {b['label']}, so their real sign-up days may be earlier." if b else ""


def pick_summary(todate, ytot, su, yday):
    y, total = su["yesterday"], su["to_date"]
    head = {"big": f"{pl(y, 'replay sign-up')} yesterday",
            "sub": f"{fmt(total)} to date (30-day free trial, then ${SU['price_per_month']}/month) · {day_label(yday)}",
            "cmp": batch_note(su) or "Sign-ups inside the One Pivot app (Seg 1's link) aren't counted here." if y or total else
                   "No one has the wc6_home_study_course tag yet. Seg 1 signs up inside the app (not tracked)."}
    # Win: best segment by email click rate (to date)
    mn = SR["win"]["min_sends"]
    best = None
    for k, t in todate.items():
        e = t["email"]
        if e["delivered"] >= mn:
            r = 100 * e["clicked"] / e["delivered"]
            if not best or r > best[1]:
                best = (k, r, e)
    if best:
        k, r, e = best
        win = {"big": f"{SEG[k]['short']} clicks best: {r:.2f}%", "rule": "best segment by email click rate",
               "sub": f"{SEG[k]['name']} · {fmt(e['clicked'])} clicks of {fmt(e['delivered'])} delivered emails · {pct(e['opened'], e['delivered'])}% opened"}
    else:
        win = {"big": "Too early to call", "sub": f"No segment has {mn}+ delivered emails yet.", "rule": "none"}
    # Watch: the metric furthest past its red line
    worst = None
    for k, t in todate.items():
        e, s = t["email"], t["sms"]
        checks = []
        if e["delivered"] >= mn:
            checks.append(("email unsubscribes", 100 * e["unsub"] / e["delivered"], TH["email_unsub_pct"], f"{fmt(e['unsub'])} of {fmt(e['delivered'])} delivered emails"))
        if e["ghl_sent"] >= mn:
            checks.append(("email bounces", 100 * e["bounced"] / e["ghl_sent"], TH["email_bounce_pct"], f"{fmt(e['bounced'])} of {fmt(e['ghl_sent'])} emails"))
        if s["sent"] >= mn:
            tx = s["blocked_tx"]; other = s["failed"] - tx
            cause = (f" — mostly GHL's Texas SMS safeguard ({fmt(tx)})" if tx >= other else f" — mostly carrier / other ({fmt(other)})") \
                if max(tx, other) >= 0.5 * s["failed"] and s["failed"] else ""
            checks.append(("texts not delivered", 100 * s["failed"] / s["sent"], TH["sms_failed_pct"], f"{fmt(s['failed'])} of {fmt(s['sent'])} texts{cause}"))
        if s["delivered"] >= mn:
            checks.append(("text opt-outs", 100 * s["optouts"] / s["delivered"], TH["sms_optout_pct"], f"{fmt(s['optouts'])} of {fmt(s['delivered'])} delivered texts"))
        for name, v, lim, det in checks:
            if v > lim and (not worst or v / lim > worst[0]):
                worst = (v / lim, k, name, v, lim, det)
    if worst:
        _, k, name, v, lim, det = worst
        watch = {"big": f"{SEG[k]['short']} {name}: {v:.1f}%", "sub": f"Above the {lim}% line · {det}", "rule": "furthest past its red line"}
    else:
        watch = {"big": "Nothing needs attention today.", "sub": "Every unsubscribe, bounce, opt-out and delivery number is inside its line.", "rule": "none"}
    return {"headline": head, "win": win, "watch": watch}


# ---------------------------------------------------------------- Garrett's report
def render_report(F, today_et):
    yd = Date.fromisoformat(F["yesterday"])
    S, su, L, T = F["summary"], F["signups"], F["left"], F["to_yday"]
    days_to_go = max(0, (Date.fromisoformat(CFG["campaign_end"]) - Date.fromisoformat(F["at"][:10])).days)
    clicks = F.get("clicks") or {}
    lines = [
        f"WarriorCon 6 Replay — report for {yd.strftime('%a')} {yd.strftime('%b')} {yd.day} (updated {F['as_of']})",
        "",
        "SUMMARY",
        f"• {pl(su['yesterday'], 'replay sign-up')} yesterday ({fmt(su['to_yday'])} to date, {pl(days_to_go, 'day')} to go)",
        f"• Win: {S['win']['big']}" + (f" — {S['win']['sub']}" if S['win']['rule'] != 'none' else ""),
        f"• Watch: {S['watch']['big']}" + (f" — {S['watch']['sub']}" if S['watch']['rule'] != 'none' else ""),
        "",
        f"LEFT TO SEND (until {day_label(CFG['campaign_end'], False)})",
    ]
    for s in SEGS:
        x = L["segments"][s["key"]]
        e, t = x["email"]["left"], x["sms"]["left"]
        nx = x["next"]
        lines.append(f"{s['short']}: " + (f"{pl(e, 'email')} · {pl(t, 'text')} — next: {nx['label']}" + (" (Draft — not sending yet)" if nx.get("draft") else "")
                                          if nx else "no more sends scheduled yet"))
    parts = " · ".join(f"{s['short']}: {fmt(su['by_seg_yday'].get(s['key'], 0))}" for s in SEGS if s.get("signups_tracked") or su["by_seg_yday"].get(s["key"]))
    lines += ["", f"SIGN-UPS (30-day free trial): {fmt(su['yesterday'])} yesterday · {fmt(su['to_yday'])} to date — {parts} · "
                  f"not in a segment: {fmt(su['by_seg_yday'].get('none', 0))}"]
    if su.get("batch") and su["batch"]["day"] <= F["yesterday"]:
        lines.append(f"({batch_note(su)})")
    for s in SEGS:
        e, t = T[s["key"]]["email"], T[s["key"]]["sms"]
        head = f"{s['report_title']} ({fmt(s['contacts'])})"
        if not s.get("signups_tracked"):
            n1 = su["by_seg_yday"].get(s["key"], 0)
            head += " — link to the One Pivot app, app sign-ups not tracked" + (f" · {pl(n1, 'replay sign-up')} to date" if n1 else "")
        else:
            head += f" — {fmt(su['by_seg_yday'].get(s['key'], 0))} sign-up{'s' if su['by_seg_yday'].get(s['key'], 0) != 1 else ''} to date"
        el = (f"Email: {fmt(e['sent'])} sent · {pct(e['opened'], e['delivered'])}% opened · {pct(e['clicked'], e['delivered'], 2)}% clicked"
              if e["sent"] else "Email: none sent yet")
        ck = (f"{fmt(clicks['by_seg'].get(s['key'], 0))} clicks" if clicks.get("status") == "ok" else "clicks pending")
        tl = f"Text: {fmt(t['delivered'])} delivered · {ck}" if t["sent"] else "Text: none sent yet"
        if t["sent"] and t["failed"] and 100 * t["failed"] / t["sent"] > TH["sms_failed_pct"]:
            tl += f" · texts not delivered {pct(t['failed'], t['sent'])}% ({fmt(t['blocked_tx'])} Texas safeguard)"
        lines += ["", head, f"{el} · {tl}"]
        if s.get("note"):
            lines.append(f"({s['note']})")
    lines += ["", "(To date = through the end of yesterday, Pacific. Opens include Apple Mail auto-opens, so clicks are the better signal.)"]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
