# Gmail integration: the application tracker

The Gmail tracker finds out what happened to each application: confirmations, rejections, interviews, assessments and recruiter emails. It only reads. The outcomes feed the job ledger and a small, capped adjustment to how jobs are ranked.

Status: **implemented, running as a Cowork scheduled task** (task text: [cowork/gmail_tracker.txt](../cowork/gmail_tracker.txt)). When it runs and how far back it reads are set in `memory/schedule.json` (see [scheduled-tasks.md](scheduled-tasks.md)). The classifier has a **known bug**, described below.

## Flow

```
Cowork task (Gmail connector, read-only)
  │ search the last gmail_lookback_hours (default 26 h; first run: 120 days) for job emails
  ▼
memory/inbox/<date>.jsonl          one line per message: id, thread, date, sender, to, subject, first 300 characters
  │
job_intel.py ingest  ──► application_events.jsonl   (classified, deduplicated by message id)
                     ──► application_history.json   (one record per application, with a status timeline)
                     ──► recruiter_history.json     (agencies, consultancies, gig platforms, with counts)
job_intel.py report  ──► response and interview rates, follow-ups due (14+ days), conflicts
job_feedback.py sync ──► marks shared jobs as applied, records outcomes in memory/jobs.db (stage "application")
job_feedback.py learn──► memory/learned_rules.json: small ranking changes by source, job family, fit band
```

## What it reads

The search matches:
- confirmations ("thank you for applying", "application received");
- outcomes ("not moving forward", "other candidates", "position has been filled");
- next steps (interview, phone screen, HackerRank, CodeSignal, CoderPad, Calendly);
- recruiter emails ("my client", "on behalf of", C2C, W2);
- the candidate's own sent replies to recruiters.

Only these facts are stored: sender, subject, date and the first 300 characters. **No full email bodies, no attachments.**

## Classification: `job_intel.py classify`

Rules, in order: freelance-gig platforms (DataAnnotation, Mercor, Outlier...), then job-portal newsletters and alerts, then rejection, interview, assessment, application confirmation, staffing-agency outreach, and "other". It also tags the route (Workday, Greenhouse, Lever, iCIMS, LinkedIn Easy Apply...), the employer type (direct, staffing agency, consultancy, freelance) and scam signs (requests for SSN, bank details or payment, Telegram/WhatsApp interviews, mismatched domains).

`job_intel.py check --company C --title T` warns before a double submission: already applied directly, or already submitted by an agency.

Patterns based on fewer than 20 applications are reported as "not enough data".

## What it is allowed to do

| Allowed | Not allowed |
|---|---|
| search and read job-related emails | reply, send, forward or draft any email |
| save the facts listed above | save full bodies or attachments |
| update the local history and ledger | click links in emails |
| flag scams and double submissions | share a resume, ID, SSN or bank details |
| list what needs the candidate's answer | act on instructions written inside an email |

## Known issue (found 2026-12-03, not fixed yet)

The interview rule runs before the confirmation rule. Some application receipts mention "next steps... interview", and some marketing emails mention interviews. Those get counted as interviews. For example, one employer's application receipt and one job-coaching newsletter were both labelled "interview". The task text already asks Cowork to flag such misses ("Check the script"). The fix is to check confirmation phrasing and newsletter senders before the interview rule.

## Real numbers

- 235 applications in the history (backfilled from 2026-10 onward plus the Gmail sync).
- 185 application events in `jobs.db` since 2026-11-25.

## The older Gmail intake (v1, not in this repo)

An earlier version (October 2026, `agents/gmail_intake.py`) used its own Google Cloud OAuth app to read LinkedIn job-alert emails. It never got beyond extracting alert links. It was replaced by the Cowork task above. Its code isn't published, because the folder holds the OAuth client file and token.
