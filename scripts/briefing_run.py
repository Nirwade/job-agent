#!/usr/bin/env python3
"""Progress tracking for the Daily Briefing: batches, resume, overlap lock and metrics.

The run calls this between steps so work is saved after every job and a second run cannot
start on top of the first. State lives in outputs/runs/<date>/state.json.

    python3 scripts/briefing_run.py start               # take the lock, load today's screened leads (+ carry-over)
    python3 scripts/briefing_run.py add --source "X" --company "Acme" --title "ML Engineer" --url URL \
            [--location L] [--posted "2 hours ago"] [--fit 7] [--note "..."]
    python3 scripts/briefing_run.py next [--n 5]          # next batch to verify (4-per-source first, then priority)
    python3 scripts/briefing_run.py mark ID verified|rejected|built|pending_materials|worth [--reason "..."]
    python3 scripts/briefing_run.py mark ID verified --official-date 2026-10-27 --official-url URL --reason "..."
    python3 scripts/briefing_run.py mark ID verified --official-not-found --reason "..."
    python3 scripts/briefing_run.py dates                 # report table: official date vs platform date
    python3 scripts/briefing_run.py xray [--n 3]          # next unused Google ATS X-ray searches (never repeats)
    python3 scripts/briefing_run.py prune                 # clear stale jobs from the waiting list
    python3 scripts/briefing_run.py metrics               # print the run metrics
    python3 scripts/briefing_run.py finish                # write metrics, update reported_jobs.csv, release the lock

Statuses: pending (needs verification), verified (live listing + Apply confirmed), rejected (with reason),
built (documents made), pending_materials (verified, documents not made yet), worth (also worth a look).
"""
import argparse
import csv
import datetime as dt
import fcntl
import hashlib
import json
import os
import sys
import time
import urllib.parse

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "outputs" / "runs"
LEADS = ROOT / "outputs" / "leads"
LEDGER = ROOT / "outputs" / "reported_jobs.csv"
LOCK = RUNS / ".lock"
LOCK_STALE_HOURS = 1.5       # a Cowork run that never finished blocked the 1 PM run with a 4-hour lock (2026-11-24)
PER_SOURCE_TARGET = 4
MAX_DOCS_PER_SOURCE = 5      # tailored packages per source per day
try:                          # tailored packages per day, all runs together: the same ceiling as memory/loop_config.json
    MAX_DOCS_PER_DAY = json.loads((Path(__file__).resolve().parent.parent / "memory" / "loop_config.json")
                                  .read_text()).get("max_valid_packages_per_day", 10)
except (OSError, ValueError):
    MAX_DOCS_PER_DAY = 10
MAX_WAITING = 60             # jobs a day's run can realistically verify; the rest wait for tomorrow's search
MAX_WAIT_DAYS = 2            # a job not reached in this many days is dropped
MAX_OFFICIAL_AGE_DAYS = 30   # section 6: older than this is no longer worth a place in the queue
STALE_DAYS = 7               # a job the company posted longer ago than this never gets documents (MONTICELLOAM, 283 days)
EXPIRED = ROOT / "memory" / "expired_jobs.json"   # dropped jobs stay out for EXPIRED_DAYS, even if boards show them again
EXPIRED_DAYS = 14
BUILD_DIR = ROOT / "outputs" / "applications" / "_temp"   # deleted after the files are attached in chat
TODAY = job_dates.today_local().isoformat()
STATE = RUNS / TODAY / "state.json"

# Google ATS X-ray: one search per title x work-mode combination, each run at most once per day.
XRAY_SITES = ["greenhouse.io", "lever.co", "icims.com", "smartrecruiters.com", "taleo.net", "jobvite.com",
              "workforcenow.adp.com", "bamboohr.com", "breezy.hr", "jazzhr.com", "ashbyhq.com", "workable.com",
              "ats.rippling.com"]
XRAY_TITLES = ["AI Engineer", "Machine Learning Engineer", "Generative AI Engineer"]
XRAY_MODES = ["Remote", "Hybrid", "Full-time"]


def jid(url, company, title):
    return hashlib.sha1((url or f"{company}|{title}").lower().encode()).hexdigest()[:8]


def load():
    if not STATE.exists():
        sys.exit("No run state for today. Run: python3 scripts/briefing_run.py start")
    return json.loads(STATE.read_text())


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(STATE)          # atomic, so a crash never leaves a half-written file


