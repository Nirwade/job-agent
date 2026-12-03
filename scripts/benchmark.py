#!/usr/bin/env python3
"""Measure the pipeline from the logs it already keeps (no new calls, no Claude):
time and network calls per hourly run, Claude tokens per stage, and what the tokens produced.

    benchmark.py --from 2026-11-20 --to 2026-11-25 [--out outputs/benchmarks/<name>.md]
"""
import argparse
import collections
import datetime as dt
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEADS_LOG = ROOT / "logs" / "leads_launchd.log"
USAGE = ROOT / "memory" / "claude_usage.jsonl"
PACKAGES = ROOT / "memory" / "packages_log.jsonl"
REQUESTS = ROOT / "outputs" / "applications" / "requests"
STAMP = re.compile(r"^=== (\w{3} \w{3} +\d+ \d\d:\d\d:\d\d) \w+ (\d{4}) (.*)$")
weighted = lambda r: r["input_tokens"] + 0.1 * r["cache_read"] + 1.25 * r["cache_write"]


def lead_runs(day_from, day_to):
    """Each hourly run: seconds for lead search, date checks, shortlist; network calls; sources cut by time."""
    runs, cur = [], None
    for line in LEADS_LOG.read_text(errors="ignore").splitlines() if LEADS_LOG.exists() else []:
        m = STAMP.match(line)
        if m:
            t = dt.datetime.strptime(f"{m.group(1)} {m.group(2)}", "%a %b %d %H:%M:%S %Y")
            what = m.group(3)
            if what.startswith("starting find_leads"):
                cur = {"day": t.date().isoformat(), "start": t, "net": 0, "fail": 0, "cut": 0}
                runs.append(cur)
            elif cur and what.startswith("finished"):
                cur["leads_s"] = (t - cur["start"]).total_seconds(); cur["t1"] = t
            elif cur and what.startswith("employer dates done") and "t1" in cur:
                cur["dates_s"] = (t - cur["t1"]).total_seconds(); cur["t2"] = t
            elif cur and what.startswith("shortlist done") and "t2" in cur:
                cur["shortlist_s"] = (t - cur["t2"]).total_seconds()
            continue
        if cur:
            if re.match(r"^\d\d:\d\d:\d\d (OK|FAIL) ", line):
                cur["net"] += 1
                cur["fail"] += " FAIL " in f" {line} "
            elif "overall time limit reached" in line:
                cur["cut"] += 1
    return [r for r in runs if day_from <= r["day"] <= day_to and "leads_s" in r]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="d0", required=True)
    ap.add_argument("--to", dest="d1", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    days = [(dt.date.fromisoformat(a.d0) + dt.timedelta(n)).isoformat()
            for n in range((dt.date.fromisoformat(a.d1) - dt.date.fromisoformat(a.d0)).days + 1)]
    runs = lead_runs(a.d0, a.d1)
    use = [json.loads(x) for x in USAGE.read_text().splitlines() if x.strip()] if USAGE.exists() else []
    use = [u for u in use if a.d0 <= u["at"][:10] <= a.d1 and not u["company"].startswith("TOKENTEST")]
    pk = [json.loads(x) for x in PACKAGES.read_text().splitlines() if x.strip()] if PACKAGES.exists() else []
    pk = [p for p in pk if a.d0 <= p["at"][:10] <= a.d1 and not (p.get("company") or "").startswith("TOKENTEST")]
    reqs = [json.loads(p.read_text()) for p in REQUESTS.glob("*.json")] if REQUESTS.exists() else []
    reqs = [r for r in reqs if (r.get("requested") or "")[:10] >= "2026-11-01"]

    out = [f"# Pipeline benchmark, {a.d0} to {a.d1}", "",
           "Measured from the existing logs (leads_launchd.log, claude_usage.jsonl, packages_log.jsonl, requests).",
           "Input tokens are price-weighted: fresh x1, cache read x0.1, cache write x1.25.", "",
           "## Per day", "",
           "| Day | Lead runs | Run time (min) | Network calls | Sources cut by time | Claude calls | Output tokens | "
           "Input (weighted) | Audits (R1) | Weak at R1 | Built | Valid | Output per valid |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    tot = collections.Counter()
    for d in days:
        rr = [r for r in runs if r["day"] == d]
        uu = [u for u in use if u["at"][:10] == d]
        pp = [p for p in pk if p["at"][:10] == d]
        minutes = sum(r.get("leads_s", 0) + r.get("dates_s", 0) + r.get("shortlist_s", 0) for r in rr) / 60
        audits = sum(1 for u in uu if u["step"] == "R1")
        # weak: audit calls made that day whose job then stopped below 60 (a saved audit reused later costs nothing)
        weak_jobs = {(r["company"], r["role"]) for r in reqs if r["status"] == "low_match"}
        weak = sum(1 for u in uu if u["step"] == "R1" and (u["company"], u["role"]) in weak_jobs)
        valid = sum(p["valid"] for p in pp)
        o, w = sum(u["output_tokens"] for u in uu), sum(weighted(u) for u in uu)
        out.append(f"| {d} | {len(rr)} | {minutes:.0f} | {sum(r['net'] for r in rr)} | {sum(r['cut'] > 0 for r in rr)} | "
                   f"{len(uu)} | {o:,} | {w:,.0f} | {audits} | {weak} | {len(pp)} | {valid} | "
                   f"{(o // valid) if valid else '-':,} |" if valid else
                   f"| {d} | {len(rr)} | {minutes:.0f} | {sum(r['net'] for r in rr)} | {sum(r['cut'] > 0 for r in rr)} | "
                   f"{len(uu)} | {o:,} | {w:,.0f} | {audits} | {weak} | {len(pp)} | {valid} | - |")
        tot.update(runs=len(rr), minutes=minutes, net=sum(r["net"] for r in rr), calls=len(uu), out=o, w=w,
                   audits=audits, weak=weak, built=len(pp), valid=valid)
    n = max(len(days), 1)
    out += ["", "## Averages per day", "",
            f"- Lead runs: {tot['runs'] / n:.1f}, total run time {tot['minutes'] / n:.0f} min, network calls {tot['net'] / n:.0f}",
            f"- Claude: {tot['calls'] / n:.0f} calls, {tot['out'] / n:,.0f} output tokens, {tot['w'] / n:,.0f} weighted input",
            f"- Audits {tot['audits'] / n:.1f}, weak at audit {tot['weak'] / n:.1f} "
            f"({tot['weak'] / max(tot['audits'], 1):.0%} of audits), valid packages {tot['valid'] / n:.1f}",
            f"- Output tokens per valid package: {tot['out'] / max(tot['valid'], 1):,.0f}; "
            f"weighted input per valid package: {tot['w'] / max(tot['valid'], 1):,.0f}"]
    # where a lead run's time goes
    if runs:
        avg = lambda k: sum(r.get(k, 0) for r in runs) / len(runs) / 60
        out += ["", "## One hourly run, average (min)", "",
                f"- Lead search {avg('leads_s'):.1f}, date checks {avg('dates_s'):.1f}, shortlist {avg('shortlist_s'):.1f}"]
    # the loop's own stage log (memory/jobs.db, table runs), from 2026-11-25 on: time awake, per stage
    db = ROOT / "memory" / "jobs.db"
    if db.exists():
        import sqlite3
        c = sqlite3.connect(db)
        try:
            rows = c.execute("select substr(started,1,10), stage, status, count(*), sum(seconds) from runs "
                             "where substr(started,1,10) between ? and ? group by 1,2,3 order by 1,2", (a.d0, a.d1)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        if rows:
            out += ["", "## Loop stages (time awake, from the loop's own log)", "", "| Day | Stage | Result | Passes | Minutes |",
                    "|---|---|---|---|---|"]
            out += [f"| {d} | {st} | {r} | {n} | {sec / 60:.1f} |" for d, st, r, n, sec in rows]
    # Claude tokens by step: where the tokens go
    by = collections.defaultdict(collections.Counter)
    for u in use:
        by[u["step"]].update(calls=1, out=u["output_tokens"], w=weighted(u))
    out += ["", "## Claude tokens by step (whole period)", "", "| Step | Calls | Output | Input (weighted) |", "|---|---|---|---|"]
    out += [f"| {s} | {c['calls']} | {c['out']:,} | {c['w']:,.0f} |" for s, c in sorted(by.items(), key=lambda x: -x[1]["out"])]
    # tokens that produced nothing usable
    jobs = collections.defaultdict(lambda: collections.Counter())
    for u in use:
        jobs[(u["company"], u["role"])].update(out=u["output_tokens"], w=weighted(u))
    good = {(p["company"], p["role"]) for p in pk if p["valid"]}
    wasted_o = sum(v["out"] for k, v in jobs.items() if k not in good)
    out += ["", f"Output tokens spent on jobs that did not end in a valid package: {wasted_o:,} "
            f"({wasted_o / max(tot['out'], 1):.0%})."]
    text = "\n".join(out) + "\n"
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
