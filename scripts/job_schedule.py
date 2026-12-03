#!/usr/bin/env python3
"""The schedule: when each part runs and how long one part waits for another. Everything comes from
memory/schedule.json, so you choose the times.

    job_schedule.py show                     the full timeline and handoffs, as configured
    job_schedule.py launchd [--install]      write the four Mac launchd jobs (to outputs/launchd/, or install and load them)
    job_schedule.py cowork                   ready-to-paste Cowork task texts with your times filled in (outputs/cowork/)
    job_schedule.py allowed leads|documents  exit 0 when this hour is inside the job's window (used by the run_* wrappers)
    job_schedule.py get mac.documents.jobs_per_run    print one value
"""
import argparse
import json
import plistlib
import subprocess
import sys
import datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "memory" / "schedule.json"
DEFAULTS = {
    "timezone": "America/New_York",
    "mac": {"leads": {"check_every_minutes": 10, "refresh_every_minutes": 55, "start_hour": 5, "end_hour": 23},
            "documents": {"check_every_minutes": 5, "start_hour": 6, "end_hour": 23, "jobs_per_run": 3,
                          "stale_lock_minutes": 90},
            "board_watch": {"every_minutes": 180}, "backup": {"every_minutes": 360}},
    "cowork": {"daily_briefing": "06:30", "daily_briefing_continue": "13:00", "document_agent": ["08:00", "15:00"],
               "gmail_tracker": "09:00"},
    "handoffs": {"cowork_waits_for_mac_poll_minutes": 2, "cowork_waits_for_mac_max_minutes": 20,
                 "gmail_lookback_hours": 26, "gmail_first_run_days": 120},
}


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load():
    over = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    return _merge(DEFAULTS, {k: v for k, v in over.items() if not k.startswith("_")})


def get(path, default=None):
    cur = load()
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def hour_label(h):
    return dt.time(h % 24).strftime("%-I %p")


def clock_label(hhmm):
    return dt.datetime.strptime(hhmm, "%H:%M").strftime("%-I:%M %p").replace(":00 ", " ")


# ---------------------------------------------------------------- launchd
JOBS = {   # label -> (program arguments relative to the project, interval key)
    "com.jobagent.leads": (["/bin/bash", "scripts/run_leads_when_awake.sh"], "mac.leads.check_every_minutes"),
    "com.jobagent.docs": (["/bin/bash", "scripts/run_docs_when_awake.sh"], "mac.documents.check_every_minutes"),
    "com.jobagent.ats": ([sys.executable, "scripts/ats_watch.py"], "mac.board_watch.every_minutes"),
    "com.jobagent.backup": ([sys.executable, "scripts/housekeep.py", "daily"], "mac.backup.every_minutes"),
}


def plists():
    out = {}
    for label, (args, key) in JOBS.items():
        name = label.split(".")[-1]
        p = {"Label": label, "WorkingDirectory": str(ROOT),
             "ProgramArguments": [a if a.startswith("/") else str(ROOT / a) for a in args],
             "StartInterval": int(get(key)) * 60, "RunAtLoad": False,
             "StandardOutPath": str(ROOT / "logs" / f"{name}_launchd.log"),
             "StandardErrorPath": str(ROOT / "logs" / f"{name}_launchd.log")}
        if label == "com.jobagent.docs":      # a new request starts the Document Agent at once
            p["WatchPaths"] = [str(ROOT / "outputs" / "applications" / "requests")]
        out[label] = p
    return out


def cmd_launchd(a):
    target = Path.home() / "Library" / "LaunchAgents" if a.install else ROOT / "outputs" / "launchd"
    target.mkdir(parents=True, exist_ok=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "outputs" / "applications" / "requests").mkdir(parents=True, exist_ok=True)
    for label, p in plists().items():
        f = target / f"{label}.plist"
        if a.install:
            subprocess.run(["launchctl", "unload", str(f)], capture_output=True)
        f.write_bytes(plistlib.dumps(p))
        if a.install:
            subprocess.run(["launchctl", "load", str(f)], check=False)
        print(f"{'installed' if a.install else 'wrote'} {f}  (every {p['StartInterval'] // 60} min)")


# ---------------------------------------------------------------- Cowork texts
def fills():
    c = load()
    return {
        "LEAD_REFRESH_MINUTES": c["mac"]["leads"]["refresh_every_minutes"],
        "LEADS_START": hour_label(c["mac"]["leads"]["start_hour"]),
        "LEADS_END": hour_label(c["mac"]["leads"]["end_hour"]),
        "DOCS_EVERY_MINUTES": c["mac"]["documents"]["check_every_minutes"],
        "HANDOFF_POLL_MINUTES": c["handoffs"]["cowork_waits_for_mac_poll_minutes"],
        "HANDOFF_MAX_MINUTES": c["handoffs"]["cowork_waits_for_mac_max_minutes"],
        "CONTINUE_TIME": clock_label(c["cowork"]["daily_briefing_continue"]),
        "GMAIL_TIME": clock_label(c["cowork"]["gmail_tracker"]),
        "GMAIL_LOOKBACK_HOURS": c["handoffs"]["gmail_lookback_hours"],
        "GMAIL_FIRST_RUN_DAYS": c["handoffs"]["gmail_first_run_days"],
        **search_fills(),
    }