NOT_FOUND = "Date not found on official company website"


def official_date(j):
    return j.get("official_date") or j.get("employer_date") or ""


def official_hours(j):
    """Hours since the date on the company's own website or ATS, or None."""
    return job_dates.hours_since(official_date(j))


def platform_hours(j):
    """Hours since the date the job platform showed, aging from when it was read, or None."""
    if j.get("platform_posted_at"):
        return job_dates.hours_since(j["platform_posted_at"])
    h = j.get("platform_hours", j.get("hours_old"))
    return None if h in (None, "") else float(h)


def posting_hours(j):
    """The date that ranks the job: the company's own, else the platform's (rule of 2026-11-04)."""
    h = official_hours(j)
    return h if h is not None else platform_hours(j)


def date_source(j):
    return "official" if official_hours(j) is not None else "platform" if platform_hours(j) is not None else "none"


def platform_name(j):
    return (j.get("source") or "job platform").split(" (")[0]


def official_freshness(j):
    """How the posting date is reported: always says where it came from."""
    src = date_source(j)
    if src == "official":
        d = official_date(j)
        return f"{d} (company website, {job_dates.freshness_label(official_hours(j))})"
    if src == "platform":
        ph = platform_hours(j)
        stamp = j.get("platform_posted_at") or job_dates.posted_at(ph)
        return (f"{NOT_FOUND}; using {platform_name(j)}'s date: {job_dates.freshness_label(ph)} "
                f"(about {stamp.replace('T', ' ').replace('Z', ' UTC')}, platform date)")
    return f"{NOT_FOUND}, and {platform_name(j)} shows no date"


def official_priority(j):
    h = posting_hours(j)
    if h is None:
        return "P4 (no date anywhere)"
    p = "P1" if h <= 24 else "P2" if h <= 48 else "P3" if h <= 168 else "P4"
    return p if date_source(j) == "official" else f"{p} (by platform date)"


def platform_text(j):
    ph = platform_hours(j)
    shown = j.get("platform_freshness") or j.get("freshness") or ""
    text = f"{platform_name(j)}: {job_dates.age_words(ph) if ph is not None else (shown or 'no date shown')}"
    if shown and ph is not None and shown.strip().lower() != job_dates.age_words(ph):
        text += f' (showed "{shown}")'
    return text


def date_check(j):
    """The comparison of the two dates, when both are known."""
    return job_dates.compare(official_hours(j), platform_hours(j), platform_name(j))


def order_key(j):
    h = posting_hours(j)
    band = job_dates.freshness_bucket(h)   # 15, 30, 45 min, 1 h, 2 h ... 24 h, then 1 day, 2 days ...
    tier = int((j.get("location_tier") or "L6")[1]) if (j.get("location_tier") or "L6")[1:2].isdigit() else 6
    # within the same band, a date confirmed on the company site goes before a platform's claim
    return (band, 0 if date_source(j) == "official" else 1, tier, -float(j.get("fit") or 0))


