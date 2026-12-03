#!/usr/bin/env python3
"""Close the loop: what was shared, what the candidate applied to, what happened, and what to do differently.

    job_feedback.py backfill          load earlier shared jobs from outputs/reported_jobs.csv (once)
    job_feedback.py sync              mark jobs applied and outcomes from Gmail history
    job_feedback.py ask [--days 7]    the numbered list to ask the candidate about
    job_feedback.py answer "applied 1 3 5" "skip 2 too senior" "skip 4 not interested in company"
    job_feedback.py applied "Company" "Title"     an application outside the list
    job_feedback.py learn             work out patterns and write memory/learned_rules.json and .md
    job_feedback.py report            what the agent has learned so far

Ledger: memory/shared_jobs.json. An application you confirm also goes into your application history, so
the job is never shown again, and it is removed from the waiting list and its temporary files are deleted.
Learning changes only the order of jobs, by a small capped amount. It never changes eligibility rules.
"""
import argparse
import csv
import datetime as dt
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_intel  # noqa: E402
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MEM = ROOT / "memory"
SHARED = MEM / "shared_jobs.json"
LAST_LIST = MEM / "feedback_last_list.json"
LEARNED_JSON = MEM / "learned_rules.json"
LEARNED_MD = MEM / "learned_rules.md"
RUNS = ROOT / "outputs" / "runs"
TEMP = ROOT / "outputs" / "applications" / "_temp"
REPORTED = ROOT / "outputs" / "reported_jobs.csv"
MIN_SAMPLE = 20      # below this, a pattern is reported as "not enough data" and changes nothing
NO_ANSWER_DAYS = 14  # stop asking after this long
MAX_ADJUST = 0.5     # most one pattern can move a job's fit (out of 10)
SKIP_KINDS = {"too senior": r"senior|too many years|overqualif|staff|principal|level",
              "wrong location": r"location|onsite|on-site|relocat|commute|hybrid",
              "not my kind of role": r"role|not relevant|irrelevant|not ai|not ml|domain|stack|skill",
              "not interested in the company": r"company|not interested|employer|culture",
              "closed or broken link": r"closed|dead|broken|link|expired",
              "already applied": r"already"}
TODAY = job_dates.today_local().isoformat()


def key_of(company, title):
    return f"{job_intel.ckey(company or '')}|{job_intel.norm(title or '')}"


def load():
    return json.loads(SHARED.read_text()) if SHARED.exists() else {}


def save(led):
    SHARED.parent.mkdir(parents=True, exist_ok=True)
    tmp = SHARED.with_suffix(".tmp")
    tmp.write_text(json.dumps(led, indent=1, ensure_ascii=False))
    tmp.replace(SHARED)


def new_rec(company, title, url="", source="", shared_on=TODAY, **extra):
    return {"company": company, "title": title, "url": url, "source": source, "shared_on": shared_on,
            "status": "shared", "status_by": "", "status_on": "", "skip_reason": "", "outcome": "", "outcome_on": "",
            "docs": False, **extra}


def record_shared(jobs):
    """Called by briefing_run.py finish: every job that was reported to the candidate."""
    led = load()
    added = 0
    for j in jobs:
        k = key_of(j["company"], j["title"])
        rec = led.get(k)
        if rec is None:
            rec = led[k] = new_rec(j["company"], j["title"], j.get("url", ""), j.get("source", ""))
            added += 1
        rec.update(fit=j.get("fit"), official_date=j.get("official_date") or j.get("employer_date") or "",
                   official_url=j.get("official_url") or j.get("employer_url") or "",
                   location_tier=j.get("location_tier", ""), work_mode=j.get("work_mode", ""),
                   docs=rec.get("docs") or j.get("status") == "built")
    save(led)
    return added


def note_documents(prog):
    """Called by the Document Agent: remember the audit, so recurring gaps can be learned."""
    led = load()
    k = key_of(prog["company"], prog["role"])
    rec = led.setdefault(k, new_rec(prog["company"], prog["role"]))
    r1 = prog["steps"]["R1"]["answer"]
    rec.update(docs=True, match_before=r1["match_score"], match_after=prog["steps"]["R3"]["answer"]["match_score_after"],
               missing_keywords=[x["keyword"] for x in r1["missing_keywords"]],
               unsupported_keywords=[x["keyword"] for x in r1["missing_keywords"] if not x["supported_by_master_resume"]])
    save(led)


