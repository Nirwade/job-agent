# Job Agent: discovery, dates, eligibility, matching

The Job Agent is the code-only half of the system. It finds leads, checks when the company actually posted each job, drops jobs the candidate can't take, scores the rest, and hands the best ones to the [Document Agent](document-agent.md). No Claude call happens anywhere in this half.

Status: **implemented and running daily** on the Mac since November 2026 (launchd, see [mac.md](mac.md)).

## Pipeline

```
find_leads.py ──► outputs/leads/<date>.screened.csv   (every lead, kept or rejected, with the reason)
      │
verify_employer_dates.py ──► company posting date per lead (or "not found on the company site")
      │
shortlist.py ──► job_gate.py (eligibility) ──► job_match.py (score) ──► request files for doc_agent.py
      │                                                                  └► <date>.needs_chrome.json (no company date)
ats_watch.py (every 3 h) ──► outputs/leads/ats_new.json  (new job IDs on companies' own boards)
```

`loop.py` runs the first three as one hourly pass with checkpoints. A pass stopped by sleep resumes at the stage that didn't finish. Each stage writes its time and result to the `runs` table of `memory/jobs.db`.

## 1. Discovery: `find_leads.py`

Free sources only, no API keys, no login:

| Source | How it's read |
|---|---|
| LinkedIn | public logged-out job search pages (guest): your home area within a radius, your region, and the whole country (last hours and last day) |
| Himalayas | public JSON API |
| Y Combinator (Work at a Startup) | public job pages |
| Welcome to the Jungle | public search index |
| University job board | optional: any PeopleAdmin board (`.../postings/search`) you set in `memory/search.json` |
| FreeHire | public listing (its date is a crawl date, so it never counts as a posting date) |
| Company boards | Greenhouse, Lever, Ashby, Workday and ADP boards learned from links already seen |

Sources that need a browser or a login (HiringCafe, Handshake, X, Google ATS searches) are not fetched by code. The Cowork Daily Briefing covers them in Chrome (see [scheduled-tasks.md](scheduled-tasks.md)).

**Screening** (`judge`), applied to every lead with the reason recorded:
- Relevance is judged on the duties, not the title. The title or description must show AI/ML work.
- Location: US, US-remote or hybrid in the US; non-US jobs are dropped. With `remote_only` only remote jobs are kept. Every seniority level is kept (flagged) in your home area when `keep_all_levels` is on.
- Experience: up to 6 years. Staff, Principal and Distinguished titles are dropped. Senior and Lead titles are **kept** when the years aren't stated (changed 2026-12-02; about 70 good jobs a day were being lost).
- Hard exclusions: US citizenship, US person, security clearance, ITAR or export control; student-only roles; graduation in 2027 or later.
- **Sponsorship is recorded, never used to drop a job**: "offers sponsorship", "says no sponsorship (kept)", or "unknown (not stated)".
- Very large companies (Google, Meta, OpenAI, Anthropic...) are kept but ranked last.
- Ranking: recency group (24 h, 1–2 days, 3–7 days, older/unknown), then location tier (home area, nearby, region, major markets, remote, rest of the country; from `memory/search.json`), then company size, then fit.

Output: `outputs/leads/<date>.md`, `.json`, `.screened.csv` (with a `sponsorship` column) and `.status.json`.

### Where to look: `memory/search.json`

Nothing about location is hard-coded. Fill in your own places, or leave a list empty to skip that tier:

```json
{
 "country": "United States",
 "home":   {"label": "[Your City, State]", "linkedin_location": "", "radius_miles": 50, "places": [], "keep_all_levels": true},
 "nearby": {"label": "[Nearby cities]", "places": []},
 "region": {"label": "[Your state]", "linkedin_location": "", "places": []},
 "major_markets": ["san francisco", "seattle", "boston", "austin", "chicago", "new york", "..."],
 "remote": {"include": true, "remote_only": false},
 "university_board": {"name": "", "search_url": ""}
}
```

| Setting | Effect |
|---|---|
| `home.linkedin_location` | adds a LinkedIn search around this place (e.g. "Austin, Texas") within `radius_miles` |
| `home.places`, `nearby.places`, `region.places` | words that put a job in that ranking tier (e.g. "austin", "round rock") |
| `home.keep_all_levels` | keep senior roles in the home area (flagged) instead of dropping them |
| `region.linkedin_location` | adds a LinkedIn search across the region (e.g. "Texas, United States") |
| `country` | the country-wide LinkedIn searches |
| `remote.remote_only` / `remote.include` | only remote jobs / drop remote jobs outside your area |
| `university_board` | an optional university job board to search |

