# Document Agent: resumes and cover letters

The Document Agent writes one tailored resume and one cover letter per job. Claude does the writing. Code fixes the order of the prompts, checks every answer, removes unbacked claims, builds the files, validates the package, and decides whether it can be delivered.

Status: **implemented and running** on the Mac (`scripts/doc_agent.py`, launchd `com.jobagent.docs` on the interval in `memory/schedule.json`, default every 5 minutes, and whenever a request file lands). 91 packages built since 2026-11-19, 80 of them valid.

## Who does what

| Part | Where | Does | Doesn't |
|---|---|---|---|
| Mac Document Agent | `doc_agent.py auto` / `auto-queue` | sends the prompts, checks answers, builds, validates, holds back invalid packages | search for jobs, verify dates, or apply |
| Cowork Document Agent task | [cowork/document_agent.txt](../cowork/document_agent.txt) | saves a posting and files a request (`doc_agent.py request`), waits for the Mac, delivers valid packages (`ready`, `delivered`) | write or edit documents |
| Builder | `build_application_docs.py` | renders the same JSON to DOCX and LaTeX PDF, runs format checks | accept content that didn't come through `doc_agent.py` |

## How a job enters

1. **Shortlist** (automatic): `shortlist.py` writes a request file for each job that passed date, gate and match.
2. **Cowork request**: `doc_agent.py request --url URL [--company-date D --date-evidence "..."]`. The company-page date read in Chrome is passed through. A job board's date never is. If the Cowork shell can't reach the network, the request is queued (`verify_on_mac`) and the Mac checks the date itself.
3. **The candidate's own link**: `doc_agent.py mine --url URL --now`. This is for jobs the candidate found. It runs the same gate and prompts and bypasses the daily package budget, not the rules.

## The prompt sequence

Each step is one `claude -p` call (no tools, `--strict-mcp-config`, a fixed system prompt). The posting is first cleaned by `posting_guard.py`. The resume steps share one chat. The cover-letter steps share another, which starts from the final resume. A step is refused until the one before it is saved, and every answer is checked against a JSON schema and against the answer it builds on. A wrong answer goes back to Claude with what's wrong, up to 2 tries per step (`max_tries_per_step`).

| Step | Prompt (full wording in [memory/PROMPTS-in-order.md](../memory/PROMPTS-in-order.md)) | Stops the job when |
|---|---|---|
| R1 | Senior recruiter for this company: match score /100, top 5 missing keywords (each marked supported or not by the master resume), 3 red flags | match score below 60 (`MIN_MATCH`) |
| R2 | Rewrite Experience with the Google XYZ formula ("accomplished X, as measured by Y, by doing Z"), keywords only where the master resume supports them, every role from the master resume with the configured bullet range | |
| R3 | ATS filter plus a hiring manager skimming 200 resumes: which sections get skipped, rewrite them, score again | |
| R4 | humanscope skill plus the candidate's writing sample: plain verbs, specific details, no AI tells | |
| C1 | Hiring manager: the company's top 2 problems, the 2 resume achievements that prove fit | |
| C2 | Letter under the configured word limit (default 300), 3 paragraphs: hook, proof story with numbers, why this company | |
| C3 | Anti-AI scan: remove buzzwords (thrilled, passionate, leverage, delve, robust, seamless...) | |
| C4 | humanscope plus writing sample, in the format set by the writing sample and `memory/document_format.json` | |

Saved steps make the work resumable. A run stopped by sleep, a usage limit or a network error resumes at the next unsaved step. There are at most 3 attempts per job, and then it's marked failed.

## Fact check: `fact_guard.py`

