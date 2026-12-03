#!/usr/bin/env python3
"""Daily safety and tidying, run on the Mac by launchd (com.jobagent.backup).

    housekeep.py backup     zip the data that cannot be recreated into ~/Backups/job-agent (keep 14 days)
    housekeep.py tidy       delete working files past their use (lead files 14 days, run data 30, temp folders 3)
    housekeep.py daily      backup, then tidy, once a day
Secrets are never put in a backup. Old files are only removed after a backup succeeded.
"""
import datetime as dt
import shutil
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUPS = Path.home() / "Backups" / "job-agent"
INCLUDE = ["memory", "scripts", "skills", "tests", "briefing-instructions", "outputs/reported_jobs.csv", "outputs/runs",
           "README.md", "PROJECT_LOG.md", "jobagent.py"]
SKIP_NAMES = {"__pycache__", ".DS_Store", ".env", ".env.local", "gmail_token.json", "gmail_credentials.json"}
KEEP_BACKUPS = 14
KEEP_LEADS_DAYS = 14
KEEP_RUNS_DAYS = 30
KEEP_TEMP_DAYS = 3
TODAY = dt.date.today()


def backup():
    BACKUPS.mkdir(parents=True, exist_ok=True)
    BACKUPS.chmod(0o700)
    path = BACKUPS / f"job-agent-{TODAY.isoformat()}.tar.gz"
    tmp = path.with_suffix(".tmp")
    with tarfile.open(tmp, "w:gz") as tar:
        for item in INCLUDE:
            p = ROOT / item
            if p.exists():
                tar.add(p, arcname=item, filter=lambda t: None if Path(t.name).name in SKIP_NAMES else t)
    tmp.replace(path)
    path.chmod(0o600)
    for old in sorted(BACKUPS.glob("job-agent-*.tar.gz"))[:-KEEP_BACKUPS]:
        old.unlink()
    print(f"backup: {path} ({path.stat().st_size // 1024} KB)")
    return path


def day_of(name):
    try:
        return dt.date.fromisoformat(name[:10])
    except ValueError:
        return None


def tidy(root=ROOT, today=TODAY):
    removed = 0
    for p in (root / "outputs" / "leads").glob("*"):
        d = day_of(p.name)
        if d and (today - d).days > KEEP_LEADS_DAYS:
            p.unlink()
            removed += 1
    for p in (root / "outputs" / "runs").glob("*"):
        d = day_of(p.name)
        if d and p.is_dir() and (today - d).days > KEEP_RUNS_DAYS:
            shutil.rmtree(p)
            removed += 1
    for p in (root / "outputs" / "applications" / "_temp").glob("*"):
        d = day_of(p.name)
        if d and p.is_dir() and (today - d).days > KEEP_TEMP_DAYS:
            shutil.rmtree(p)
            removed += 1
    print(f"tidy: removed {removed} old items")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "daily"
    if cmd == "tidy":
        tidy()
    elif cmd == "backup":
        backup()
    else:
        if not (BACKUPS / f"job-agent-{TODAY.isoformat()}.tar.gz").exists():
            backup()
            tidy()
