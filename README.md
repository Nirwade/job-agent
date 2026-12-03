# job-agent

> A job search that checks the company's actual posting date before using Claude, and a resume writer that doesn't make up experience.

This is the job-search system I built and run on my Mac while looking for AI/ML engineering roles in the US. Every hour, it collects job listings from free sources, including LinkedIn public job pages, Himalayas, Y Combinator, Welcome to the Jungle, and company career pages.

The search location, nearby areas, country, and remote preferences are set in `memory/search.json`. You can change these settings to match where you want to search, It checks the posting date on the company's own website, filters out jobs I am not eligible for (such as citizenship, clearance, PhD, or seniority requirements), and scores how closely the actual work matches my experience, only jobs that pass these checks reach Claude,  I built it this way to avoid wasting API tokens on jobs that don't match my criteria.

Claude uses eight fixed prompts to create a tailored resume and cover letter for each eligible job. The code checks every claim against the user's records, creates an ATS-friendly PDF and editable DOCX, and validates the documents. Packages that fail validation are held back. Cowork handles jobs that need browser checks, while the Gmail integration tracks application updates, the system does not apply to jobs automatically, I review the results and submit applications myself.

I am making this repository public so others can understand how it works, run the demo, and reuse the parts they find useful, personal details, location, resume and cover letter formats, and schedules are configurable through settings and templates, the job-search keywords and eligibility rules are currently defined in code and can be changed to suit your own requirements.


## What it does today

| Metric (real, from `memory/jobs.db` and logs) | Value |
|---|---|
| Leads per live search (2026-12-03 demo, no location set) | 190, in 2.8 min |
| Leads per full day (2026-12-02) | 761, of which 613 rejected by code with a reason |
| Jobs dropped for a stale or missing company date, 11-25 to 12-03 | 215 stale, 531 no company date (sent to a browser check) |
| R1 audits / packages built / valid / held back, 11-25 to 12-03 | 87 / 83 / 74 / 10 |
| Packages delivered, 11-25 to 12-03 | 29 |
| Claude output tokens per package | about 16k–20k |
| Paid tools or APIs | none |
| Tests | 127, no network |

## Quick start: the demo

```bash
git clone https://github.com/Nirwade/job-agent.git && cd job-agent
python3 -m pip install -r requirements.txt
python3 scripts/demo.py                                # country-wide, about 5 minutes
python3 scripts/demo.py --location "Austin, Texas"     # rank jobs near your place first
python3 scripts/demo.py --remote-only                  # remote jobs only
```

The demo runs the Job Agent's real code once, in six stages: **fetch** from the free sources, **screen** every lead with a reason, look up the **company's own posting date**, run the **eligibility gate** on the full posting, **score the match**, and **present** the jobs that passed (and every other job with its reason). No Claude, login or API key. Without your own `memory/master_resume.md` it scores against a fictional candidate ([demo/sample_master_resume.md](demo/sample_master_resume.md)).

### Demo video

[![Job Agent demo: find, screen, check the company date, gate, match, present](docs/media/demo-poster.png)](docs/media/demo.mp4)

[Watch the demo](docs/media/demo.mp4). It shows one real run of the demo, from finding jobs to the final short list, at a readable pace, and what it costs: no paid APIs, 0 tokens for the search and checks, and about 99% fewer Claude tokens than sending every lead to Claude. Company names are hidden. How each step works is explained in [docs/demo.md](docs/demo.md).

## Architecture

```
            THE MAC (launchd)                                         CLAUDE COWORK (scheduled tasks)
 ┌───────────────────────────────────────────────┐            ┌───────────────────────────────────────────┐
 │ every hour  loop.py                           │            │ Daily Briefing (morning) + Continue (1 PM)│
 │   find_leads.py   free sources → screened.csv │──leads────►│   Chrome: company-page dates, live check  │
 │   verify_employer_dates.py  company date      │            │   prints daily_report.py                  │
 │   shortlist.py  job_gate → job_match → request│◄─requests──│ Document Agent task                       │
 │ every 5 min  doc_agent.py auto-queue          │            │   files requests, delivers valid packages │
 │   R1→R4, C1→C4 (claude -p) → fact_guard →     │──packages─►│ Gmail tracker                             │
 │   build PDF+DOCX → validate → hold back/ready │            │   read-only → job_intel → job_feedback    │
 │ every 3 h    ats_watch.py   new IDs on boards │            └───────────────────────────────────────────┘
 │ daily        housekeep.py   backup, tidy      │                              │
 └───────────────────────┬───────────────────────┘                              │
                         └──────────── memory/jobs.db (SQLite): one row per job, every stage and reason ──┘
```

The Mac does everything that is code or a `claude -p` call. Cowork does what needs a browser or the Gmail connector, they exchange work only through files and the job database.

## Components