def cmd_backfill(_):
    led = load()
    n = 0
    if REPORTED.exists():
        with REPORTED.open(newline="") as f:
            for row in csv.DictReader(f):
                k = key_of(row["company"], row["title"])
                if k not in led:
                    led[k] = new_rec(row["company"], row["title"], row.get("official_url") or row.get("source_url", ""),
                                     "", row.get("date_reported", ""))
                    n += 1
    save(led)
    print(f"Loaded {n} earlier shared jobs; {len(led)} in the ledger.")
    cmd_sync(None)


def find_app(rec, apps, only_job_at_company=False):
    co = job_intel.ckey(rec["company"])
    same = [a for a in apps.values() if job_intel.ckey(a.get("company") or "") == co]
    hit = next((a for a in same if a.get("role") and job_intel.similar(a["role"], rec["title"]) >= 0.6), None)
    if hit:
        return hit
    # Many confirmation emails do not name the role: accept one only when it can only mean this job.
    unnamed = [a for a in same if not a.get("role") and (a.get("applied_on") or "") >= (rec["shared_on"] or "")]
    return unnamed[0] if len(unnamed) == 1 and only_job_at_company else None


def cmd_sync(_):
    """Gmail tells us what was applied to and what came back."""
    apps = json.loads(job_intel.HISTORY.read_text()) if job_intel.HISTORY.exists() else {}
    led = load()
    marked = outcomes = 0
    removed = []
    per_company = {}
    for rec in led.values():
        co = job_intel.ckey(rec["company"])
        per_company[co] = per_company.get(co, 0) + 1
    for rec in led.values():
        a = find_app(rec, apps, per_company[job_intel.ckey(rec["company"])] == 1)
        if a:
            if rec["status"] != "applied":
                rec.update(status="applied", status_by=rec["status_by"] or "gmail", status_on=a.get("applied_on") or TODAY)
                track_application(rec["company"], rec["title"], "submitted", f"applied {rec['status_on']} (Gmail)")
                removed.append(rec)
                marked += 1
            if a["status"] != "applied" and rec["outcome"] != a["status"]:
                rec["outcome"] = a["status"]
                track_application(rec["company"], rec["title"], a["status"], "outcome from Gmail")
                rec["outcome_on"] = a["timeline"][-1]["date"] if a.get("timeline") else TODAY
                outcomes += 1
        elif rec["status"] == "shared" and rec["shared_on"] and \
                (job_dates.today_local() - dt.date.fromisoformat(rec["shared_on"])).days > NO_ANSWER_DAYS:
            rec.update(status="no_answer", status_on=TODAY)
    save(led)
    for rec in removed:
        clear_from_mac(rec)
    print(f"Gmail sync: {marked} newly marked applied, {outcomes} new outcomes.")


def clear_from_mac(rec):
    """Applied or skipped: take it off the waiting list and delete its temporary files."""
    path = RUNS / TODAY / "state.json"
    if path.exists():
        state = json.loads(path.read_text())
        changed = False
        for j in state["jobs"].values():
            if key_of(j["company"], j["title"]) == key_of(rec["company"], rec["title"]) \
                    and j["status"] in ("pending", "pending_materials", "verified", "link_only"):
                j["status"], j["reason"] = "closed_by_feedback", f"{rec['status']} (feedback)"
                changed = True
        if changed:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, indent=1))
            tmp.replace(path)
    want = re.sub(r"[^a-z0-9]", "", f"{rec['company']}{rec['title']}".lower())[:50]
    for d in TEMP.glob("*/*"):
        if d.is_dir() and re.sub(r"[^a-z0-9]", "", d.name.lower()) == want:
            shutil.rmtree(d)


def cmd_ask(a):
    cmd_sync(None)
    led = load()
    since = (job_dates.today_local() - dt.timedelta(days=a.days)).isoformat()
    todo = sorted([(k, r) for k, r in led.items() if r["status"] == "shared" and (r["shared_on"] or "") >= since],
                  key=lambda kr: (kr[1]["shared_on"], kr[1]["company"]), reverse=True)
    LAST_LIST.write_text(json.dumps([k for k, _ in todo], indent=0))
    if not todo:
        print("Nothing to ask: every job shared recently has an answer.")
        return
    print("WHICH OF THESE DID YOU APPLY TO? (jobs Gmail already confirmed are not listed)")
    print('Reply like: applied 1 3 5, skip 2 too senior, skip 4 wrong location\n')
    for n, (_, r) in enumerate(todo, 1):
        files = " (documents made)" if r.get("docs") else ""
        print(f"{n}. {r['company']} | {r['title']} | shared {r['shared_on']}{files}")


