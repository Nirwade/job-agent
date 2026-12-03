#!/usr/bin/env python3
"""The day's report, built from the files by code, measured by results rather than leads scanned.

    daily_report.py            today (local date)
    daily_report.py 2026-11-19
The Cowork run prints this and adds only what it found in Chrome. Writing it costs no Claude reasoning.
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import briefing_run as br  # noqa: E402
import doc_agent as da  # noqa: E402
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
day = sys.argv[1] if len(sys.argv) > 1 else job_dates.today_local().isoformat()
state_p = ROOT / "outputs" / "runs" / day / "state.json"
state = json.loads(state_p.read_text()) if state_p.exists() else {"jobs": {}}
jobs = list(state["jobs"].values())
reqs = [json.loads(p.read_text()) for p in da.REQUESTS.glob("*.json")] if da.REQUESTS.exists() else []
today_reqs = [r for r in reqs if (r.get("finished") or r.get("requested") or "")[:10] == day]
done = [r for r in today_reqs if r["status"] == "done"]
packages = {}
for p in (ROOT / "outputs" / "applications" / "_temp").glob("*/*/doc_steps.json"):
    g = json.loads(p.read_text())
    if list(p.parent.glob("*.pdf")):
        packages[g["id"]] = (p.parent, g)
# three separate numbers: built (files made), validated (all checks pass), submitted (you applied: a confirmation
# email found by the Gmail task, or your own "applied" answer). Built and validated come from memory/packages_log.jsonl,
# which keeps a line per package even after its files are delivered and removed.
plog = ROOT / "memory" / "packages_log.jsonl"
built_all = [json.loads(x) for x in plog.read_text().splitlines() if x.strip()] if plog.exists() else []
built_all = list({b["id"]: b for b in built_all if not (b.get("company") or "").startswith("TOKENTEST")}.values())
built_today = [b for b in built_all if b["at"][:10] == day]
valid_today = [b for b in built_today if b["valid"]]


def submitted_on(company, role):
    """The date you applied to this company and role, from application_history.json, or ''."""
    hit = br.applied_before(company or "", role or "")
    m = re.search(r"applied (\d{4}-\d\d-\d\d)", hit or "")
    return m.group(1) if m else ""


import job_intel  # noqa: E402
history = job_intel.read_json(job_intel.HISTORY, {})
submitted_today = [r for r in history.values() if (r.get("applied_on") or "") == day]
week = (dt.date.fromisoformat(day) - dt.timedelta(days=6)).isoformat()
recent = [b for b in built_all if week <= b["at"][:10] <= day and b["valid"]]
recent_sub = [b for b in recent if submitted_on(b["company"], b["role"])]
import jobdb  # noqa: E402
with jobdb.connect() as _c:
    _ev = [dict(x) for x in _c.execute("select key, stage, status, detail, at from events where substr(at,1,10)=?", (day,))]
_norm = lambda x: re.sub(r"\W+", " ", (x or "").lower()).strip()
delivered_keys = {e["key"] for e in _ev if e["stage"] == "delivery" and e["status"] == "delivered"}
refused = {e["key"] for e in _ev if e["stage"] == "delivery" and e["status"] == "refused"}
held_back = [b for b in built_today if not b["valid"]]
net_fail = [e for e in _ev if e["stage"] == "verification" and e["status"] == "retry"] + \
    [e for e in _ev if e["stage"] == "documents" and e["status"] == "waiting"]
attempts = [x for r in reqs for x in r.get("attempts", []) if (x.get("at") or "")[:10] == day]
retried = [x for x in attempts if x["result"] in ("wait", "attempt_failed")]
verified = [j for j in jobs if j["status"] in ("verified", "built", "pending_materials", "link_only")]
fresh = [j for j in verified if (br.posting_hours(j) or 1e9) <= 72]

out = [f"# Job search results, {day}", "",
       "## Results", "",
       f"- Fresh verified jobs (posted within 3 days): {len(fresh)} of {len(verified)} verified",
       f"- Packages built today (resume + cover letter files made): {len(built_today)}",
       f"- Packages validated today (all checks pass, ready to send): {len(valid_today)} of {len(built_today)}",
       f"- Packages delivered today (attached in Cowork): {len(delivered_keys)}",
       f"- Packages held back (failed validation, never attached; the Mac retries): {len(held_back)}"
       + (f": {', '.join(b['company'] for b in held_back)}" if held_back else "")
       + (f"; delivery refused {len(refused)}" if refused else ""),
       f"- Network failures today (site not reachable; checked again next run): {len(net_fail)}",
       f"- Document attempts that will be retried: {len(retried)}",
       f"- Applications submitted today (confirmed by email or your answer): {len(submitted_today)}"
       + (f": {', '.join(r['company'] for r in submitted_today)}" if submitted_today else ""),
       f"- Validated packages from the last 7 days that you submitted: {len(recent_sub)} of {len(recent)}",
       f"- Waiting on the Mac: {sum(r['status'] in ('waiting', 'working', 'retry') for r in reqs)}",
       f"- Failed (need you): {sum(r['status'] == 'failed' for r in today_reqs)}", ""]
# every package validated today, whichever path built it (a Cowork request, the Mac's own pick, or your own pick)
out += ["## Packages validated today", "", "| Company | Role | Posted (company site) | Link | Delivered | Submitted |",
        "|---|---|---|---|---|---|"]
for b in valid_today:
    key = jobdb.key(b['company'], b['role'])
    out.append(f"| {b['company']} | {b['role']} | {(b.get('official_date') or 'not found')[:10]} | {b.get('url', '')} | "
               f"{'yes' if key in delivered_keys else 'not yet'} | {submitted_on(b['company'], b['role']) or 'not yet'} |")
with jobdb.connect() as _c:      # packages later found ineligible (Scout AI, Lockheed on 2026-11-26) are not offered again
    _bad = {r["key"] for r in _c.execute("select key from events where stage='eligibility' and status in "
                                         "('ineligible','not_us') or (stage='chrome' and status='rejected')")}
not_sent = [b for b in recent if not submitted_on(b["company"], b["role"])
            and jobdb.key(b['company'], b['role']) not in _bad]
if not_sent:
    out += ["", "## Validated in the last 7 days, not submitted yet", ""]
    out += [f"- {b['company']} | {b['role']} | built {b['at'][:10]} | {b.get('url', '')}" for b in not_sent]
needs = ROOT / "outputs" / "leads" / f"{day}.needs_chrome.json"
if needs.exists():
    out += ["", "## Good matches the Mac could not read (need Chrome)", ""]
    out += [f"- {c['company']} | {c['title']} | {c['url']}" for c in json.loads(needs.read_text())]
usage = [json.loads(x) for x in da.USAGE_LOG.read_text().splitlines() if x.strip()] if da.USAGE_LOG.exists() else []
usage = [u for u in usage if u["at"][:10] == day]
if usage:
    out_tok = sum(u["output_tokens"] for u in usage)
    out += ["", "## Claude use on the Mac today", "",
            f"{len(usage)} calls, {out_tok:,} output tokens, {out_tok // max(len(valid_today), 1):,} per validated package."]

# every stage: how many jobs reached each result, and the main reasons for each rejection (memory/jobs.db)
import collections  # noqa: E402
import sqlite3  # noqa: E402
import jobdb  # noqa: E402
STAGE_ORDER = ["verification", "eligibility", "matching", "audit", "documents", "delivery"]
REJECT = {"stale", "no_company_date", "ineligible", "mismatch", "weak", "invalid", "failed", "retry", "waiting"}
with jobdb.connect() as c:
    ev = c.execute("select key, stage, status, detail from events where substr(at,1,10)=? and detail not like "
                   "'backfilled%' order by at", (day,)).fetchall()
    try:
        runs = c.execute("select stage, status, count(*), sum(seconds) from runs where substr(started,1,10)=? "
                         "group by stage, status", (day,)).fetchall()
    except sqlite3.OperationalError:
        runs = []
last = {}
for e in ev:                       # a job's last result at each stage today
    last[(e["key"], e["stage"])] = (e["status"], e["detail"] or "")
by_stage = collections.defaultdict(lambda: collections.defaultdict(list))
for (k, st), (status, detail) in last.items():
    by_stage[st][status].append(detail)
out += ["", "## Every stage today", "", "| Stage | Result | Jobs | Main reasons |", "|---|---|---|---|"]
for st in STAGE_ORDER + sorted(set(by_stage) - set(STAGE_ORDER)):
    for status, details in sorted(by_stage.get(st, {}).items(), key=lambda x: -len(x[1])):
        reasons = ""
        if status in REJECT:
            common = collections.Counter(re.sub(r"\d+(\.\d+)? days", "N days",
                                                re.split(r" \|\| |; |: ", d)[0])[:70]
                                         for d in details if d).most_common(3)
            reasons = "; ".join(f"{r} ({n})" for r, n in common)
        out.append(f"| {st} | {status} | {len(details)} | {reasons} |")
# time and tokens per stage
step_stage = {"R1": "audit", "R2": "resume", "R3": "resume", "R4": "resume", "fix": "build fixes",
              "C1": "cover letter", "C2": "cover letter", "C3": "cover letter", "C4": "cover letter"}
tok = collections.defaultdict(collections.Counter)
for u in usage:
    tok[step_stage.get(u["step"], u["step"])].update(calls=1, out=u["output_tokens"], sec=u.get("wall_s") or 0)
out += ["", "## Time and Claude tokens per stage today", "", "| Stage | Passes or calls | Minutes | Output tokens |",
        "|---|---|---|---|"]
for st, status, n, sec in runs:
    out.append(f"| {st} ({status}) | {n} passes | {(sec or 0) / 60:.1f} | 0 (code only) |")
for st in ("audit", "resume", "cover letter", "build fixes"):
    if st in tok:
        t = tok[st]
        out.append(f"| {st} | {t['calls']} calls | {t['sec'] / 60:.1f} | {t['out']:,} |")
cfg = da.loop_config()
spent, audits = da.usage_today()
out += ["", f"Budgets today: {spent:,} of {cfg.get('max_output_tokens_per_day', 0):,} output tokens; {audits} of "
        f"{cfg.get('max_audits_per_day', 0)} audits; {da.strong_audits_today()} of {cfg.get('max_strong_audits_per_day', 0)} "
        f"strong audits; {len(valid_today)} of {cfg.get('max_valid_packages_per_day', 0)} validated packages (a ceiling, "
        f"not a target). Stop reason: {da.budget_stop() or 'none'}."]
print("\n".join(out))
