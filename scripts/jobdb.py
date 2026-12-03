#!/usr/bin/env python3
"""The job database: one row per job, the stage it reached, and why. Every stage reads and writes it, so a job is
never evaluated twice and every handoff is recorded (memory/jobs.db, SQLite, no server).

A job's key is its company and title, normalised, so the same job seen on LinkedIn, Welcome to the Jungle and the
company's own board is one row.

Stages, in order (status in brackets):
  discovered        found by find_leads.py
  verification      company_date (fresh, on the company's own site), stale, no_company_date
  eligibility       eligible, ineligible
  matching          matched (score saved, reused), mismatch  (code only)
  audit             strong, weak                             (Claude R1)
  documents         requested, retry (attempt did not finish), waiting (usage limit or network), built, valid,
                    invalid, failed (3 attempts used)
  delivery          delivered, submitted

    jobdb.py show "<company>" "<title>"     one job and its history
    jobdb.py today                          counts per stage and status for today
    jobdb.py backfill                       load past requests and packages (run once)
"""
import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "memory" / "jobs.db"
FRESH_DAYS = 7          # the one freshness rule: documents only for jobs the company posted at most 7 days ago
# statuses that cost Claude tokens or are final: a job in one of these is never evaluated again
DONE = {"weak", "strong", "requested", "built", "valid", "invalid", "delivered", "submitted", "ineligible",
        "mismatch", "stale", "failed", "not_us", "rejected"}
AGGREGATORS = ("linkedin.com", "indeed.com", "glassdoor", "ziprecruiter", "himalayas.app", "welcometothejungle",
               "hiring.cafe", "ycombinator.com", "freehire", "google.com", "jobgether", "builtin.com")


def key(company, title):
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    company = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|plc|gmbh)\b", "", norm(company)).strip()
    return f"{company}|{norm(title)}"


PENDING = ROOT / "memory" / "jobdb_pending.jsonl"   # writes made where SQLite cannot lock the file (Cowork's bridge)
SCHEMA = """
        create table if not exists jobs (
            key text primary key, company text, title text, url text, official_url text, source text,
            first_seen text, last_seen text, official_date text, official_how text, platform_claim text,
            stage text, status text, reason text, match_code integer, match_r1 integer, updated text);
        create table if not exists events (
            key text, at text, stage text, status text, detail text);
        create index if not exists ev_key on events(key);
        create index if not exists ev_at on events(at);
        create table if not exists date_checks (url text primary key, checked text, result text);
        create table if not exists postings (url text primary key, fetched text, text text);"""


def connect():
    """The database. Where SQLite cannot lock the file (Cowork runs commands on the Mac through a remote bridge, and
    there every open failed with "disk I/O error" on 2026-11-26), it is opened read-only without locking, and
    record() queues its writes in memory/jobdb_pending.jsonl; the Mac's own next run applies them."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    try:
        c = sqlite3.connect(DB, timeout=30)
        c.row_factory = sqlite3.Row
        c.executescript(SCHEMA)
        _apply_pending(c)
        return c
    except sqlite3.OperationalError:
        c = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True, factory=ReadOnly)
        c.row_factory = sqlite3.Row
        return c


class ReadOnly(sqlite3.Connection):
    read_only = True


def _apply_pending(c):
    if not PENDING.exists():
        return
    work = PENDING.with_suffix(".applying")
    try:
        PENDING.rename(work)
    except OSError:
        return
    for line in work.read_text().splitlines():
        try:
            e = json.loads(line)
            _write(c, e["company"], e["title"], e["stage"], e["status"], e["reason"], e["fields"], e["at"])
        except (ValueError, KeyError):
            continue
    c.commit()
    work.unlink()


def date_cache():
    """Earlier company-date checks, by lead link: {url: result with "_checked"}."""
    with connect() as c:
        return {r["url"]: {**json.loads(r["result"]), "_checked": r["checked"]}
                for r in c.execute("select * from date_checks")}


def save_date_check(url, result):
    if not url:
        return
    keep = {k: v for k, v in result.items() if k.startswith("official")}
    try:
        with connect() as c:
            c.execute("insert or replace into date_checks values (?,?,?)", (url, now(), json.dumps(keep)))
    except sqlite3.OperationalError:
        pass                              # a read-only open: the Mac checks it again next time


def cached_posting(url, max_hours=24):
    """The posting text fetched for this link within max_hours, or None (saves fetching it again every hour)."""
    if not url:
        return None
    with connect() as c:
        r = c.execute("select fetched, text from postings where url=?", (url,)).fetchone()
    return r["text"] if r and hours_ago(r["fetched"]) < max_hours else None


def save_posting(url, text):
    if url and text:
        try:
            with connect() as c:
                c.execute("insert or replace into postings values (?,?,?)", (url, now(), text))
        except sqlite3.OperationalError:
            pass


def hours_ago(iso_local):
    try:
        return (job_dates.now_local().replace(tzinfo=None) - dt.datetime.fromisoformat(iso_local[:19])).total_seconds() / 3600
    except ValueError:
        return 1e9


def now():
    return job_dates.now_local().isoformat(timespec="seconds")


def get(company, title):
    with connect() as c:
        r = c.execute("select * from jobs where key=?", (key(company, title),)).fetchone()
        return dict(r) if r else None


def already_done(company, title):
    """The status that means this job was already handled (and must not be evaluated or sent to Claude again)."""
    r = get(company, title)
    return r["status"] if r and r["status"] in DONE else None


def record(company, title, stage, status, reason="", **fields):
    """Set a job's stage and status (creating the row if needed) and add the event to its history."""
    fields = {f: v for f, v in fields.items() if v is not None}
    try:
        with connect() as c:
            if getattr(c, "read_only", False):
                raise sqlite3.OperationalError("read-only")
            _write(c, company, title, stage, status, reason, fields, now())
    except sqlite3.OperationalError:
        with PENDING.open("a") as f:      # applied by the Mac's next run; nothing is lost
            f.write(json.dumps({"company": company, "title": title, "stage": stage, "status": status,
                                "reason": reason, "fields": fields, "at": now()}) + "\n")