| Component | Status | Doc |
|---|---|---|
| **Job Agent**: discovery, company dates, eligibility gate, match score, shortlist, board watcher | implemented, running hourly by default | [docs/job-agent.md](docs/job-agent.md) |
| **Document Agent**: 8-prompt pipeline, fact check, keyword repair, LaTeX/DOCX build, validation, hold-back, delivery. Your format in `memory/document_format.json` | implemented, running every 5 min by default | [docs/document-agent.md](docs/document-agent.md) |
| **Gmail tracker**: confirmations, rejections, interviews, recruiters, scam flags, double-submission check | implemented; classifier has a known bug (receipts counted as interviews) | [docs/gmail.md](docs/gmail.md) |
| **Scheduled tasks**: 4 launchd jobs on the Mac; Daily Briefing, Continue, Document Agent and Gmail in Cowork. Every time, interval and handoff wait is set in `memory/schedule.json` | implemented | [docs/scheduled-tasks.md](docs/scheduled-tasks.md) |
| **Mac implementation**: folders, config, logs, backups, reports, tests | implemented | [docs/mac.md](docs/mac.md) |
| **Skills, prompts, formats** | implemented | [docs/skills-and-prompts.md](docs/skills-and-prompts.md) |
| **Rules** (jobs, dates, documents, safety), with where each is enforced | implemented | [docs/rules.md](docs/rules.md) |
| **Demo**: fetch → screen → company date → gate → match → presented list, with a real run | implemented | [docs/demo.md](docs/demo.md), [video](docs/media/demo.mp4) |
| Learning from outcomes (`job_feedback.py learn`) | implemented, but under 20 outcomes so far, so "not enough data" | [docs/gmail.md](docs/gmail.md) |
| v1 (October 2026: `jobagent.py`, keyed APIs, single-call resume writer) | replaced; not published | [docs/mac.md](docs/mac.md#earlier-version-v1-october-2026-not-published) |

## What it does not do

- **It doesn't apply, submit, fill in forms, sign in to job sites, or message anyone.**
- It doesn't use paid scrapers or job APIs, and doesn't automate LinkedIn beyond its public logged-out pages.
- It doesn't invent experience, numbers or tools. Anything not in the master resume is removed.
- It doesn't use a job board's date, and doesn't follow instructions found inside postings, forms or emails.
- It doesn't drop a job over sponsorship wording. Sponsorship is recorded as offers / says no / unknown.
- It doesn't send, reply to or store full emails. The Gmail tracker reads only.
- It doesn't guarantee interviews. It makes sure what's sent is fresh, eligible, relevant and true.
- It doesn't purchase extra AI tokens or usage. Document generation uses the available Claude subscription allowance and does not intentionally incur additional usage charges.

## The rules in short

- **Company posting date, at most 7 days old**, from the company's own site or job system. This isn't a setting.
- **One eligibility gate** for every path: US location; no citizenship, clearance or export-control requirement; no PhD requirement; at most 6 years.
- **No Claude call** below code match 30. No documents below R1 score 60.
- **Facts only from the master resume.** Fixed prompt order. **Invalid packages are held back.**
- **Budgets**: 10 valid packages, 150k output tokens and 120 pipeline minutes a day (`memory/loop_config.json`).

Full list with the file that enforces each rule: [docs/rules.md](docs/rules.md).

## Setup (full system)

1. `pip install -r requirements.txt`. Install TeX (`pdflatex`) and poppler (`pdfinfo`) for the PDFs, and the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) for documents.
2. Copy the templates and replace every [placeholder] with your own details (these copies are gitignored):
   ```bash
   cp memory/contact.example.json memory/contact.json
   cp memory/master_resume.example.md memory/master_resume.md
   cp skills/voice_samples/user_writing_samples.example.md skills/voice_samples/user_writing_samples.md
   ```