def cmd_start(_):
    RUNS.mkdir(parents=True, exist_ok=True)
    # wait for the Mac: a run started before today's lead file existed made an empty tracker (2026-11-24, 10:33,
    # lead file at 10:54). Stop without taking the lock; the next scheduled run continues.
    if not STATE.exists() and not (LEADS / f"{TODAY}.screened.csv").exists():
        print(f"LEADS NOT READY: the Mac has not made today's lead file yet ({TODAY}.screened.csv). Stop now and "
              "report only this line; the next scheduled run picks the day up. (Is the Mac awake and online?)")
        sys.exit(4)
    info = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    if info and not info.get("released"):
        # the epoch, because the Mac and Cowork's sandbox are in different time zones
        age = (time.time() - info.get("ts", LOCK.stat().st_mtime)) / 3600
        if age < LOCK_STALE_HOURS:
            print(f"ANOTHER RUN IS IN PROGRESS (started {info['started']}, {age:.1f} h ago). "
                  "Do not continue: stop now so no duplicate packages are created.")
            sys.exit(3)
        print(f"Old lock from {info.get('started')} is stale ({age:.1f} h); taking over.")
    LOCK.write_text(json.dumps({"started": dt.datetime.now().isoformat(timespec="seconds"), "ts": time.time(),
                                "pid": os.getpid()}))

    if STATE.exists():
        state = json.loads(STATE.read_text())
        state["resumed"] = state.get("resumed", 0) + 1
        print(f"Resuming today's run (resume #{state['resumed']}).")
        print(add_new_leads(state))
    else:
        state = {"date": TODAY, "started": dt.datetime.now().isoformat(timespec="seconds"), "jobs": {},
                 "leads_total": 0, "carried_in": 0}
        screened = LEADS / f"{TODAY}.screened.csv"
        expired = recent_expired()
        status = LEADS / f"{TODAY}.status.json"
        lead_time = dt.datetime.fromtimestamp((status if status.exists() else screened).stat().st_mtime,
                                              dt.timezone.utc) if screened.exists() else None
        if screened.exists():
            with screened.open(newline="") as f:
                rows = list(csv.DictReader(f))
            state["leads_total"] = len(rows)
            state["screen_counts"] = {}
            for r in rows:
                state["screen_counts"][r["decision"]] = state["screen_counts"].get(r["decision"], 0) + 1
                if r["decision"] == "reject":
                    continue
                if applied_before(r["company"], r["title"]):
                    state["screen_counts"]["already applied"] = state["screen_counts"].get("already applied", 0) + 1
                    continue
                k = jid(r["url"], r["company"], r["title"])
                if k in expired:
                    state["screen_counts"]["dropped earlier"] = state["screen_counts"].get("dropped earlier", 0) + 1
                    continue
                state["jobs"][k] = {
                    "id": k, "first_seen": TODAY, "source": r["source"].split(" (")[0], "company": r["company"], "title": r["title"],
                    "location": r["location"], "location_tier": r["location_tier"], "work_mode": r["work_mode"],
                    "url": r["url"], "fit": float(r["fit"] or 0), "platform_priority": r["priority"],
                    "platform_freshness": r["freshness"],
                    "platform_hours": float(r["hours_old"]) if r["hours_old"] else None,
                    "platform_posted_at": r.get("platform_posted_at") or (
                        job_dates.posted_at(float(r["hours_old"]), lead_time) if r["hours_old"] else ""),
                    "status": "worth" if r["decision"] == "worth a look" else "pending",
                    "screen_reason": r["reason"], "reason": ""}
            # employer-verified posting dates found by verify_employer_dates.py on the Mac
            dates = LEADS / f"{TODAY}.employer_dates.json"
            if dates.exists():
                by_url = {d["source_url"]: d for d in json.loads(dates.read_text()) if d.get("official_date")}
                for j in state["jobs"].values():
                    if j["url"] in by_url:
                        d = by_url[j["url"]]
                        j.update(official_date=d["official_date"], official_url=d["official_url"],
                                 official_how=d["official_how"], official_note=d.get("official_note", ""))
                print(f"Official (company website) dates loaded for "
                      f"{sum(1 for j in state['jobs'].values() if j.get('official_date'))} jobs; the rest still "
                      f"need the official date checked in Chrome.")
        else:
            print(f"WARNING: no screened lead file for today ({screened.name}). Add Chrome leads with 'add'.")
        # carry forward unfinished work from the last 2 days. The newest record of a job decides: a job built,
        # rejected or delivered yesterday is never revived from the day before (bug fixed 2026-11-18).
        latest = {}
        for back in (2, 1):
            old = RUNS / (job_dates.today_local() - dt.timedelta(days=back)).isoformat() / "state.json"
            if old.exists():
                for k, j in json.loads(old.read_text())["jobs"].items():
                    latest[k] = (old.parent.name, j)
        made = documents_already_made()
        for k, (day, j) in latest.items():
            if j["status"] in ("pending", "pending_materials") and k not in state["jobs"] and k not in expired \
                    and not applied_before(j["company"], j["title"]) \
                    and (k not in made and (j["company"].lower(), j["title"].lower()) not in made):
                j["carried_from"] = day
                j.setdefault("first_seen", day)
                state["jobs"][k] = j
                state["carried_in"] += 1
    print(prune(state))
    save(state)
    cmd_metrics(None)


