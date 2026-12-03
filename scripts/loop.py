#!/usr/bin/env python3
"""The orchestrator: one hourly pass through the code-only stages, with checkpoints, so a pass stopped by sleep or
an interruption resumes at the stage that did not finish.

    discover   find_leads.py              (skipped while today's lead file is under 55 minutes old)
    dates      verify_employer_dates.py   (company dates; earlier checks reused from the job database)
    shortlist  shortlist.py               (strict date rule, eligibility, match; hands jobs to the Document Agent)

The Document Agent (doc_agent.py auto-queue, every 5 minutes) does the Claude stages under the budgets in
memory/loop_config.json. Each stage's time and result go to the "runs" table of memory/jobs.db.

    loop.py            one pass (what launchd runs)
    loop.py --status   today's stages, times and budgets
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402
import jobdb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LEADS = ROOT / "outputs" / "leads"
LOCK = Path(os.environ.get("JOBAGENT_LOOP_LOCK", "/tmp/jobagent-loop.lock"))
PY = sys.executable
STAGES = [("discover", ["scripts/find_leads.py", "--max-minutes", "20"]),
          ("dates", ["scripts/verify_employer_dates.py"]),
          ("shortlist", ["scripts/shortlist.py"])]


def config():
    p = ROOT / "memory" / "loop_config.json"
    return json.loads(p.read_text()) if p.exists() else {}


def runs_table(c):
    c.execute("create table if not exists runs (batch text, stage text, status text, started text, finished text, "
              "seconds real, detail text)")


def stage_done(batch, stage):
    with jobdb.connect() as c:
        runs_table(c)
        return c.execute("select 1 from runs where batch=? and stage=? and status='ok'", (batch, stage)).fetchone()


def failures(batch, stage):
    with jobdb.connect() as c:
        runs_table(c)
        return c.execute("select count(*) from runs where batch=? and stage=? and status='failed'",
                         (batch, stage)).fetchone()[0]


def log_stage(batch, stage, status, started, seconds, detail=""):
    with jobdb.connect() as c:
        runs_table(c)
        c.execute("insert into runs values (?,?,?,?,?,?,?)", (batch, stage, status, started, jobdb.now(),
                                                              round(seconds, 1), detail[-500:]))


def minutes_today():
    day = job_dates.today_local().isoformat()
    with jobdb.connect() as c:
        runs_table(c)
        return (c.execute("select coalesce(sum(seconds),0) from runs where substr(started,1,10)=?",
                          (day,)).fetchone()[0]) / 60


def lead_file_age_minutes(day):
    f = LEADS / f"{day}.status.json"
    if not f.exists() or '"ok": true' not in f.read_text():
        return None
    return (time.time() - f.stat().st_mtime) / 60


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def run_pass():
    cfg = config()
    day = job_dates.today_local().isoformat()
    # one pass at a time; an unfinished pass's lock expires after 90 minutes (wall clock, so sleep counts)
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 90 * 60 and alive(LOCK.read_text().strip()):
        print("Another pass is running.")
        return 0
    LOCK.write_text(str(os.getpid()))          # a lock left by a killed pass (no such process) is taken over
    try:
        import doc_agent as da
        stop = da.budget_stop()
        # only a full day's goal stops the search. A used-up Claude budget stops documents, not the code-only search:
        # on 2026-11-26 the token budget ran out at 13:38, the search stopped, and the 1 PM run had no new leads
        if stop and "valid packages" in stop:
            print(f"No search needed: {stop}.")
            return 0
        if minutes_today() >= cfg.get("max_pipeline_minutes_per_day", 10**6):
            print(f"Pipeline time budget used ({minutes_today():.0f} min today).")
            return 0
        age = lead_file_age_minutes(day)
        import job_schedule  # memory/schedule.json: mac.leads.refresh_every_minutes
        fresh = age is not None and age < job_schedule.get("mac.leads.refresh_every_minutes", cfg.get("lead_refresh_minutes", 55))
        # the batch is the lead file a pass works on: its stages resume after an interruption
        batch = f"{day}@{int((LEADS / f'{day}.status.json').stat().st_mtime)}" if fresh else f"{day}@new"
        for stage, cmd in STAGES:
            if stage == "discover" and fresh:
                continue
            if stage_done(batch, stage):
                continue
            if failures(batch, stage) >= cfg.get("max_stage_failures_per_batch", 2):
                print(f"{stage}: failed twice on this lead file; waiting for the next one.")
                return 1
            started, t0 = jobdb.now(), time.monotonic()        # monotonic: time asleep is not counted
            r = subprocess.run([PY, *cmd], cwd=ROOT, capture_output=True, text=True)
            secs = time.monotonic() - t0
            ok = r.returncode == 0
            tail = (r.stdout or "").strip().splitlines()[-1:] or [""]
            if stage == "discover" and ok:          # a new lead file starts a new batch
                batch = f"{day}@{int((LEADS / f'{day}.status.json').stat().st_mtime)}"
            log_stage(batch, stage, "ok" if ok else "failed", started, secs, tail[0] if ok else (r.stderr or "")[-400:])
            print(f"{stage}: {'ok' if ok else 'FAILED'} in {secs:.0f}s  {tail[0][:120]}")
            if not ok:
                return 1
        return 0
    finally:
        LOCK.unlink(missing_ok=True)


def status():
    day = job_dates.today_local().isoformat()
    import doc_agent as da
    with jobdb.connect() as c:
        runs_table(c)
        rows = c.execute("select * from runs where substr(started,1,10)=? order by started", (day,)).fetchall()
    for r in rows:
        print(f"{r['started'][11:16]} {r['stage']:9} {r['status']:6} {r['seconds']:6.0f}s  {r['detail'][:90]}")
    out, audits = da.usage_today()
    print(f"\nPipeline time today: {minutes_today():.0f} min; Claude today: {out:,} output tokens, {audits} audits; "
          f"budgets: {json.dumps({k: v for k, v in config().items() if not k.startswith('_')})}")
    print("Stop reason: " + (da.budget_stop() or "none (still searching)"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        status()
    else:
        import signal
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # a stop signal still releases the lock
        sys.exit(run_pass())
