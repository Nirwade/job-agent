# Demo: how the Job Agent fetches, evaluates, filters and presents jobs

`scripts/demo.py` runs the Job Agent's real code end to end, once, in the foreground: fetch from the free sources, screen every lead, look up the company's own posting date, run the eligibility gate on the full posting, score the match, and present the result list. No Claude, no login, no API key.

## Run it

```bash
git clone https://github.com/Nirwade/job-agent.git && cd job-agent
python3 -m pip install -r requirements.txt
python3 scripts/demo.py                                   # country-wide, about 5 minutes
python3 scripts/demo.py --location "Austin, Texas"        # rank jobs near a place first
python3 scripts/demo.py --remote-only                     # remote jobs only
python3 scripts/demo.py --top 45                          # check more jobs in depth (default 25)
python3 scripts/demo.py --reuse                           # reuse today's lead file, skip the search
python3 scripts/demo.py --hide-companies                  # "Company A", role-only titles, no links: for sharing
```

Your location can also be set once in [memory/search.json](../memory/search.json) (see [job-agent.md](job-agent.md#where-to-look-memorysearchjson)). The match score uses your `memory/master_resume.md` if it exists. Otherwise it uses [demo/sample_master_resume.md](../demo/sample_master_resume.md), a fictional candidate, so the match stage still runs on a fresh clone.

The report is printed and saved to `outputs/demo/<date>.md`.

## The stages

| # | Stage | Code | What happens |
|---|---|---|---|
| 1 | Fetch | `find_leads.py` | LinkedIn guest search, Himalayas, Y Combinator, Welcome to the Jungle, FreeHire, company boards, plus your home area and university board if set. Duplicates removed. |
| 2 | Screen | `find_leads.judge` | every lead gets a decision and a reason: AI/ML work, location, level, citizenship/clearance, student-only |
| 3 | Company date | `verify_employer_dates.verify` | posting date from the company's own system (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, ADP, JSON-LD); older than 7 days is dropped |
| 4 | Eligibility | `job_gate.check` | on the full posting from the company: US location, no citizenship/clearance/export control, no PhD, at most 6 years |
| 5 | Match | `job_match.score` | code-only overlap between the job's core work and the resume; below 30 is dropped |
| 6 | Present | `demo.py` | the jobs that passed, ranked, with company date, match and sponsorship status (and, on your own machine, the apply link); every other job with its reason |

In the scheduled system the same stages run hourly (`loop.py`), stage 6 feeds the [Document Agent](document-agent.md), and jobs that need a browser go to the Cowork Daily Briefing.

## The demo video

[![Job Agent demo](media/demo-poster.png)](media/demo.mp4)

[Watch the demo](media/demo.mp4). It was made from one real run of `demo.py --hide-companies` on 2026-12-03, on a fresh copy with no location set and the fictional demo candidate. The run took 5.3 minutes. The video shows it in about 2.5 minutes: waiting for websites is cut, each line stays on screen about a second, and each summary is held for 5 to 9 seconds so it can be read. Company names are replaced with "Company A", "Company B" and so on, titles show the role only, and no job links are shown.

What the video shows, step by step:

| Step | On screen | In this run |
|---|---|---|
| Why | the reason for the project | one place for the whole search: free sources instead of many job sites and paid tools, and Claude only for the jobs that pass |
| 1. Fetch | leads per source | 196 leads after removing duplicates; Welcome to the Jungle, Y Combinator, Himalayas and LinkedIn gave most. The home-area, region and university-board sources gave 0 because no location was set. |
| 2. Screen | every decision and the top reasons for rejecting | 66 kept. Most rejected leads had no AI/ML work in the title or description; others were staff-level titles, US-citizens or clearance only, low AI/ML fit, or outside the US. |
| 3. Company date | one line per job, as it is checked | 40 checked in depth. 16 had a date on the company's own system, and 13 of those were older than 7 days. |
| | old jobs caught | jobs that looked new on job boards that day had really been posted 63 days to 3 years earlier |
| 4. Eligibility | the gate on the full posting | all 3 fresh jobs passed |
| 5. Match | code-only match score | 2 scored 30 or more; 1 was a weak match (a robotics role) |
| 6. Present | the jobs that passed, and the funnel | **196 → 66 → 40 → 16 → 3 → 3 → 2 ready** |
| Cost | what the run cost | 0 paid APIs, 0 API keys, 0 Claude tokens for steps 1 to 6. 2 of 196 jobs go to Claude: about 36 thousand output tokens instead of about 3.5 million if every lead went to Claude (196 × 18k, the measured 16k–20k per job), about 99% fewer |

## What the run shows

- **Job boards make old jobs look new.** 13 of the 16 dated jobs were older than 7 days. The company-date rule is what stops applications to jobs that are months old.
- **Most board links can't be dated by code.** 24 of 40 had no company date code could find. In the full system the Cowork Daily Briefing checks these in Chrome. This is the main bottleneck.
- **Few jobs reach documents.** 2 of 196. That's why Claude is used for only a handful of jobs a day, on the Claude plan you already have, with no paid job APIs.

## Why another run will differ

Job boards reorder results all the time, and the same job can arrive through a board link (no date found by code) or a company link (date found). Postings also age past 7 days. Run the demo yourself to see today's jobs.

## How the video is made

The video is generated from a real run, not recorded by hand: `demo.py --events run.json` saves every line it prints with its time, and `scripts/video/` turns those lines into frames and encodes the MP4 with macOS's own video tools. Nothing in the video is typed in or edited.

```bash
python3 scripts/demo.py --hide-companies --events run.json
python3 scripts/video/storyboard.py run.json board.json
swiftc -O scripts/video/render.swift -o /tmp/render && /tmp/render board.json docs/media/demo.mp4 docs/media/demo-poster.png
```
