# Scheduled tasks

Two schedulers run the system. The **Mac** (launchd) runs everything that is code or a `claude -p` call. **Claude Cowork** scheduled tasks run what needs a browser, the Gmail connector or a written report. **You choose every time and gap**: they're all in [memory/schedule.json](../memory/schedule.json), and `scripts/job_schedule.py` turns that file into the Mac jobs and into ready-to-paste Cowork texts.

## Choose your schedule

```bash
nano memory/schedule.json                       # times, intervals, hours, handoff waits
python3 scripts/job_schedule.py show            # the whole timeline and every handoff, as configured
python3 scripts/job_schedule.py launchd --install   # write and load the four Mac jobs with your intervals
python3 scripts/job_schedule.py cowork          # Cowork texts with your times filled in → outputs/cowork/
```

Then paste each text from `outputs/cowork/` into its Cowork scheduled task, and set the task's time in the Cowork app to the time `job_schedule.py cowork` prints. Cowork's own schedule can't be set from code. Re-run `launchd --install` after changing a Mac interval. The hours, refresh interval and lock are read on every run, so changing them needs no reinstall.

## The settings

```jsonc
{
 "timezone": "America/New_York",
 "mac": {
  "leads":       {"check_every_minutes": 10, "refresh_every_minutes": 55, "start_hour": 5, "end_hour": 23},
  "documents":   {"check_every_minutes": 5, "start_hour": 6, "end_hour": 23, "jobs_per_run": 3, "stale_lock_minutes": 90},
  "board_watch": {"every_minutes": 180},
  "backup":      {"every_minutes": 360}
 },
 "cowork": {
  "daily_briefing": "06:30", "daily_briefing_continue": "13:00",
  "document_agent": ["08:00", "15:00"], "gmail_tracker": "09:00"
 },
 "handoffs": {
  "cowork_waits_for_mac_poll_minutes": 2, "cowork_waits_for_mac_max_minutes": 20,
  "gmail_lookback_hours": 26, "gmail_first_run_days": 120
 }
}
```

The values shown are the defaults the system was run with. Any of them can be changed.

| Setting | What it controls | Used by |
|---|---|---|
| `timezone` | what "today" and every hour above mean, on the Mac and in Cowork | `job_dates.py`, `job_schedule.py` |
| `mac.leads.check_every_minutes` | how often launchd wakes the lead job | launchd `StartInterval` |
| `mac.leads.refresh_every_minutes` | a new search only when the lead file is older than this; otherwise the pass resumes unfinished stages | `loop.py` |
| `mac.leads.start_hour` / `end_hour` | the window searches may run in | `run_leads_when_awake.sh` |
| `mac.documents.check_every_minutes` | how often the Document Agent looks for requests (it also starts at once when a request file lands) | launchd |
| `mac.documents.start_hour` / `end_hour` | the window documents may be written in | `run_docs_when_awake.sh` |
| `mac.documents.jobs_per_run` | jobs taken per Document Agent run | `doc_agent.py auto-queue --limit` |
| `mac.documents.stale_lock_minutes` | after this, a run that didn't finish no longer blocks the next | `run_docs_when_awake.sh` |
| `mac.board_watch.every_minutes` | company-board watcher interval | launchd |
| `mac.backup.every_minutes` | backup check interval (backs up once a day) | launchd |
| `cowork.*` | the time each Cowork task should run; filled into the texts and printed for you to set | `job_schedule.py cowork` |
| `handoffs.cowork_waits_for_mac_*` | how often and how long a Cowork task waits for the Mac (lead file, finished packages) | Daily Briefing, Document Agent texts |
| `handoffs.gmail_lookback_hours` | how far back each Gmail run reads; keep it above 24 h so a late run misses nothing | Gmail tracker text |
| `handoffs.gmail_first_run_days` | how far back the very first Gmail run reads | Gmail tracker text |

Budgets (packages, tokens, minutes per day) are separate, in [memory/loop_config.json](../memory/loop_config.json).

## The parts and their handoffs