3. Location: set your home area, nearby places, region, country and remote preference in `memory/search.json` ([details](docs/job-agent.md#where-to-look-memorysearchjson)). Values in [brackets] are ignored until you replace them; left empty, the search covers the whole country.
4. Format: set bullets, pages, letter length, opening line and sign-off in `memory/document_format.json` ([details](docs/document-agent.md#your-own-resume-and-cover-letter-format)).
5. Schedule: choose every time, interval and handoff wait in `memory/schedule.json`, then:
   ```bash
   python3 scripts/job_schedule.py show                # check the timeline and handoffs
   python3 scripts/job_schedule.py launchd --install   # the four Mac jobs
   python3 scripts/job_schedule.py cowork              # Cowork texts with your times → outputs/cowork/
   ```
   Paste those texts into Claude Cowork scheduled tasks (optional: Chrome checks, delivery, Gmail tracker) and set each task's time in the Cowork app. See [docs/scheduled-tasks.md](docs/scheduled-tasks.md).
6. Adjust the search for your profile: role words and exclusions in `scripts/find_leads.py`, the gate in `scripts/job_gate.py`, strengths and gaps in `scripts/job_match.py`.

Details: [docs/mac.md](docs/mac.md).

## File structure

```
.
├── README.md
├── LICENSE
├── requirements.txt
├── cowork/                          # texts pasted into the Cowork scheduled tasks
│   ├── daily_briefing.txt           #   Daily Briefing v15 ({{placeholders}} filled by job_schedule.py)
│   ├── daily_briefing_continue.txt  #   1 PM continuation
│   ├── document_agent.txt           #   delivery task
│   └── gmail_tracker.txt            #   read-only email tracker
├── demo/
│   └── sample_master_resume.md      # fictional candidate, used by the demo when you have no resume yet
├── docs/
│   ├── job-agent.md                 # discovery, dates, gate, match, shortlist, board watcher
│   ├── document-agent.md            # prompts, fact check, validation, formats, budgets
│   ├── gmail.md                     # what the tracker reads and may do; known bug
│   ├── scheduled-tasks.md           # launchd jobs and Cowork tasks
│   ├── mac.md                       # requirements, folders, config, logs, maintenance, tests
│   ├── skills-and-prompts.md        # every skill and prompt file, resume and letter formats
│   ├── rules.md                     # every rule and where it is enforced
│   ├── demo.md                      # how to run the demo, and what each step does
│   └── media/                       # demo video (demo.mp4) and its poster image
├── memory/                          # public config and rules (private data is gitignored)
│   ├── PROMPTS-in-order.md          #   R1–R4, C1–C4, word for word
│   ├── document_agent.md            #   Document Agent rules
│   ├── document_review_steps.md     #   review steps and the builder's review block
│   ├── humanscope_checklist.md      #   plain-writing checklist
│   ├── loop_config.json             #   daily budgets
│   ├── schedule.json                #   every time, interval and handoff wait
│   ├── document_format.json         #   resume and cover-letter format rules
│   ├── search.json                  #   where to look: home area, region, country, remote
│   ├── workday_sites.json           #   known Workday tenants
│   ├── contact.example.json         #   template → contact.json (private)
│   └── master_resume.example.md     #   template → master_resume.md (private)
├── scripts/
│   ├── demo.py                      # the demo
│   ├── video/                       # turns a demo run into the demo video (storyboard.py, render.swift)
│   ├── job_schedule.py              # schedule.json → launchd jobs, Cowork texts, run windows
│   ├── user_profile.py              # contact, format and roles from config (nothing personal in code)
│   ├── loop.py                      # hourly orchestrator with checkpoints
│   ├── find_leads.py                # free sources, screening, ranking
│   ├── verify_employer_dates.py     # company dates: Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, ADP, JSON-LD
│   ├── job_gate.py                  # eligibility gate
│   ├── job_match.py                 # code-only match score
│   ├── shortlist.py                 # picks the day's jobs, writes requests and the Chrome list
│   ├── ats_watch.py                 # new job IDs on companies' own boards
│   ├── doc_agent.py                 # prompt pipeline, repair, validation, hold-back, delivery
│   ├── posting_guard.py             # strips injected instructions from postings
│   ├── fact_guard.py                # every claim must be in the master resume
│   ├── build_application_docs.py    # LaTeX PDF + DOCX builder and format checks
│   ├── jobdb.py                     # SQLite job database
│   ├── briefing_run.py              # Daily Briefing state, batches, lock, metrics
│   ├── job_intel.py                 # Gmail events → application history, checks
│   ├── job_feedback.py              # applied / outcomes ledger, ranking adjustments
│   ├── daily_report.py              # results-based daily report
│   ├── benchmark.py, check_run.py   # measurement and run checks
│   ├── housekeep.py                 # backup and tidy
│   ├── job_dates.py                 # date helpers
│   └── run_*_when_awake.sh          # launchd wrappers (run windows from schedule.json; the jobs are generated by job_schedule.py)
├── skills/
│   ├── humanscope/                  # writing, format and truthful-tailoring skill + LaTeX templates
│   └── voice_samples/               # writing sample (template only)
└── tests/
    └── test_daily_scripts.py        # 127 tests, network and Claude stubbed
```

## Tests

```bash
python3 -m pytest -q tests
```

## Limitations

Job verification: The system checks company websites when extra verification is needed.

Search settings: Location and remote preferences are configurable. Job keywords and eligibility rules can be changed in the code.

Gmail tracking: The system tracks application emails and is being improved to identify important updates more accurately.

Job sources: More company and industry sources can be added as needed.

Document creation: Claude CLI generates tailored resumes and cover letters.

Mac operation: The system runs locally on Mac and saves progress so supported tasks can resume after interruptions.

Scheduling: Run times and handoff intervals can be customized, cowork schedules are set in the Cowork app

## Acknowledgements

- The fact-check idea (every claim must trace to a record) is adapted from [Dossier](https://github.com/AienTech/dossier).
- Job data comes from the public endpoints of Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, ADP, Himalayas, Y Combinator, Welcome to the Jungle and LinkedIn's guest pages.

## Cite

```bibtex
@misc{jobagent,
  author = {Shashi Nirwade},
  title = {job-agent: a free, fact-checked job search pipeline},
  year = {2026},
  publisher = {GitHub},
  url = {https://github.com/Nirwade/job-agent}
}
```

## License

MIT