def add_new_leads(state):
    """On a resume (the 1 PM continue run, or a rerun), add leads the Mac found since the morning, so a later run
    sees new jobs instead of only the morning's list."""
    screened = LEADS / f"{TODAY}.screened.csv"
    if not screened.exists():
        return "No newer lead file."
    expired, made = recent_expired(), documents_already_made()
    known = {(j["company"].lower(), j["title"].lower()) for j in state["jobs"].values()}
    dates = LEADS / f"{TODAY}.employer_dates.json"
    by_url = {d["source_url"]: d for d in json.loads(dates.read_text()) if d.get("official_date")} if dates.exists() else {}
    added = 0
    with screened.open(newline="") as f:
        for r in csv.DictReader(f):
            k = jid(r["url"], r["company"], r["title"])
            if r["decision"] == "reject" or k in state["jobs"] or k in expired or k in made \
                    or (r["company"].lower(), r["title"].lower()) in known or applied_before(r["company"], r["title"]):
                continue
            hours = float(r["hours_old"]) if r["hours_old"] else None
            j = state["jobs"][k] = {
                "id": k, "first_seen": TODAY, "source": r["source"].split(" (")[0], "company": r["company"],
                "title": r["title"], "location": r["location"], "location_tier": r["location_tier"],
                "work_mode": r["work_mode"], "url": r["url"], "fit": float(r["fit"] or 0),
                "platform_priority": r["priority"], "platform_freshness": r["freshness"], "platform_hours": hours,
                "platform_posted_at": r.get("platform_posted_at") or (job_dates.posted_at(hours) if hours is not None else ""),
                "status": "worth" if r["decision"] == "worth a look" else "pending", "screen_reason": r["reason"],
                "reason": "", "added_on_resume": True}
            if r["url"] in by_url:
                d = by_url[r["url"]]
                j.update(official_date=d["official_date"], official_url=d["official_url"], official_how=d["official_how"])
            added += 1
    state["leads_total"] = state.get("leads_total", 0) + added
    return f"Added {added} new lead(s) found since this morning."


def documents_already_made():
    """Job ids, and (company, title) pairs, whose documents the Mac already made or is making."""
    out = set()
    req = ROOT / "outputs" / "applications" / "requests"
    for p in req.glob("*.json") if req.exists() else []:
        r = json.loads(p.read_text())
        if r.get("status") in ("done", "working", "waiting", "retry"):
            out |= {r["id"], (r["company"].lower(), r["role"].lower())}
    return out


def recent_expired():
    if not EXPIRED.exists():
        return {}
    cutoff = (job_dates.today_local() - dt.timedelta(days=EXPIRED_DAYS)).isoformat()
    return {k: d for k, d in json.loads(EXPIRED.read_text()).items() if d >= cutoff}


def prune(state):
    """Keep the waiting list to what a run can finish. Stale jobs stay out for EXPIRED_DAYS; jobs over
    the daily limit are only set aside, since tomorrow's search can bring them back if they still rank."""
    expired = recent_expired()
    stale = over = 0
    for j in state["jobs"].values():
        if j["status"] != "pending":
            continue
        seen = j.get("first_seen") or j.get("carried_from") or state.get("date", TODAY)
        days_waiting = (job_dates.today_local() - dt.date.fromisoformat(seen)).days
        h = posting_hours(j)
        if days_waiting > MAX_WAIT_DAYS or (h is not None and h > MAX_OFFICIAL_AGE_DAYS * 24):
            j["status"] = "dropped"
            j["reason"] = (f"not reached in {days_waiting} days" if days_waiting > MAX_WAIT_DAYS
                           else f"posted over {MAX_OFFICIAL_AGE_DAYS} days ago ({date_source(j)} date)")
            expired[j["id"]] = TODAY
            stale += 1
    for j in state["jobs"].values():
        oh = official_hours(j)
        if j["status"] in ("pending", "verified", "pending_materials", "link_only") and oh is not None \
                and oh > STALE_DAYS * 24:
            j["status"], j["reason"] = "rejected", f"stale: posted {oh / 24:.0f} days ago on the company site"
            continue
        h = posting_hours(j)
        seen = j.get("first_seen") or j.get("carried_from") or state.get("date", TODAY)
        too_long = (job_dates.today_local() - dt.date.fromisoformat(seen)).days > MAX_WAIT_DAYS
        if j["status"] == "pending_materials" and ((h is not None and h > MAX_OFFICIAL_AGE_DAYS * 24) or too_long):
            j["status"], j["reason"] = "link_only", (j.get("reason") or "") + " (documents not made in time)"
    waiting = sorted([j for j in state["jobs"].values() if j["status"] == "pending"], key=order_key)
    for j in waiting[MAX_WAITING:]:
        j["status"], j["reason"] = "set_aside", f"over the limit of {MAX_WAITING} jobs a run can finish"
        over += 1
    EXPIRED.parent.mkdir(parents=True, exist_ok=True)
    EXPIRED.write_text(json.dumps(expired, indent=0))
    return f"Waiting list: dropped {stale} stale, set aside {over} over the limit, {min(len(waiting), MAX_WAITING)} waiting."


