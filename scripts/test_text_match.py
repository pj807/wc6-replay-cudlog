"""Offline checks of text-to-step matching (no GHL calls):  python3 -I scripts/test_text_match.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pull as P

n = 0
def check(name, got, want):
    global n
    if got != want:
        raise SystemExit(f"FAIL {name}: got {got!r}, want {want!r}")
    n += 1

def msg(body, contact="c1", source="workflow", t="2026-12-22T13:00:00.000Z"):
    return {"direction": "outbound", "body": body, "contactId": contact, "source": source, "status": "delivered", "dateAdded": t}

U = "https://go.wakeupwarrior.com/"
sms = [s for s in P.STEPS if s["ch"] == "sms"]
for s in sms:
    if s.get("code"):
        check("own code", P.sms_step(f"{s['key']} {U}{s['code']}?pad=1&c=AbC")["id"], s["id"])
        check("edited wording", P.sms_step(f"Totally new words {U}{s['code']}?pad=1&c=AbC")["id"], s["id"])
    else:
        check("no link", P.sms_step(s["key"] + " more")["id"], s["id"])
old = msg(f"He spent his life building other men's empires. Read his story: {U}wc-day26?pad=1&c=XXXxiwC66tXXX")
check("old campaign, wC6 in the contact code", P.unplanned_label(old), None)
check("random wC6 in any link", P.unplanned_label(msg("Hello https://example.com/?c=awC6b")), None)
check("other campaign naming WarriorCon 6", P.unplanned_label(msg(f"WarriorCon 6 starts soon {U}wc-day44")), None)
planned = msg(f"x {U}wc-replay3-dec22?c=1")
per, un = P.sms_days([planned, msg(f"New {U}wc-replay2-dec99?c=1", "c2"), msg("Your replay is waiting", "c1"), msg("Your replay is waiting", "c9"), old])
check("unmatched with segment", dict(un), {("wc-replay2-dec99", "s2"): 1, ("your replay is waiting", "s3"): 1, ("your replay is waiting", None): 1})
check("planned still counted", sum(v[0] for d in per.values() for v in d.values()), 1)
print(f"Text matching: all {n} checks passed.")