Values in `[brackets]` are placeholders and are ignored until replaced. For a one-off run, `JOB_SEARCH_LOCATION="Austin, Texas"` (or `demo.py --location`) overrides the home area. The Daily Briefing text gets the same places filled in by `job_schedule.py cowork`. The eligibility gate is written for US jobs, so a country other than the United States needs the gate's location check adapted.

## 2. Company posting date: `verify_employer_dates.py`

**Rule: the posting date comes only from the employer's own site or job system.** A job board's "2 days ago" is shown separately, labelled as the board's unverified claim, and never used.

1. If the lead already links to a company system, read the date from that system's API or the page's `JobPosting.datePosted`, and check the title matches (requisition links can be reused for a renamed job). Supported: Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, **ADP Workforce Now** (public career-center API, `PostingDate`; added 2026-12-02), and any page with JSON-LD.
2. If it's a board link (LinkedIn, Himalayas, Welcome to the Jungle, YC), look the company up on those systems by name (Workday tenants are remembered in `memory/workday_sites.json`) and match the title.
3. Otherwise: "Date not found on official company website".

A network failure is kept apart from "no date" (`FETCH_FAILED`), isn't cached, and is retried on the next pass.

## 3. Eligibility: `job_gate.py`

One gate for every way a job can arrive: the Mac's shortlist, a Cowork request, or a link the candidate pastes. It reads the company's own posting text, never a board's summary.

| Check | Fails when |
|---|---|
| location | the job isn't in the US |
| eligibility | US citizenship / US person / export control / clearance / ITAR required; graduation 2027+; PhD required; more than 6 years required |
| defense | a defense or government contractor whose posting doesn't say clearance is not required |

```bash
python3 scripts/job_gate.py --url URL --company C --title T --file jd.txt
```

## 4. Match score: `job_match.py`

A code-only estimate of the Document Agent's R1 audit score (0–100). It looks at what the job's work actually is:
- **strengths**: how much of the core work appears in the master resume (LLM/RAG/agents, NLP and conversational AI, forecasting, recommendation/GNN, MLOps, Python ML);
- **gaps**: fields that are the core of the job but absent from the resume (computer vision, robotics, quant trading, causal statistics, front-end, GPU infrastructure, credit risk...). One passing mention isn't a gap;
- **level**: years required.

Below `MIN_CODE_MATCH = 30` the job gets no Claude call.

## 5. Shortlist: `shortlist.py`

For each lead the screening kept: skip jobs already applied to, reported or requested. Then require a company date within 7 days, fetch the full posting from the company's system, run the gate and the match score, and write request files for the Document Agent (at most 15 a day, one per company). Good jobs with no company date go to `outputs/leads/<date>.needs_chrome.json` (up to 15, raised from 8 on 2026-12-02) for a Chrome check.

```bash
python3 scripts/shortlist.py --dry-run     # what would be picked, nothing written
```

## 6. Company-board watcher: `ats_watch.py`

Every 3 hours it lists the open jobs on every known company board (Greenhouse, Lever, Ashby, Workday, ADP), keeps US AI/ML jobs, and compares job IDs with those seen before. A new ID is a new listing, even when a job board shows an old date. Boards are learned automatically from every company link the search has seen.

## 7. Job database: `jobdb.py`

SQLite (`memory/jobs.db`), one row per job keyed by normalised company and title, so the same job on LinkedIn, Welcome to the Jungle and the company site is one row. Every stage appends an event with a reason:

`discovered → verification (company_date | stale | no_company_date) → eligibility → matching → audit (Claude R1) → documents → delivery → application → outcome`

```bash
python3 scripts/jobdb.py today                         # counts per stage today
python3 scripts/jobdb.py show "Company" "Title"         # one job's history
```

Real totals, 2026-11-25 to 2026-12-03 (distinct jobs): 531 with no company date found, 215 stale, 51 match-scored, 87 R1 audits (38 strong), 83 packages built, 74 valid, 10 invalid (held back), 29 delivered through the Cowork task.

## Not implemented / limits

- No paid sources, no logged-in scraping, no LinkedIn automation beyond the public guest pages.
- Most board leads (LinkedIn, Welcome to the Jungle, Himalayas) can't be matched to a company system by code. They wait for a Chrome check, which is the main bottleneck.
- Role keywords and the gate are written for one profile type (AI/ML, US, 0–6 years) and live in code. Location is config (`memory/search.json`).
- No biotech or small-company seed list. Boards are learned only from links already seen.