def cmd_prune(_):
    state = load()
    print(prune(state))
    save(state)


def applied_before(company, title):
    """True when application_history.json shows an application to this company and role."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import job_intel
        apps = job_intel.read_json(job_intel.HISTORY, {})
        c, t = job_intel.ckey(company), job_intel.norm(title)
        for r in apps.values():
            if job_intel.ckey(r["company"]) == c and r["role"] and (t in job_intel.norm(r["role"]) or job_intel.norm(r["role"]) in t):
                return f"{r['status']} (applied {r['applied_on']})"
    except Exception:
        return ""
    return ""


def cmd_add(a):
    state = load()
    prev = applied_before(a.company, a.title)
    if prev:
        print(f"already applied: {prev}: skipped")
        return
    k = jid(a.url, a.company, a.title)
    if LEDGER.exists():
        with LEDGER.open(newline="") as f:
            for r in csv.DictReader(f):
                if (r["company"].strip().lower(), r["title"].strip().lower()) == (a.company.strip().lower(), a.title.strip().lower()):
                    print(f"already reported on {r['date_reported']}: skipped")
                    return
    if k in state["jobs"]:
        print(f"already tracked: {k} ({state['jobs'][k]['status']})")
        return
    hours = a.hours if a.hours is not None else job_dates.parse_age(a.posted)
    if a.posted and hours is None:
        print(f'note: could not read "{a.posted}" as an age; give --hours too')
    state["jobs"][k] = {"id": k, "source": a.source, "company": a.company, "title": a.title,
                        "location": a.location or "", "location_tier": a.tier or "L6", "work_mode": a.mode or "",
                        "url": a.url, "fit": a.fit or 0, "platform_freshness": a.posted or "",
                        "platform_hours": hours, "platform_posted_at": job_dates.posted_at(hours),
                        "first_seen": TODAY, "status": "pending", "screen_reason": a.note or "added in Chrome",
                        "reason": ""}
    state["leads_total"] = state.get("leads_total", 0) + 1
    save(state)
    print(f"added {k}")


def cmd_next(a):
    state = load()
    jobs = list(state["jobs"].values())
    done_by_src = {}
    for j in jobs:
        if j["status"] in ("verified", "built", "pending_materials", "link_only"):
            done_by_src[j["source"]] = done_by_src.get(j["source"], 0) + 1
    pending = sorted([j for j in jobs if j["status"] == "pending"], key=order_key)
    batch, used = [], set()
    # first: the best pending job from each source still under its target of 4
    for src in sorted({j["source"] for j in pending}):
        if done_by_src.get(src, 0) < PER_SOURCE_TARGET:
            for j in pending:
                if j["source"] == src and j["id"] not in used:
                    batch.append(j)
                    used.add(j["id"])
                    break
    batch.sort(key=order_key)
    for j in pending:
        if len(batch) >= a.n:
            break
        if j["id"] not in used:
            batch.append(j)
            used.add(j["id"])
    for j in batch[: a.n]:
        checked = official_date(j) or j.get("official_status") == NOT_FOUND
        posted = official_freshness(j) + ("" if checked else "; company site NOT CHECKED YET")
        print(f"{j['id']} | {j['source']} | {j['title']} | {j['company']} | {j['location']} | fit {j['fit']} | "
              f"{posted} | {j.get('official_url') or j['url']}")
    if not batch:
        print("No pending jobs left.")


def cmd_mark(a):
    state = load()
    if a.id not in state["jobs"]:
        sys.exit(f"unknown id {a.id}")
    j = state["jobs"][a.id]
    if a.status in ("pending_materials", "built"):
        # documents only after the Mac itself finds a fresh date on the company's own site. A date typed here, or
        # one a job platform shows, is never enough (it let LinkedIn reposts through until 2026-11-25).
        import jobdb
        import verify_employer_dates as ved
        done = jobdb.already_done(j["company"], j["title"])
        if done and a.status == "pending_materials":
            sys.exit(f"REFUSED: this job was already handled ({done}).")
        found = ved.verify({"url": a.official_url or j.get("official_url") or j["url"], "title": j["title"],
                            "company": j["company"]})
        if not found.get("official_date"):
            # the Mac's lookup found nothing (or Cowork's shell could not reach the site): the date Chrome read on the
            # company's own page counts, never a job board's date
            b = ved.browser_date(a.official_date or (j.get("official_date") if j.get("official_status") == "found" else ""),
                                 a.official_url or j.get("official_url") or "", a.official_how or j.get("official_how") or "")
            if b:
                found = {**found, **b, "official_how": b["official_how"].replace("checked in Chrome", "Chrome", 1)}
        ok, why = jobdb.fresh_company_date(found.get("official_date") or "")
        if not ok:
            jobdb.record(j["company"], j["title"], "verification",
                         "stale" if found.get("official_date") else "no_company_date", why, url=j["url"])
            sys.exit(f"REFUSED: {why}. Mark it link_only (or rejected); it gets no documents.")
        j.update(official_date=found["official_date"], official_url=found.get("official_url") or j.get("official_url"),
                 official_how=(found["official_how"] if found["official_how"].startswith("Chrome")
                               else f"checked by the Mac: {found.get('official_how', '')}"), official_status="found")
        a.official_date = None
    if a.status == "built" and j["status"] != "built":
        built = [x for x in state["jobs"].values() if x["status"] == "built"]
        if len(built) >= MAX_DOCS_PER_DAY:
            sys.exit(f"LIMIT: {MAX_DOCS_PER_DAY} packages already built today. Mark this job link_only instead.")
        if sum(1 for x in built if x["source"] == j["source"]) >= MAX_DOCS_PER_SOURCE:
            sys.exit(f"LIMIT: {MAX_DOCS_PER_SOURCE} packages already built for {j['source']} today. Mark it link_only.")
    if a.official_date:
        try:
            dt.date.fromisoformat(a.official_date[:10])
        except ValueError:
            sys.exit("--official-date must be YYYY-MM-DD (or YYYY-MM-DDTHH:MMZ) from the company's own website")
        j.update(official_date=a.official_date, official_how=a.official_how or "checked in Chrome on the official site",
                 official_status="found")
    if a.official_not_found:
        j.update(official_date="", official_status=NOT_FOUND,
                 official_how=a.official_how or "checked in Chrome: no date on the official site")
    if a.official_url:
        j["official_url"] = a.official_url
    if a.status in ("verified", "built", "pending_materials", "link_only") and not official_date(j) \
            and j.get("official_status") != NOT_FOUND:
        sys.exit("REFUSED: check the posting date on the company's own website first, then pass either "
                 "--official-date YYYY-MM-DD --official-url URL, or --official-not-found. "
                 "Never use the job platform's date as the official date.")
    j["status"] = a.status
    if a.reason:
        j["reason"] = a.reason
    j["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    save(state)
    # the job database hears every Chrome decision, so no later run (or the Mac's hourly shortlist) lists the job again
    import jobdb
    db_status = {"rejected": "rejected", "verified": "chrome_checked", "link_only": "chrome_checked",
                 "worth": "chrome_checked", "pending_materials": "chrome_checked"}.get(a.status)
    if db_status:
        jobdb.record(j["company"], j["title"], "chrome", db_status, a.reason or "", url=j.get("url"),
                     official_url=j.get("official_url") or None, official_date=j.get("official_date") or None)
    print(f"{a.id} -> {a.status}")


def cmd_plan_docs(_):
    """Pick which verified jobs get documents: best first, at most 5 per source and 15 per day.
    The rest become link_only (reported with their link; I decide later)."""
    state = load()
    jobs = list(state["jobs"].values())
    built = [j for j in jobs if j["status"] == "built"]
    per_src = {}
    for j in built:
        per_src[j["source"]] = per_src.get(j["source"], 0) + 1
    total = len(built)
    cands = sorted([j for j in jobs if j["status"] in ("verified", "pending_materials", "link_only")],
                   key=lambda j: (0 if (posting_hours(j) is not None and posting_hours(j) < 3) else 1,
                                  -float(j.get("fit") or 0)) + order_key(j))
    picked, links = [], []
    for j in cands:
        if total < MAX_DOCS_PER_DAY and per_src.get(j["source"], 0) < MAX_DOCS_PER_SOURCE:
            j["status"] = "pending_materials"
            picked.append(j)
            total += 1
            per_src[j["source"]] = per_src.get(j["source"], 0) + 1
        else:
            j["status"] = "link_only"
            links.append(j)
    save(state)
    print(f"BUILD DOCUMENTS FOR ({len(picked)}; {len(built)} already built today, limit {MAX_DOCS_PER_DAY}/day, "
          f"{MAX_DOCS_PER_SOURCE}/source):")
    for j in picked:
        print(f"  {j['id']} | {j['source']} | fit {j['fit']} | {j['title']} | {j['company']}")
    print(f"LINK ONLY ({len(links)}): report with link, fit score and reason; no documents unless I ask.")
    for j in links:
        print(f"  {j['id']} | {j['source']} | fit {j['fit']} | {j['title']} | {j['company']} | {j['url']}")
    print(f"Build into: {BUILD_DIR / TODAY}/<Company>_<Role>/  (temporary; run cleanup after attaching)")


def release_lock():
    """Mark the lock released instead of deleting it: Cowork's sandbox may not delete files on the Mac."""
    info = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    LOCK.write_text(json.dumps({**info, "released": True, "released_at": time.time()}))