```
 Mac: lead job  ──(lead file, every refresh_every_minutes, inside start_hour–end_hour)──►  Cowork: Daily Briefing
      │                                                        waits for the file: every poll minutes, up to max minutes
      │ shortlist writes a request file
      ▼
 Mac: Document Agent  ◄── starts at once on a new request file, else every check_every_minutes
      │ valid package in outputs/applications/
      ▼
 Cowork: Document Agent task  ── waits for packages: every poll minutes, up to max minutes;
                                 what isn't ready is delivered by its next run
 Cowork: Daily Briefing Continue ── resumes the morning run's saved state (overlap lock: never two at once)
 Cowork: Gmail tracker ── reads the last gmail_lookback_hours → job_intel → job_feedback → jobs.db
 Mac: board watcher, backup ── independent
```

Rules that hold whatever times you choose:
- **The Mac and Cowork only exchange files** (`outputs/leads/`, `outputs/applications/requests/`, packages) and `memory/jobs.db`. Neither waits on the other forever. A Cowork task that runs out of waiting time reports "Mac will retry", and its next run picks the work up.
- **Runs never overlap.** `briefing_run.py` holds a lock for the Daily Briefing and its continuation. The Document Agent wrapper holds a lock until `stale_lock_minutes`.
- **Interrupted work resumes.** The lead loop has stage checkpoints. The Document Agent saves each prompt answer. The briefing saves after every job.
- **Order of a day.** For the Daily Briefing to have a fresh lead file, its time should come at least one `refresh_every_minutes` after `mac.leads.start_hour`. If it comes earlier, it waits for up to `cowork_waits_for_mac_max_minutes` and then reports "lead file not ready". For the Document Agent task to find packages, it should run after the Mac's document window opens.

## The tasks

### On the Mac (launchd): implemented

| Job | Label | Runs |
|---|---|---|
| Lead refresh | `com.jobagent.leads` | `run_leads_when_awake.sh` → `loop.py`: find_leads → verify_employer_dates → shortlist |
| Documents | `com.jobagent.docs` | `run_docs_when_awake.sh` → `doc_agent.py auto-queue` |
| Company-board watcher | `com.jobagent.ats` | `ats_watch.py` |
| Backup and tidy | `com.jobagent.backup` | `housekeep.py daily` |

launchd starts nothing while the Mac sleeps. The wrappers skip runs outside their window, the lead wrapper also skips a run when the Mac is offline, and both keep the Mac awake (`caffeinate -i`) during a pass.

### In Claude Cowork: implemented (texts in `cowork/`, with `{{...}}` placeholders that `job_schedule.py cowork` fills)

| Task | Text | Does |
|---|---|---|
| Daily Briefing | [daily_briefing.txt](../cowork/daily_briefing.txt) | waits for the Mac's lead file, checks jobs that need a browser (company-page date, live listing) in Chrome, runs the Google ATS searches, saves each step with `briefing_run.py`, prints `daily_report.py` and adds only what it found in Chrome. Never writes documents. |
| Daily Briefing Continue | [daily_briefing_continue.txt](../cowork/daily_briefing_continue.txt) | resumes the same run from its saved state; stops if another run holds the lock |
| Document Agent | [document_agent.txt](../cowork/document_agent.txt) | delivers packages the Mac validated (`ready`, `delivered`), files requests for jobs checked in Chrome, waits for the Mac |
| Gmail tracker | [gmail_tracker.txt](../cowork/gmail_tracker.txt) | see [gmail.md](gmail.md) |

Cowork's shell has a network allowlist, so live checks from Cowork's shell fail. The Cowork tasks pass the date they read in Chrome, and the Mac does the fetching.

### Older or disabled

| Task | State |
|---|---|
| `daily-job-brief` (Claude Code scheduled task: 2 newest jobs from each of 6 sources, a resume each) | disabled; replaced by the Mac loop plus the Daily Briefing |

## Not done by any schedule

- No task applies to jobs, fills in forms or signs in to job sites.
- No task sends email or messages.