def _write(c, company, title, stage, status, reason, fields, t):
    k = key(company, title)
    cols = {"company": company, "title": title, "stage": stage, "status": status, "reason": (reason or "")[:500],
            "updated": t, **fields}
    if c.execute("select 1 from jobs where key=?", (k,)).fetchone():
        c.execute(f"update jobs set {', '.join(f'{x}=?' for x in cols)}, last_seen=? where key=?",
                  (*cols.values(), t, k))
    else:
        cols.update(key=k, first_seen=t, last_seen=t)
        c.execute(f"insert into jobs ({', '.join(cols)}) values ({', '.join('?' * len(cols))})", tuple(cols.values()))
    c.execute("insert into events values (?,?,?,?,?)", (k, t, stage, status, (reason or "")[:500]))


def fresh_company_date(official_date):
    """(ok, why): the strict date rule. Only a date from the company's own site, found by the Mac, counts; job
    platforms' dates and reposts never do."""
    if not official_date:
        return False, "no posting date on the company's own site"
    h = job_dates.hours_since(official_date)
    if h is None:
        return False, f"unreadable company date {official_date!r}"
    if h > FRESH_DAYS * 24:
        return False, f"posted {h / 24:.0f} days ago on the company site (limit {FRESH_DAYS})"
    return True, f"posted {h / 24:.1f} days ago on the company site"


def is_company_link(url):
    import verify_employer_dates as ved
    return bool(url) and not any(a in url.lower() for a in AGGREGATORS + ved.AGGREGATORS)


def today_counts(day=None):
    day = day or job_dates.today_local().isoformat()
    with connect() as c:
        rows = c.execute("select stage, status, count(distinct key) n from events where substr(at,1,10)=? "
                         "group by stage, status order by stage, n desc", (day,)).fetchall()
    return [dict(r) for r in rows]


def cmd_show(a):
    r = get(a.company, a.title)
    if not r:
        sys.exit("Not in the database.")
    print(json.dumps(r, indent=1))
    with connect() as c:
        for e in c.execute("select * from events where key=? order by at", (r["key"],)):
            print(f"{e['at']}  {e['stage']:12} {e['status']:16} {e['detail']}")


def cmd_today(a):
    for r in today_counts(a.day):
        print(f"{r['stage']:12} {r['status']:16} {r['n']}")


def cmd_backfill(_):
    """Past requests and packages, so jobs already handled are not evaluated again."""
    req_dir = ROOT / "outputs" / "applications" / "requests"
    n = 0
    for p in sorted(req_dir.glob("*.json")) if req_dir.exists() else []:
        r = json.loads(p.read_text())
        status = {"done": "built", "low_match": "weak", "failed": "requested", "duplicate": "built"}.get(r["status"], "requested")
        record(r["company"], r["role"], "documents" if status != "weak" else "audit", status, "backfilled from requests",
               url=r.get("url") or None, official_date=r.get("official_date") or None)
        n += 1
    plog = ROOT / "memory" / "packages_log.jsonl"
    for line in plog.read_text().splitlines() if plog.exists() else []:
        b = json.loads(line)
        if not (b.get("company") or "").startswith("TOKENTEST"):
            record(b["company"], b["role"], "documents", "valid" if b["valid"] else "invalid", "backfilled from packages log",
                   match_r1=b.get("match_r1"))
            n += 1
    print(f"backfilled {n} records")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show"); p.add_argument("company"); p.add_argument("title")
    p = sub.add_parser("today"); p.add_argument("--day")
    sub.add_parser("backfill")
    a = ap.parse_args()
    {"show": cmd_show, "today": cmd_today, "backfill": cmd_backfill}[a.cmd](a)


if __name__ == "__main__":
    main()