def cmd_cleanup(_):
    """Delete the packages that were attached in the chat (doc_agent.py delivered); others wait their turn."""
    import shutil
    n = 0
    left = 0
    for p in BUILD_DIR.glob("*/*/doc_steps.json"):
        if json.loads(p.read_text()).get("delivered"):
            try:
                shutil.rmtree(p.parent)
                n += 1
            except OSError:
                left += 1      # no delete permission here (Cowork): the Mac removes delivered packages itself
    print((f"Deleted {n} delivered package folder(s)." if n else "Nothing deleted here.")
          + (f" {left} delivered package(s) will be removed by the Mac." if left else ""))


def metrics(state):
    jobs = list(state["jobs"].values())
    c = lambda s: sum(1 for j in jobs if j["status"] == s)
    by_src = {}
    for j in jobs:
        d = by_src.setdefault(j["source"], {"leads": 0, "verified": 0})
        d["leads"] += 1
        if j["status"] in ("verified", "built", "pending_materials", "link_only"):
            d["verified"] += 1
    return {
        "Total leads collected": state.get("leads_total", 0),
        "Carried in from earlier runs": state.get("carried_in", 0),
        "Screened with a decision (script)": sum((state.get("screen_counts") or {}).values()),
        "Rejected at screening (with reasons)": (state.get("screen_counts") or {}).get("reject", 0),
        "Rejected after reading the full listing": c("rejected"),
        "Verified (live listing + Apply)": c("verified") + c("built") + c("pending_materials") + c("link_only"),
        "Application packages built": c("built"),
        "Verified, materials pending": c("pending_materials"),
        "Verified, link only (no documents)": c("link_only"),
        "Also worth a look": c("worth"),
        "Unprocessed, carried to next run": c("pending"),
        "Dropped as stale": c("dropped"),
        "Set aside (over the daily limit)": c("set_aside"),
        "Closed by your feedback": c("closed_by_feedback"),
        "Verified per source": {k: v["verified"] for k, v in sorted(by_src.items())},
    }