Every number, percentage, year, credential word and capitalised name or tool in the output must appear in `memory/master_resume.md` (or the candidate profile). The posting backs only the employer's own details, and only where the cover letter describes the company. A tool found only in the posting is what an invented claim looks like, so it's removed. Common long forms count as the same thing ("Apache Spark" = "Spark", also Kafka and Airflow). The idea comes from the fact guard in [Dossier](https://github.com/AienTech/dossier).

Unbacked skills are dropped. If a dropped word was one of R1's or R2's keywords, `repair_keywords` first explains it by code (no tokens). Any other lost keyword gets one Claude call to put it back truthfully or say why not.

## Validation (every package, before delivery)

From `doc_agent.py validate`:

| Check | Resume | Letter |
|---|---|---|
| all prompts done, in order | R1–R4 | C1–C4 |
| PDF and DOCX made | ✓ | ✓ |
| pages | `pages_min`–`pages_max` (default 2–3) | 1 |
| fonts embedded, text extracts | ✓ | ✓ |
| clickable contact links (from `memory/contact.json`) and `mailto:` | ✓ | ✓ |
| no em dash, no buzzwords, no test labels | ✓ | ✓ |
| fact check passes | ✓ | ✓ |
| every role from the master resume, `bullets_min`–`bullets_max` bullets (default 3–6) | ✓ | |
| R2 keywords kept (equivalent wording counts) | ✓ | |
| every supported R1 keyword used or explained | ✓ | |
| humanscope + writing sample applied, R4 edits survived later fixes | ✓ | |
| final text is the C4 answer, under `max_words`, configured opening and sign-off | | ✓ |

**A package that fails is held back**: files move to `not_valid/`, the job is marked invalid, and the attempt counts as failed. `ready` never lists it. `delivered` re-validates and refuses it, recording "delivery refused" in the job database. (Before 2026-12-02 an invalid package could still be delivered. That was found in an audit and fixed.)

## Your own resume and cover-letter format

Nothing about the candidate is written in the code. These files decide what a document contains and how it looks:

| File | Holds | In git |
|---|---|---|
| `memory/master_resume.md` | every fact: roles, bullets, projects, education, skills. Every role under `## Experience` is kept in every resume. | no (template: [master_resume.example.md](../memory/master_resume.example.md)) |
| `memory/contact.json` | name, location, phone, email, links. The validator expects each link to be clickable in the PDF. | no (template: [contact.example.json](../memory/contact.example.json)) |
| [memory/document_format.json](../memory/document_format.json) | bullets per role, resume pages, summary length, letter word limit, opening line, sign-off (the letter's three-paragraph structure comes from prompt C2) | yes |
| `skills/voice_samples/user_writing_samples.md` | your own writing and a cover letter you like; R4 and C4 match its voice and structure | no (template: [example](../skills/voice_samples/user_writing_samples.example.md)) |

The prompts read these values, and so does the validator: change `max_words` to 250 and both C2 and the check ask for under 250. To change the prompts themselves, edit `PROMPTS` in `scripts/doc_agent.py` (and `memory/PROMPTS-in-order.md`, which mirrors them).

### Default resume layout

- One column, black text, no tables, text boxes, images, icons or skill bars, no em dashes.
- Standard section names: Professional Summary, Experience, Projects, Education, Certifications, Technical Skills. Acronyms spelled out on first use.
- Every title at the far left with dates at the far right on the same line. Experience in reverse date order, dates as "Mon YYYY - Mon YYYY".
- Per job, only the summary, bullet wording and order, and skill order change. Facts don't.
- PDF compiled with LaTeX (`pdflatex`) for clean ATS text. Matching editable DOCX from the same JSON. Hidden characters stripped and PDF metadata cleaned. Files are named `<Your_Name>_Resume_<Company>_<Role>`.

### Default cover-letter layout

Opening line and sign-off from `document_format.json` (default: "Hi, I am applying for the &lt;role&gt; position at &lt;company&gt;," and "Sincerely, &lt;your name&gt;"). Three paragraphs: why this role and what prepared you; one or two real results told as a story with numbers; why this company and what you bring. Under 300 words, one page. No date, address or "Dear" line.

## Budgets (`memory/loop_config.json`)

| Setting | Value |
|---|---|
| valid packages per day | 10 |
| R1 audits per day / strong audits per day | 12 / 10 |
| Claude output tokens per day / per job | 150,000 / 35,000 |
| tries per step / build-fix rounds / attempts per job | 2 / 1 / 3 |
| packages from very large companies per day | 3 |

Real token use per package: about 16k–20k output tokens. Daily totals for 2026-11-25 to 2026-12-03 ranged from 33k to 226k (the budget was raised during that week).

## Commands

```bash
python3 scripts/doc_agent.py auto-queue          # what launchd runs: take the best waiting requests
python3 scripts/doc_agent.py auto ID             # run one job end to end
python3 scripts/doc_agent.py mine --url URL --now
python3 scripts/doc_agent.py validate ID
python3 scripts/doc_agent.py ready               # valid packages waiting for delivery
python3 scripts/doc_agent.py delivered ID        # re-validates, then marks delivered
python3 scripts/doc_agent.py usage               # tokens today
```

## Not implemented / limits

- It doesn't submit applications or fill in application forms.
- It needs the `claude` CLI signed in to a Claude plan. The model used in the logs is Claude Sonnet.
- The quality of the output depends on the master resume. The fact check stops invented claims, but it can't tell whether a true claim is well chosen.
- Validation checks form and facts. Whether a resume gets interviews is tracked (see [gmail.md](gmail.md)) but not guaranteed.
