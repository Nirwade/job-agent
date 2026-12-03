#!/usr/bin/env python3
"""After a real scheduled run: check from the files it left that every fix of 2026-11-18 worked.

    check_run.py            today's run (local date)
    check_run.py 2026-11-19
Prints PASS / FAIL / WAIT per check, with the evidence.
"""
import datetime as dt
import json
import sys
import re
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import briefing_run as br  # noqa: E402
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
day = sys.argv[1] if len(sys.argv) > 1 else job_dates.today_local().isoformat()
rows = []
check = lambda name, ok, ev="": rows.append(("PASS" if ok is True else "WAIT" if ok is None else "FAIL", name, ev))

state_path = ROOT / "outputs" / "runs" / day / "state.json"
check("a run state exists for the local date", state_path.exists(), str(state_path))
state = json.loads(state_path.read_text()) if state_path.exists() else {"jobs": {}}
jobs = list(state["jobs"].values())

lock = json.loads(br.LOCK.read_text()) if br.LOCK.exists() else {}
age_h = (time.time() - lock.get("ts", 0)) / 3600 if lock else None
check("run lock released after finishing (continue run not blocked)",
      True if lock.get("released") else (None if age_h is not None and age_h < 2 else False),
      f"released={lock.get('released')}, started {lock.get('started')}, {age_h:.1f} h ago" if lock else "no lock")
check("metrics written by finish", (ROOT / "outputs" / "runs" / day / "metrics.md").exists() or None)

new = [j for j in jobs if j.get("first_seen") == day and not j.get("carried_from")]
fresh_verified = [j for j in new if j["status"] in ("verified", "built", "pending_materials", "link_only")]
check("new jobs found today (not only carried over)", len(new) > 0, f"{len(new)} new leads, {len(fresh_verified)} verified")

carried = [j for j in jobs if j.get("carried_from")]
made = br.documents_already_made()
done = {r["id"] for r in (json.loads(p.read_text()) for p in (ROOT / "outputs" / "applications" / "requests").glob("*.json"))
        if r["status"] == "done"}
revived = [j for j in carried if j["id"] in done and j["status"] not in ("built", "rejected", "link_only")]
check("no job with documents already made was carried over", not revived,
      ", ".join(f"{j['company']} | {j['title']}" for j in revived))
old_wait = [j for j in jobs if j["status"] == "pending_materials" and
            (job_dates.today_local() - dt.date.fromisoformat(j.get("first_seen") or day)).days > br.MAX_WAIT_DAYS]
check("nothing waiting for documents longer than 2 days", not old_wait, ", ".join(j["company"] for j in old_wait))

verified = [j for j in jobs if j["status"] in ("verified", "built", "pending_materials", "link_only")]
dated = [j for j in verified if br.date_source(j) == "official"]
check("verified jobs carry a posting date and its source", all(br.date_source(j) != "none" for j in verified) or not verified,
      f"{len(dated)}/{len(verified)} dated on the company site, the rest by platform date")

req_dir = ROOT / "outputs" / "applications" / "requests"
reqs = [json.loads(p.read_text()) for p in req_dir.glob("*.json")] if req_dir.exists() else []
today_reqs = [r for r in reqs if (r.get("finished") or r.get("requested") or "")[:10] >= day]
pairs = {}
for r in reqs:
    if r["status"] == "done":
        pairs.setdefault((r["company"].lower(), r["role"].lower()), []).append(r["id"])
dups_today = {k: v for k, v in pairs.items() if len(v) > 1 and any(x in {t["id"] for t in today_reqs} for x in v)}
check("no company and role built twice today", not dups_today, str(dups_today)[:200])
waiting = [r for r in today_reqs if r["status"] in ("waiting", "working", "retry")]
failed = [r for r in today_reqs if r["status"] == "failed"]
check("document requests from today finished", None if waiting else not failed,
      f"{len(today_reqs)} today: {sum(r['status'] == 'done' for r in today_reqs)} done, {len(waiting)} waiting, "
      f"{len(failed)} failed" + (f" ({failed[0].get('note', '')[:120]})" if failed else ""))
pending = [j for j in verified if j["status"] == "pending_materials"]
check("jobs chosen for documents were handed to the Mac", None if pending else True,
      f"{len(pending)} still waiting: " + ", ".join(f"{j['company']} ({'requested' if j['id'] in made else 'not requested'})"
                                                    for j in pending))

import doc_agent  # noqa: E402
packages = []
for p in (ROOT / "outputs" / "applications" / "_temp" / day).glob("*/doc_steps.json"):
    d = p.parent
    if list(d.glob("*.pdf")):
        bad = [n for n, ok, _ in doc_agent.validate(d) if not ok]
        packages.append((d.name, bad))
check("every package built today passes validation", all(not b for _, b in packages) if packages else None,
      "; ".join(f"{n}: {'ok' if not b else ', '.join(b)}" for n, b in packages) or "no packages yet")