def add_history(rec):
    """So the application tracker knows about it, even with no confirmation email."""
    ev = {"message_id": "user-" + key_of(rec["company"], rec["title"]), "thread_id": None, "date": f"{TODAY}T12:00:00Z",
          "sender": "you (feedback)", "to": None, "sender_domain": "", "subject": f"You applied: {rec['title']}",
          "type": "applied", "channel": "direct", "route": "", "employer_type": "direct employer",
          "company": rec["company"], "role": rec["title"], "req_id": "", "flags": []}
    seen = job_intel.EVENTS.read_text() if job_intel.EVENTS.exists() else ""
    if ev["message_id"] not in seen:
        with job_intel.EVENTS.open("a") as f:
            f.write(json.dumps(ev) + "\n")
    job_intel.rebuild()


def track_application(company, title, status, why):
    """The application stage in the job database, so one record follows a job from discovery to the outcome."""
    try:
        import jobdb
        jobdb.record(company, title, "application", status, why)
    except Exception:  # noqa: BLE001  (tracking never stops the feedback step)
        pass


def apply_answer(led, k, status, reason=""):
    rec = led[k]
    rec.update(status=status, status_by="you", status_on=TODAY, skip_reason=reason)
    if status == "applied":
        add_history(rec)
        track_application(rec["company"], rec["title"], "submitted", f"applied {TODAY} (your answer)")
    clear_from_mac(rec)
    return rec


def cmd_answer(a):
    if not LAST_LIST.exists():
        sys.exit("No list yet. Run: job_feedback.py ask")
    keys = json.loads(LAST_LIST.read_text())
    led = load()
    text = " , ".join(a.parts)
    done = []
    for part in re.split(r"\s*,\s*(?=(?:applied|skip)\b)|\s*;\s*|\n", text):
        part = part.strip(" ,")
        m = re.match(r"(applied|skip)\s+((?:\d+[\s,]*)+)(.*)$", part, re.I)
        if not m:
            if part:
                print(f"NOT UNDERSTOOD, nothing changed for: {part}")
            continue
        status = "applied" if m.group(1).lower() == "applied" else "skipped"
        for num in re.findall(r"\d+", m.group(2)):
            i = int(num) - 1
            if not 0 <= i < len(keys) or keys[i] not in led:
                print(f"No job number {num} in the last list.")
                continue
            rec = apply_answer(led, keys[i], status, m.group(3).strip())
            done.append(f"{status}: {rec['company']} | {rec['title']}" + (f" ({rec['skip_reason']})" if rec["skip_reason"] else ""))
    save(led)
    print("\n".join(done) or "Nothing recorded.")
    if done:
        cmd_learn(None)


def cmd_applied(a):
    led = load()
    k = key_of(a.company, a.title)
    rec = led.setdefault(k, new_rec(a.company, a.title, source="outside the list"))
    apply_answer(led, k, "applied")
    save(led)
    print(f"Recorded: applied to {rec['company']} | {rec['title']}")


# ---------------------------------------------------------------- learning
def fit_band(r):
    f = r.get("fit")
    return "unknown" if f in (None, "") else "8+" if f >= 8 else "6-8" if f >= 6 else "under 6"


def family(r):
    import find_leads
    return find_leads.role_family(r["title"])


def group_stats(recs, by):
    out = {}
    for r in recs:
        name = by(r) or "unknown"
        g = out.setdefault(name, {"answered": 0, "applied": 0, "skipped": 0, "replied": 0, "interview": 0, "rejected": 0})
        if r["status"] in ("applied", "skipped"):
            g["answered"] += 1
        if r["status"] == "skipped":
            g["skipped"] += 1
        if r["status"] == "applied":
            g["applied"] += 1
            if r["outcome"]:
                g["replied"] += 1
            if r["outcome"] in ("interview", "assessment"):
                g["interview"] += 1
            if r["outcome"] == "rejected":
                g["rejected"] += 1
    return out


def adjustments(groups, overall_rate):
    """Only groups with enough answers move, and only a little. Good outcomes count more than applying."""
    adj = {}
    for name, g in groups.items():
        if name == "unknown" or g["answered"] < MIN_SAMPLE:
            continue
        change = (g["applied"] / g["answered"] - overall_rate) * MAX_ADJUST * 2
        if g["applied"] >= MIN_SAMPLE:
            change += min(g["interview"] / g["applied"] * 5, 1) * MAX_ADJUST
        change = max(-MAX_ADJUST, min(MAX_ADJUST, round(change, 2)))
        if change:
            adj[name] = change
    return adj


