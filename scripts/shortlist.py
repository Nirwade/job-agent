#!/usr/bin/env python3
"""Pick today's best fresh jobs with code only, and hand them to the Document Agent. No Claude call happens here.

Runs on the Mac after the hourly lead refresh (run_leads_when_awake.sh). For every lead the screening kept:
  1. Skip jobs already applied to, reported, requested or dropped.
  2. Freshness: the company's own posting date must be within 7 days (jobdb.FRESH_DAYS). Without a company date, a platform date
     within 3 days is accepted (never FreeHire's, which is its crawl date), but such jobs need Chrome.
  3. Fetch the full posting from the company's ATS (Greenhouse, Lever, Ashby, Workday). Being listed there means
     it is open with an Apply button.
  4. Eligibility from the posting text: citizenship/clearance, PhD required, more than 6 years required.
  5. Score: screening fit, how much of the posting's tech your master resume covers, and freshness.
  6. Hand the best to the Mac's Document Agent (at most 15 a day, one per company). Good jobs whose posting needs
     Chrome go to outputs/leads/<date>.needs_chrome.json for the Cowork task.

    shortlist.py             pick and request
    shortlist.py --dry-run   show what would be picked, change nothing
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402
import job_gate  # noqa: E402
import job_match  # noqa: E402
import jobdb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LEADS = ROOT / "outputs" / "leads"
MAX_PER_DAY = 15
STALE_DAYS = jobdb.FRESH_DAYS   # 7: the company's own posting date, never a job platform's
MIN_WORDS = 150
MIN_FIT = 6.0          # screening fit out of 10
MIN_COVERAGE = 0.4     # share of the posting's tech that the master resume shows
TECH = {"python", "sql", "pytorch", "tensorflow", "scikit-learn", "sklearn", "hugging face", "transformers", "langchain",
        "langgraph", "llamaindex", "llm", "llms", "rag", "agents", "agentic", "nlp", "computer vision", "spark", "airflow",
        "kafka", "docker", "kubernetes", "aws", "gcp", "azure", "sagemaker", "vertex", "bedrock", "mlflow", "mlops",
        "terraform", "postgresql", "mongodb", "redis", "elasticsearch", "faiss", "pinecone", "milvus", "neo4j",
        "lightgbm", "xgboost", "react", "node.js", "typescript", "javascript", "java", "go", "c++", "rust", "scala",
        "cuda", "jax", "ray", "vllm", "triton", "snowflake", "databricks", "dbt", "tableau", "power bi", "graphql",
        "fastapi", "django", "flask", "recommendation", "reinforcement learning", "rlhf", "fine-tuning", "evaluation",
        "prompt engineering", "vector database", "embeddings", "time series", "forecasting", "a/b testing", "statistics"}


def master_terms():
    text = (ROOT / "memory" / "master_resume.md").read_text(encoding="utf-8").lower()
    return {t for t in TECH if re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", text)}


def coverage(jd, mine):
    low = jd.lower()
    asked = {t for t in TECH if re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", low)}
    return (len(asked & mine) / len(asked) if asked else 0.5), sorted(asked - mine)


def good_requests_today(day=None):
    """The daily limit counts good jobs only: requests made today, by Cowork or this script, that were not dropped
    as a weak match, a duplicate or a failure."""
    import doc_agent as da
    day = day or job_dates.today_local().isoformat()
    if not da.REQUESTS.exists():
        return 0
    return sum(1 for r in (json.loads(p.read_text()) for p in da.REQUESTS.glob("*.json"))
               if (r.get("requested") or "")[:10] == day and r["status"] in ("done", "working", "waiting", "retry"))


def SIZE_RANK(size_label, company):
    """0 small/mid or unknown (likely small), 1 mid-large, 2 large and highly competitive."""
    import find_leads as fl
    comp = (company or "").lower()
    if "large" in (size_label or "") and "mid" not in size_label or any(
            re.search(r"(?<![a-z])" + re.escape(b) + r"(?![a-z])", comp) for b in fl.BIG_COMPETITIVE):
        return 2
    return 1 if "mid-large" in (size_label or "") else 0


def large_requests_today(day):
    """Requests made today for large, highly competitive companies."""
    import doc_agent as da
    n = 0
    for p in da.REQUESTS.glob("*.json") if da.REQUESTS.exists() else []:
        r = json.loads(p.read_text())
        if (r.get("requested") or "")[:10] == day and r.get("status") not in ("ineligible",) and \
                SIZE_RANK("", r.get("company", "")) == 2:
            n += 1
    return n


def ineligible(jd, company="", title=""):
    """Why the posting rules the job out, or None (job_gate.eligibility: citizenship, US person, export control,
    clearance, graduation 2027+, PhD, more than 6 years, defense contractors)."""
    ok, why = job_gate.eligibility(jd, company, title)
    return None if ok else why


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    import briefing_run as br
    import doc_agent as da
    import find_leads as fl
    day = job_dates.today_local().isoformat()
    screened = LEADS / f"{day}.screened.csv"
    if not screened.exists():
        print("No lead file for today yet.")
        return
    dates = LEADS / f"{day}.employer_dates.json"
    by_url = {d["source_url"]: d for d in json.loads(dates.read_text())} if dates.exists() else {}
    expired, made, mine = br.recent_expired(), br.documents_already_made(), master_terms()
    requested_today = good_requests_today(day)
    cap = da.loop_config().get("max_valid_packages_per_day", MAX_PER_DAY)   # a ceiling, never a quota to fill
    stop = da.budget_stop()
    picks, chrome, skipped, dropped = [], [], {}, []
    skip = lambda why: skipped.__setitem__(why, skipped.get(why, 0) + 1)
    seen_company = set()
    with screened.open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["decision"] in ("shortlist", "consider")]
    for r in sorted(rows, key=lambda r: -float(r["fit"] or 0)):
        k = br.jid(r["url"], r["company"], r["title"])
        done = jobdb.already_done(r["company"], r["title"])
        if done:
            skip(f"already handled ({done})")
            continue
        if k in made or (r["company"].lower(), r["title"].lower()) in made or k in expired:
            skip("already requested or dropped")
            continue
        if br.applied_before(r["company"], r["title"]):
            skip("already applied")
            continue
        d = by_url.get(r["url"], {})
        official = d.get("official_date") or ""
        if not official and (jobdb.get(r["company"], r["title"]) or {}).get("status") == "chrome_checked":
            skip("already checked in Chrome by an earlier run")   # never handed to Chrome twice
            continue
        rec = lambda stage, status, why="", **f: None if a.dry_run else jobdb.record(
            r["company"], r["title"], stage, status, why, url=r["url"], source=r["source"],
            official_url=d.get("official_url") or None, official_date=official or None,
            official_how=d.get("official_how") or None, platform_claim=r.get("freshness") or None, **f)
        # the strict date rule: only the company's own posting date, found here by code. A job platform's date
        # (LinkedIn's "Reposted 53 minutes ago") never counts.
        ok, why_date = jobdb.fresh_company_date(official)
        if not ok:
            if official:
                skip(f"stale on the company site (over {STALE_DAYS} days)")
                rec("verification", "stale", why_date)
            else:
                skip("no posting date on the company's own site (link only)")
                rec("verification", "no_company_date", why_date)
                if re.search(r"jobleads\.com|adzuna\.|arc\.dev", r["url"]):
                    skip("no company link, low-quality board (jobleads, Adzuna, arc.dev): not sent to Chrome")
                elif float(r["fit"] or 0) >= 9:
                    chrome.append({"id": k, "company": r["company"], "title": r["title"], "url": r["url"],
                                   "fit": float(r["fit"]), "age_days": None,
                                   "size": SIZE_RANK(r.get("company_size", ""), r["company"]),
                                   "date_from": "find the company's own job link; the Mac checks the date"})
            continue
        if float(r["fit"] or 0) < MIN_FIT:      # decided before the posting is fetched: no network call wasted
            skip(f"screening fit below {MIN_FIT:g}")
            continue
        oh = job_dates.hours_since(official)
        url = d.get("official_url") or r["url"]
        jd = jobdb.cached_posting(url)          # read within the last day: not fetched again
        if jd is None:
            jd = da.job_description(url)
            if len(jd.split()) >= MIN_WORDS and not a.dry_run:
                jobdb.save_posting(url, jd)
        age = oh / 24
        if len(jd.split()) < MIN_WORDS:
            chrome.append({"id": k, "company": r["company"], "title": r["title"], "url": url, "fit": float(r["fit"]),
                           "size": SIZE_RANK(r.get("company_size", ""), r["company"]), "age_days": round(age, 1), "date_from": "company (posting text needs Chrome)"})
            rec("verification", "company_date", "fresh; posting text needs Chrome")
            continue
        ok, stage, status, why = job_gate.check(r["company"], r["title"], url, jd, r.get("location", ""))
        if not ok:
            skip(why.split(" (")[0].split(":")[0])
            rec(stage, status, why)
            continue
        # the posting's actual work against the candidate's background (titles are not judged); a saved score is reused
        row = jobdb.get(r["company"], r["title"]) or {}
        if row.get("status") == "matched" and row.get("match_code") is not None and row.get("reason"):
            match, why = row["match_code"], row["reason"].split(" || ")
        else:
            match, why = job_match.score(jd, r["title"])
        if match < job_match.MIN_CODE_MATCH:
            skip("the work does not match (duties, skills or required years)")
            rec("matching", "mismatch", "; ".join(w for w in why if not w.startswith("strengths")), match_code=match)
            dropped.append(f"{r['company']} | {r['title']} | {match} | " + "; ".join(w for w in why if not w.startswith("strengths"))[:160])
            continue
        if row.get("status") != "matched":
            rec("matching", "matched", " || ".join(why), match_code=match)
        cov, gaps = coverage(jd, mine)
        picks.append({"id": k, "company": r["company"], "title": r["title"], "url": url, "source": r["source"],
                      "size": SIZE_RANK(r.get("company_size", ""), r["company"]),
                      "score": match, "fit": float(r["fit"]), "coverage": round(cov, 2),
                      "gaps": [w[5:].split(" (")[0] for w in why if w.startswith("gap")] or gaps[:3],
                      "age_days": round(age, 1), "official_date": official, "jd": jd})
    # newest company posting first (by whole day), best match first within a day
    picks = [p for p in picks if p["fit"] >= MIN_FIT]
    # small companies and startups first (a realistic chance of an interview), then newest, then best match;
    # large, highly competitive companies last and at most max_large_company_packages_per_day a day
    picks.sort(key=lambda p: (p["official_date"] == "", p["size"],
                              int((job_dates.hours_since(p["official_date"]) or 0) // 24), -p["score"]))
    large_cap = da.loop_config().get("max_large_company_packages_per_day", 3)
    large_today = large_requests_today(day)
    chosen = []
    for p in picks:
        if stop or len(chosen) + requested_today >= cap:
            break
        if p["company"].lower() in seen_company:
            continue
        if p["size"] == 2:
            if large_today >= large_cap:
                skip(f"large company, today's {large_cap} large-company packages already chosen")
                continue
            large_today += 1
        seen_company.add(p["company"].lower())
        chosen.append(p)
    chrome.sort(key=lambda c: (c["age_days"] is None, c.get("size", 1), -c["fit"], c["age_days"] or 0))
    seen_job = set()          # the same job is often listed twice (two LinkedIn ids, two cities)
    chrome = [c for c in chrome if (c["company"].lower(), c["title"].lower()) not in seen_job
              and not seen_job.add((c["company"].lower(), c["title"].lower()))]
    if not a.dry_run:
        da.REQUESTS.mkdir(parents=True, exist_ok=True)
        for p in chosen:
            if da.existing_request(p["company"], p["title"], p["id"]):
                continue
            jobdb.record(p["company"], p["title"], "documents", "requested", f"code match {p['score']}",
                         url=p["url"], official_date=p["official_date"], match_code=p["score"])
            (da.REQUESTS / f"{p['id']}.json").write_text(json.dumps({
                "id": p["id"], "tracker_job": False, "company": p["company"], "role": p["title"],
                "job_description": p["jd"], "no_cover": False, "status": "waiting", "auto_day": day,
                "requested": job_dates.now_local().isoformat(timespec="seconds"), "url": p["url"],
                "official_date": p["official_date"], "score": p["score"],
                "age_days_at_request": p["age_days"], "date_from": "official"}, indent=1, ensure_ascii=False))
        (LEADS / f"{day}.needs_chrome.json").write_text(json.dumps(chrome[:15], indent=1))
    lines = [f"# Shortlist {day} (code only, no Claude)", "",
             f"Considered {len(rows)} screened leads. Requested today before this run: {requested_today}.", "",
             "## Handed to the Document Agent", "", "| Match (est.) | Company | Role | Posted (company site) | Tech covered | Gaps |",
             "|---|---|---|---|---|---|"]
    lines += [f"| {p['score']} | {p['company']} | {p['title']} | {p['official_date'][:10]} ({p['age_days']} d) | "
              f"{int(p['coverage'] * 100)}% | {', '.join(p['gaps']) or '-'} |" for p in chosen]
    lines += ["", "## Good matches that need Chrome (posting not readable without a browser)", ""]
    lines += [f"- {c['company']} | {c['title']} | fit {c['fit']} | "
              f"{str(c['age_days']) + ' d' if c['age_days'] is not None else 'no company date yet'} ({c['date_from']}) | {c['url']}"
              for c in chrome[:15]]
    lines += ["", "## Dropped because the work does not match", ""] + [f"- {x}" for x in dropped[:20]]
    lines += ["", "## Not picked, by reason", ""] + [f"- {k}: {v}" for k, v in sorted(skipped.items(), key=lambda x: -x[1])]
    if not a.dry_run:
        (LEADS / f"{day}.shortlist.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