def cmd_metrics(_):
    for k, v in metrics(load()).items():
        print(f"{k}: {v}")


def cmd_finish(_):
    state = load()
    m = metrics(state)
    lines = [f"# Run metrics {TODAY}", ""] + [f"- {k}: {v}" for k, v in m.items()]
    (STATE.parent / "metrics.md").write_text("\n".join(lines) + "\n")
    existing = set()
    if LEDGER.exists():
        with LEDGER.open(newline="") as f:
            existing = {(r["company"].lower(), r["title"].lower()) for r in csv.DictReader(f)}
    new_rows = [j for j in state["jobs"].values() if j["status"] in ("built", "pending_materials", "verified", "link_only")
                and (j["company"].lower(), j["title"].lower()) not in existing]
    with LEDGER.open("a", newline="") as f:
        w = csv.writer(f)
        for j in new_rows:
            w.writerow([TODAY, j["company"], j["title"], j["location"], j["url"], j.get("source", "")])
    import job_feedback
    job_feedback.record_shared([j for j in state["jobs"].values()
                                if j["status"] in ("built", "pending_materials", "verified", "link_only")])
    release_lock()
    print("\n".join(lines))
    print(f"\nAdded {len(new_rows)} jobs to reported_jobs.csv. Lock released.")


def cmd_dates(_):
    """Report table: every verified job, newest first, with where each date came from and how they compare."""
    state = load()
    jobs = [j for j in state["jobs"].values() if j["status"] in ("verified", "built", "pending_materials", "link_only")]
    jobs.sort(key=lambda j: (posting_hours(j) is None, posting_hours(j) or 0, -float(j.get("fit") or 0)))
    print("Posting date: the company website's when it shows one; otherwise the job platform's, marked as such.\n")
    print("| Rank | Job Title | Company | Posted (and where the date comes from) | Priority | Official Link | "
          "Platform Date | Date Check | Relevancy Score |")
    print("|---|---|---|---|---|---|---|---|---|")
    for n, j in enumerate(jobs, 1):
        note = f" (note: {j['official_note']})" if j.get("official_note") else ""
        print(f"| {n} | {j['title']} | {j['company']} | {official_freshness(j)}{note} | {official_priority(j)} | "
              f"{j.get('official_url') or '(none found)'} | {platform_text(j)} | {date_check(j) or '-'} | "
              f"{j.get('fit', '')} |")
    flagged = [j for j in jobs if official_hours(j) is not None and platform_hours(j) is not None
               and official_hours(j) - platform_hours(j) > 24]
    if flagged:
        print("\nPLATFORM DATE WRONG BY MORE THAN A DAY:")
        for j in flagged:
            print(f"- {j['company']} | {j['title']}: {date_check(j)}")