def cmd_learn(_):
    led = load()
    recs = list(led.values())
    answered = [r for r in recs if r["status"] in ("applied", "skipped")]
    overall = sum(r["status"] == "applied" for r in answered) / len(answered) if answered else 0
    by_source = group_stats(recs, lambda r: r.get("source"))
    by_family = group_stats(recs, family)
    by_fit = group_stats(recs, fit_band)
    reasons = {}
    for r in recs:
        if r["status"] == "skipped" and r["skip_reason"]:
            kind = next((n for n, pat in SKIP_KINDS.items() if re.search(pat, r["skip_reason"], re.I)), "other")
            reasons[kind] = reasons.get(kind, 0) + 1
    gaps = {}
    for r in recs:
        for kw in r.get("unsupported_keywords", []):
            gaps[kw.lower()] = gaps.get(kw.lower(), 0) + 1
    recurring = sorted([k for k, n in gaps.items() if n >= 3], key=lambda k: -gaps[k])[:10]
    blocked = sorted({r["company"] for r in recs if r["status"] == "skipped" and re.search(
        SKIP_KINDS["not interested in the company"], r["skip_reason"], re.I)})
    rules = {"updated": TODAY, "fit_adjust": {"source": adjustments(by_source, overall),
                                               "role_family": adjustments(by_family, overall)},
             "skip_reasons": reasons, "recurring_gaps": recurring, "companies_you_skipped": blocked,
             "counts": {"shared": len(recs), "answered": len(answered),
                        "applied": sum(r["status"] == "applied" for r in recs),
                        "skipped": sum(r["status"] == "skipped" for r in recs),
                        "no_answer": sum(r["status"] == "no_answer" for r in recs),
                        "waiting": sum(r["status"] == "shared" for r in recs),
                        "replied": sum(bool(r["outcome"]) for r in recs if r["status"] == "applied"),
                        "interviews": sum(r["outcome"] in ("interview", "assessment") for r in recs),
                        "rejected": sum(r["outcome"] == "rejected" for r in recs)}}
    LEARNED_JSON.write_text(json.dumps(rules, indent=1, ensure_ascii=False))
    LEARNED_MD.write_text(render(rules, by_source, by_family, by_fit))
    print(LEARNED_MD.read_text())


def table(title, groups):
    lines = [f"\n{title}"]
    for name, g in sorted(groups.items(), key=lambda kv: -kv[1]["answered"]):
        if not g["answered"]:
            continue
        note = "" if g["answered"] >= MIN_SAMPLE else " (not enough data)"
        lines.append(f"- {name}: applied to {g['applied']} of {g['answered']} answered{note}; "
                     f"{g['rejected']} rejected, {g['interview']} interview or assessment")
    return lines if len(lines) > 1 else []


def render(rules, by_source, by_family, by_fit):
    c = rules["counts"]
    lines = ["# What the job agent has learned from you", "",
             f"Updated {rules['updated']}. Patterns need at least {MIN_SAMPLE} answers before they change anything.", "",
             f"Shared {c['shared']}: you applied to {c['applied']}, skipped {c['skipped']}, {c['waiting']} still waiting "
             f"for your answer, {c['no_answer']} never answered.",
             f"Of your applications: {c['replied']} replies, {c['rejected']} rejected, {c['interviews']} interview or assessment."]
    lines += table("By source", by_source) + table("By kind of role", by_family) + table("By fit score", by_fit)
    if rules["skip_reasons"]:
        lines += ["\nWhy you skipped jobs"] + [f"- {k}: {n}" for k, n in sorted(rules["skip_reasons"].items(), key=lambda x: -x[1])]
    if rules["recurring_gaps"]:
        lines += ["\nSkills employers keep asking for that your resume does not show (consider learning them; never claimed)",
                  ", ".join(rules["recurring_gaps"])]
    active = {**rules["fit_adjust"]["source"], **rules["fit_adjust"]["role_family"]}
    lines += ["\nChanges now active in job ranking"]
    lines += [f"- {k}: {v:+.2f} fit" for k, v in active.items()] or ["- None yet: not enough answers."]
    return "\n".join(lines) + "\n"


def cmd_report(_):
    print(LEARNED_MD.read_text() if LEARNED_MD.exists() else "Nothing learned yet. Run: job_feedback.py learn")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backfill"); sub.add_parser("sync"); sub.add_parser("learn"); sub.add_parser("report")
    p = sub.add_parser("ask"); p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("answer"); p.add_argument("parts", nargs="+")
    p = sub.add_parser("applied"); p.add_argument("company"); p.add_argument("title")
    a = ap.parse_args()
    {"backfill": cmd_backfill, "sync": cmd_sync, "ask": cmd_ask, "answer": cmd_answer, "applied": cmd_applied,
     "learn": cmd_learn, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