def search_fills():
    """Where to look, from memory/search.json, for the Daily Briefing text."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import user_profile
    s = user_profile.search_config()
    home = s["home"]["label"] or "home area not set"
    return {"HOME_AREA": ", ".join(s["home"]["places"]) or home, "HOME_LINKEDIN": s["home"]["linkedin_location"] or home,
            "HOME_RADIUS": s["home"]["radius_miles"], "NEARBY": ", ".join(s["nearby"]["places"]) or "none set",
            "REGION": s["region"]["label"] or "your region", "REGION_LINKEDIN": s["region"]["linkedin_location"]
            or s["region"]["label"] or s["country"], "COUNTRY": s["country"]}


def render(text):
    for k, v in fills().items():
        text = text.replace("{{" + k + "}}", str(v))
    return text.replace("~/job-agent", str(ROOT))


def cmd_cowork(_):
    out = ROOT / "outputs" / "cowork"
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted((ROOT / "cowork").glob("*.txt")):
        (out / f.name).write_text(render(f.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"wrote {out / f.name}")
    c = load()["cowork"]
    print("\nSet these times on the Cowork scheduled tasks:")
    for task, when in c.items():
        print(f"  {task:<25} {', '.join(clock_label(w) for w in ([when] if isinstance(when, str) else when))}")


# ---------------------------------------------------------------- the timeline
def cmd_show(_):
    c, m, h = load(), load()["mac"], load()["handoffs"]
    lines = [f"Time zone: {c['timezone']}", "", "On the Mac (launchd):",
             f"  leads       every {m['leads']['check_every_minutes']} min, {hour_label(m['leads']['start_hour'])}"
             f"-{hour_label(m['leads']['end_hour'])}; a new search when the lead file is older than "
             f"{m['leads']['refresh_every_minutes']} min, then company dates and the shortlist",
             f"  documents   every {m['documents']['check_every_minutes']} min and when a request file lands, "
             f"{hour_label(m['documents']['start_hour'])}-{hour_label(m['documents']['end_hour'])}; up to "
             f"{m['documents']['jobs_per_run']} jobs a run; a run older than {m['documents']['stale_lock_minutes']} min "
             f"no longer blocks the next",
             f"  boards      every {m['board_watch']['every_minutes']} min",
             f"  backup      every {m['backup']['every_minutes']} min (works once a day)", "", "In Cowork (set in the app):"]
    for task, when in c["cowork"].items():
        lines.append(f"  {task:<25} {', '.join(clock_label(w) for w in ([when] if isinstance(when, str) else when))}")
    lines += ["", "Handoffs:",
              f"  Job Agent -> Document Agent   a shortlist request starts the Document Agent at once (file watch); "
              f"otherwise within {m['documents']['check_every_minutes']} min",
              f"  Mac -> Daily Briefing         the briefing waits for today's lead file: every "
              f"{h['cowork_waits_for_mac_poll_minutes']} min, up to {h['cowork_waits_for_mac_max_minutes']} min",
              f"  Cowork -> Mac (documents)     the Document Agent task waits for packages: every "
              f"{h['cowork_waits_for_mac_poll_minutes']} min, up to {h['cowork_waits_for_mac_max_minutes']} min; "
              "later ones are delivered by its next run",
              f"  Gmail -> ledger               each run reads the last {h['gmail_lookback_hours']} h "
              f"(first run: {h['gmail_first_run_days']} days); keep it above 24 h so a late run misses nothing"]
    print("\n".join(lines))


def cmd_allowed(a):
    w = get(f"mac.{a.job}")
    hour = dt.datetime.now().hour
    sys.exit(0 if w and w["start_hour"] <= hour < w["end_hour"] else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").set_defaults(f=cmd_show)
    p = sub.add_parser("launchd")
    p.add_argument("--install", action="store_true")
    p.set_defaults(f=cmd_launchd)
    sub.add_parser("cowork").set_defaults(f=cmd_cowork)
    p = sub.add_parser("allowed")
    p.add_argument("job", choices=["leads", "documents"])
    p.set_defaults(f=cmd_allowed)
    p = sub.add_parser("get")
    p.add_argument("path")
    p.set_defaults(f=lambda a: print(get(a.path, "")))
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