def cmd_xray(a):
    state = load()
    done = state.setdefault("xray_done", [])
    sites = "(" + " OR ".join(f"site:{x}" for x in XRAY_SITES) + ")"
    todo = [(t, m) for t in XRAY_TITLES for m in XRAY_MODES if f"{t}|{m}" not in done]
    if not todo:
        print("All 9 X-ray searches already ran today. Do not repeat them.")
        return
    for t, m in todo[: a.n]:
        q = f'{sites} "{t}" "{m}" ("United States" OR "US")'
        print(f"{t} / {m}: https://www.google.com/search?q={urllib.parse.quote_plus(q)}&tbs=qdr:d")
        done.append(f"{t}|{m}")
    save(state)
    print(f"{len(todo) - min(a.n, len(todo))} X-ray searches left today.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start")
    p = sub.add_parser("add")
    for f in ("--source", "--company", "--title", "--url"):
        p.add_argument(f, required=True)
    p.add_argument("--location"); p.add_argument("--tier"); p.add_argument("--mode")
    p.add_argument("--posted"); p.add_argument("--hours", type=float); p.add_argument("--fit", type=float)
    p.add_argument("--note")
    p = sub.add_parser("next"); p.add_argument("--n", type=int, default=5)
    p = sub.add_parser("mark"); p.add_argument("id")
    p.add_argument("status", choices=["verified", "rejected", "built", "pending_materials", "link_only", "worth", "pending"])
    p.add_argument("--reason")
    p.add_argument("--official-date", "--employer-date", dest="official_date")
    p.add_argument("--official-url", "--employer-url", dest="official_url")
    p.add_argument("--official-how"); p.add_argument("--official-not-found", action="store_true")
    sub.add_parser("dates"); sub.add_parser("prune")
    p = sub.add_parser("xray"); p.add_argument("--n", type=int, default=3)
    sub.add_parser("metrics"); sub.add_parser("finish"); sub.add_parser("plan-docs"); sub.add_parser("cleanup")
    a = ap.parse_args()
    # The run and the Document Agent can both write the state: one command at a time.
    RUNS.mkdir(parents=True, exist_ok=True)
    guard = (RUNS / ".state_lock").open("w")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX)
    except OSError:
        pass  # some shared folders have no file locks; state writes are still atomic
    {"start": cmd_start, "add": cmd_add, "next": cmd_next, "mark": cmd_mark,
     "metrics": cmd_metrics, "finish": cmd_finish, "plan-docs": cmd_plan_docs,
     "cleanup": cmd_cleanup, "xray": cmd_xray, "dates": cmd_dates,
     "prune": cmd_prune}[a.cmd](a)


if __name__ == "__main__":
    main()