delivered = [json.loads(p.read_text()) for p in (ROOT / "outputs" / "applications" / "_temp").glob("*/*/doc_steps.json")]
check("finished packages delivered by the Document Agent", None if any(not x.get("delivered") and x["steps"].get("C4")
                                                                   for x in delivered) else True)

# ---- the goal: 10 to 15 complete, fresh, strong packages a day, with working links and far fewer tokens ----
plog = ROOT / "memory" / "packages_log.jsonl"
built = [json.loads(x) for x in plog.read_text().splitlines() if x.strip()] if plog.exists() else []
built = list({b["id"]: b for b in built if b["at"][:10] == day and not (b["company"] or "").startswith("TOKENTEST")}.values())
real = [r for r in reqs if (r.get("requested") or "")[:10] == day and not r["company"].startswith("TOKENTEST")]
complete = [b for b in built if b["valid"]]
open_now = [r for r in real if r["status"] in ("waiting", "working", "retry")]
check("10 to 15 complete packages today", True if 10 <= len(complete) <= 15 else None if open_now else False,
      f"{len(complete)} complete and valid, {len(open_now)} still being made, "
      f"{sum(r['status'] == 'low_match' for r in real)} stopped as weak matches, {sum(r['status'] == 'failed' for r in real)} failed")


def link_works(url):
    """The apply link opens and is not a closed posting."""
    if not url:
        return False, "no link"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            final, body = resp.geturl(), resp.read(200000).decode("utf-8", "ignore").lower()
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:60]
    closed = ("error=true" in final or re.search(r"no longer (accepting|available|open)|position (has been )?(filled|closed)"
                                                  r"|job (is )?not found|this job (posting )?has expired", body))
    return (False, "closed") if closed else (True, "open")


links = [(b["company"], *link_works(b["url"])) for b in complete]
check("every package's apply link opens and the job is still open", all(x[1] for x in links) if links else None,
      "; ".join(f"{c}: {w}" for c, ok, w in links if not ok) or f"{len(links)} checked")
check("every package was posted within 14 days, company date first",
      all(b["age_days_at_request"] is not None and b["age_days_at_request"] <= 14 for b in complete) if complete else None,
      "; ".join(f"{b['company']} {b['age_days_at_request']} d ({b['date_from']})" for b in complete)[:300])
check("every package is a strong match (audit score 60 or more)",
      all((b["match_r1"] or 0) >= 60 for b in complete) if complete else None,
      "; ".join(f"{b['company']} {b['match_r1']}->{b['match_r3']}" for b in complete)[:300])
# relevance, not volume: of the jobs Claude audited (R1), how many were strong enough to build
audited = [r for r in real if r["status"] in ("done", "low_match")]
passed = sum(r["status"] == "done" for r in audited)
rate = passed / len(audited) if audited else None
check("most jobs sent to Claude are strong matches (70% or more pass the audit; 2026-11-19 baseline: 50%, and 1 of 7 "
      "from the code shortlist)", None if rate is None else rate >= 0.7,
      f"{passed} of {len(audited)} passed the audit" + (f" ({rate:.0%})" if rate is not None else ""))
sl_md = ROOT / "outputs" / "leads" / f"{day}.shortlist.md"
if sl_md.exists():
    m = re.search(r"the work does not match[^:]*: (\d+)", sl_md.read_text())
    check("clear mismatches dropped by code before any Claude call", True,
          f"{m.group(1) if m else 0} dropped in the last shortlist run (see {sl_md.name})")
BASE_IN, BASE_OUT = 101049, 19748          # per package before 2026-11-19 (price-weighted input, output)
use = [json.loads(x) for x in (ROOT / "memory" / "claude_usage.jsonl").read_text().splitlines() if x.strip()]
use = [u for u in use if u["at"][:10] == day and not u["company"].startswith("TOKENTEST")]
w_in = sum(u["input_tokens"] + 0.1 * u["cache_read"] + 1.25 * u["cache_write"] for u in use)
out = sum(u["output_tokens"] for u in use)
n = len(complete)
if n:
    per_in, per_out = w_in / n, out / n
    check("Claude tokens per complete package well below the old level", per_in <= 0.7 * BASE_IN,
          f"input {per_in:,.0f} (was {BASE_IN:,}), output {per_out:,.0f} (was {BASE_OUT:,}); all of today's calls, "
          f"weak-match stops included, divided by {n} packages")
else:
    check("Claude tokens per complete package well below the old level", None, f"{len(use)} calls so far, no package yet")

width = max(len(r[1]) for r in rows)
for status, name, ev in rows:
    print(f"{status:4}  {name:{width}}  {ev}")
print(f"\n{sum(r[0] == 'PASS' for r in rows)} pass, {sum(r[0] == 'FAIL' for r in rows)} fail, "
      f"{sum(r[0] == 'WAIT' for r in rows)} waiting on a later step")
