#!/usr/bin/env python3
"""End-to-end demo of the Job Agent: fetch, screen, company date, eligibility, match, and the presented list.
Code only: no Claude, no login, no API key.

    python3 scripts/demo.py                                  search now (about 4 minutes), check the top 25
    python3 scripts/demo.py --location "Austin, Texas"       rank jobs near this place first (also: memory/search.json)
    python3 scripts/demo.py --remote-only                    keep remote jobs only
    python3 scripts/demo.py --top 45                         how many screened jobs to check in depth
    python3 scripts/demo.py --reuse                          reuse today's lead file instead of searching again
    python3 scripts/demo.py --hide-companies                 "Company A", "Company B"..., role-only titles, no links (for sharing)
    python3 scripts/demo.py --events run.json                also save each step with its time (used to make the demo video)

Match scores use your memory/master_resume.md when it exists, otherwise demo/sample_master_resume.md (a fictional
candidate). The report goes to outputs/demo/<date>.md and is printed. Documents are not written here: that stage
needs the `claude` CLI (scripts/doc_agent.py, see docs/document-agent.md).
"""
import argparse
import collections
import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(x).replace("|", "/") for x in r) + " |" for r in rows]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--location", default="")
    ap.add_argument("--remote-only", action="store_true")
    ap.add_argument("--hide-companies", action="store_true")
    ap.add_argument("--events", default="")
    a = ap.parse_args()
    if a.location:
        os.environ["JOB_SEARCH_LOCATION"] = a.location
    if a.remote_only:
        os.environ["JOB_SEARCH_REMOTE_ONLY"] = "1"

    import job_dates
    import user_profile
    day = job_dates.today_local().isoformat()
    leads_dir = ROOT / "outputs" / "leads"
    screened = leads_dir / f"{day}.screened.csv"
    search = user_profile.search_config()
    own = ROOT / "memory" / "master_resume.md"
    resume = own if own.exists() else ROOT / "demo" / "sample_master_resume.md"

    T0 = time.time()
    events = []
    aliases = {}

    def co(name):
        if not a.hide_companies:
            return name
        if name not in aliases:
            n = len(aliases)
            aliases[name] = "Company " + (chr(65 + n) if n < 26 else chr(65 + n // 26 - 1) + chr(65 + n % 26))
        return aliases[name]

    def role(title):
        if not a.hide_companies:
            return title
        return re.split(r"\s*[,(|–—]\s*|\s+-\s+", title.strip())[0].strip()

    def say(kind, text, **extra):
        print(text, flush=True)
        events.append(dict(t=round(time.time() - T0, 2), kind=kind, text=text, **extra))

    # 1-2. fetch and screen
    t0 = time.time()
    if not (a.reuse and screened.exists()):
        say("stage", "Stage 1-2: fetching from the free sources and screening every lead (about 4 minutes)...")
        subprocess.run([sys.executable, str(ROOT / "scripts" / "find_leads.py"), "--quick", "--max-minutes", "4",
                        "--max-jd", "20"], check=False, capture_output=True, text=True, env=os.environ)
    search_s = time.time() - t0
    status = json.loads((leads_dir / f"{day}.status.json").read_text())
    rows = list(csv.DictReader(screened.open()))
    decisions = collections.Counter(r["decision"] for r in rows)
    reasons = collections.Counter(r["reason"].split(";")[0].split(" ('")[0].strip()
                                  for r in rows if r["decision"] == "reject")
    for src, n in sorted(status["counts"].items(), key=lambda x: -x[1]):
        say("fetch", f"  {src:<34} {n:>4} leads")
    say("sum", f"  {len(rows)} leads after removing duplicates")
    for d, n in decisions.most_common():
        say("screen", f"  {d:<34} {n:>4}")
    for why, n in reasons.most_common(5):
        say("reason", f"  rejected: {why[:60]:<60} {n:>4}")

    # 3-5. company date, eligibility, match
    import doc_agent as da
    import job_gate
    import job_match
    import jobdb
    import verify_employer_dates as ved
    resume_text = resume.read_text(encoding="utf-8").lower()
    job_match.master_text = lambda: resume_text
    top = [r for r in rows if r["decision"] in ("shortlist", "consider")][: a.top]
    say("stage", f"Stage 3-5: checking the top {len(top)} on the companies' own sites...")
    t1 = time.time()
    out = []
    for r in top:
        found = ved.verify({"url": r["url"], "title": r["title"], "company": r["company"]})
        date = (found.get("official_date") or "")[:10]
        link = found.get("official_url") or r["url"]
        fresh, why_date = jobdb.fresh_company_date(found.get("official_date") or "")
        jd = da.job_description(link) if found.get("official_url") and fresh else ""
        gate_ok, why_gate, score = None, "", None
        if jd:
            gate_ok, _, _, why_gate = job_gate.check(r["company"], r["title"], link, jd, r["location"])
            score = job_match.score(jd, r["title"])[0] if gate_ok else None
        if not date:
            stage, verdict = "date", "needs a browser check: no company date found by code"
        elif not fresh:
            stage, verdict = "date", f"skip: {why_date}"
        elif gate_ok is None:
            stage, verdict = "gate", "needs a browser check: posting not readable by code"
        elif not gate_ok:
            stage, verdict = "gate", f"skip: {why_gate}"
        elif score < job_match.MIN_CODE_MATCH:
            stage, verdict = "match", f"skip: weak match ({score} < {job_match.MIN_CODE_MATCH})"
        else:
            stage, verdict = "ready", "READY for documents"
        out.append(dict(r=r, date=date, link=link, score=score, stage=stage, verdict=verdict))
        steps = [f"date {date}" if date else "no company date"]
        if date:
            steps.append("fresh" if fresh else "too old")
        if gate_ok is not None:
            steps.append("gate passed" if gate_ok else "gate failed")
        if score is not None:
            steps.append(f"match {score}")
        say("job", f"  [{len(out):>2}/{len(top)}] {role(r['title'])[:46]:<46} {co(r['company'])[:12]:<12} " + " > ".join(steps)
            + (" > READY" if stage == "ready" else ""), result=stage if stage == "ready" else verdict.split(":")[0])
    check_s = time.time() - t1

    # 6. the report
    home = search["home"]["label"] or "not set (country-wide search)"
    remote = "only" if search["remote"]["remote_only"] else "included" if search["remote"]["include"] else "excluded"
    L = [f"# Job Agent demo, {day}", "",
         f"Search settings: home area **{home}**, country **{search['country']}**, remote jobs **{remote}**.",
         f"Match scores against `{resume.relative_to(ROOT)}`"
         f"{' (a fictional demo candidate)' if resume.parent.name == 'demo' else ''}.",
         f"Time: fetch and screen {search_s / 60:.1f} min{' (reused the lead file fetched earlier today)' if a.reuse else ''}, "
         f"company checks {check_s / 60:.1f} min.", "",
         "## 1. Fetch: leads per source", ""]
    L += table(["Source", "Leads"], sorted(status["counts"].items(), key=lambda x: -x[1]))
    L += ["", f"Total after removing duplicates: **{len(rows)}**.", "",
          "## 2. Screen: every lead judged by code", ""]
    L += table(["Decision", "Leads"], decisions.most_common())
    L += ["", "Top reasons for rejection:", ""]
    L += table(["Reason", "Leads"], reasons.most_common(8))
    dated = [x for x in out if x["date"]]
    old = sorted((x for x in dated if x["verdict"].startswith("skip: posted")), key=lambda x: x["date"])
    L += ["", f"## 3. Company posting date (top {len(out)} kept leads)", "",
          f"- Date found on the company's own system: **{len(dated)}** (at most {jobdb.FRESH_DAYS} days old: "
          f"{len(dated) - len(old)}; older: {len(old)})",
          f"- No company date found by code: **{len(out) - len(dated)}**, handed to the browser check", ""]
    if old:
        L += ["Oldest jobs that showed up as new on job boards:", ""]
        L += table(["Company", "Role", "Company posting date", "Result"],
                   [(co(x["r"]["company"]), role(x["r"]["title"]), x["date"], x["verdict"][6:]) for x in old[:5]])
        L += [""]
    gated = [x for x in out if x["stage"] in ("gate", "match", "ready")]
    L += ["## 4. Eligibility gate (fresh jobs, full posting from the company)", ""]
    L += table(["Company", "Role", "Result"], [(co(x["r"]["company"]), role(x["r"]["title"]),
                                               "passed" if x["stage"] in ("match", "ready") else x["verdict"])
                                              for x in gated]) if gated else ["No fresh job reached the gate."]
    matched = [x for x in out if x["score"] is not None]
    L += ["", f"## 5. Match score (code only, threshold {job_match.MIN_CODE_MATCH})", ""]
    L += table(["Company", "Role", "Score"], [(co(x["r"]["company"]), role(x["r"]["title"]), x["score"])
                                             for x in sorted(matched, key=lambda x: -x["score"])]) \
        if matched else ["No job reached the match step."]
    ready = sorted((x for x in out if x["stage"] == "ready"), key=lambda x: -x["score"])
    L += ["", "## 6. Results: what the candidate is shown", "",
          f"**{len(ready)} ready for documents.** For each, the Document Agent would now write a tailored resume and "
          "cover letter (needs the `claude` CLI; see docs/document-agent.md).", ""]
    L += table(["#", "Company", "Role", "Location", "Posted (company site)", "Match", "Sponsorship", "Apply link"],
               [(i, co(x["r"]["company"]), role(x["r"]["title"]), x["r"]["location"], x["date"], x["score"],
                 x["r"].get("sponsorship") or "unknown (not stated)", "hidden" if a.hide_companies else x["link"])
                for i, x in enumerate(ready, 1)]) \
        if ready else ["None in this sample."]
    rest = [x for x in out if x["stage"] != "ready"]
    L += ["", "Not passed on for documents, with the reason:", ""]
    L += table(["Company", "Role", "Location", "Company date", "Reason", "Link"],
               [(co(x["r"]["company"]), role(x["r"]["title"]), x["r"]["location"], x["date"] or "-", x["verdict"],
                 "hidden" if a.hide_companies else x["link"])
                for x in rest])
    L += ["", f"**Funnel:** {len(rows)} leads → {decisions.get('shortlist', 0) + decisions.get('consider', 0)} kept by "
          f"screening → {len(out)} checked in depth → {len(dated)} with a company date → {len(gated)} fresh → "
          f"{len(matched)} eligible → **{len(ready)} ready**."]
    text = "\n".join(L) + "\n"
    (ROOT / "outputs" / "demo").mkdir(parents=True, exist_ok=True)
    (ROOT / "outputs" / "demo" / f"{day}.md").write_text(text)
    say("funnel", L[-1].replace("**", ""), counts=dict(
        leads=len(rows), kept=decisions.get('shortlist', 0) + decisions.get('consider', 0), checked=len(out),
        dated=len(dated), fresh=len(gated), eligible=len(matched), ready=len(ready)))
    print("\n" + text)
    if a.events:
        Path(a.events).write_text(json.dumps(dict(day=day, search=search, events=events,
                                                  ready=[dict(title=role(x["r"]["title"]), company=co(x["r"]["company"]),
                                                              location=x["r"]["location"], date=x["date"], score=x["score"])
                                                         for x in ready]), indent=1))


if __name__ == "__main__":
    main()
