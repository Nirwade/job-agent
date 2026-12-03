"""Turn `demo.py --events run.json` into a storyboard for render.swift. Pace: about one line a second, summaries held 5-9 s.

    python3 scripts/video/storyboard.py run.json board.json
"""
import json, re, sys
ev = json.load(open(sys.argv[1]))
E = ev["events"]
GREEN, AMBER, GREY, WHITE, CYAN, RED = "#5ee0a0", "#f3c969", "#7d8a92", "#e8ecee", "#7fd6f0", "#ff8a7a"
MAX = 18


def role(title):
    """Role only: drop team, product or company words after a comma, dash, bar or bracket."""
    return re.split(r"\s*[,(|–—]\s*|\s+-\s+", title.strip())[0].strip()


JOB = re.compile(r"^\s*\[\s*(\d+)/(\d+)\]\s(.{46})\s(.{12})\s(.*)$")
for e in ev["events"]:
    if e["kind"] == "job":
        m = JOB.match(e["text"])
        e["text"] = f"[{int(m.group(1)):>2}/{m.group(2)}] {role(m.group(3)):<40} {m.group(4).strip():<11} {m.group(5)}"
for r in ev["ready"]:
    r["title"] = role(r["title"])
scenes = []

def scene(step, cap, sub, lines, dur, poster=False):
    scenes.append(dict(step=step, caption=cap, sub=sub, lines=lines[-MAX:], dur=dur, poster=poster))

def reveal(step, cap, sub, head, items, per, hold):
    shown = list(head)
    scene(step, cap, sub, shown, 1.5)
    for i, it in enumerate(items):
        shown.append(it)
        scene(step, cap, sub, shown, hold if i == len(items) - 1 else per)
    return shown

fetch = [e for e in E if e["kind"] == "fetch"]
total = next(e for e in E if e["kind"] == "sum")
screen = [e for e in E if e["kind"] == "screen"]
reasons = [e for e in E if e["kind"] == "reason"]
jobs = [e for e in E if e["kind"] == "job"]
funnel = next(e for e in E if e["kind"] == "funnel")["counts"]
t_fetch = next((e["t"] for e in E if e["kind"] == "fetch"), 0)
t_end = E[-1]["t"]

# 0. intro
scene("job-agent", "How the Job Agent finds jobs worth applying to",
      "A real run of the real code, shown at a readable pace. Company names are hidden.",
      [dict(t="$ python3 scripts/demo.py --hide-companies", c=WHITE, b=True), dict(t=""),
       dict(t="  1  Find jobs on free job sources", c=GREY), dict(t="  2  Screen every lead, with a reason", c=GREY),
       dict(t="  3  Check the company's own posting date", c=GREY), dict(t="  4  Eligibility gate on the full posting", c=GREY),
       dict(t="  5  Match score against the resume", c=GREY), dict(t="  6  Present the jobs that passed", c=GREY), dict(t=""),
       dict(t="  No Claude, no login, no API key in these steps.", c=GREY)], 7)

# why: one place, low cost
scene("Why this exists", "One place for the whole job search, at low cost",
      "Free sources, no paid APIs, and Claude only for the jobs worth applying to",
      [dict(t=""), dict(t="  Usually:", c=GREY, b=True),
       dict(t="  - checking many job platforms one by one", c=AMBER),
       dict(t="  - paying for job-site subscriptions, paid scrapers or job APIs", c=AMBER),
       dict(t="  - spending AI tokens on jobs you can't or shouldn't apply to", c=AMBER), dict(t=""),
       dict(t="  With job-agent:", c=GREY, b=True),
       dict(t="  - one run searches the free sources together", c=GREEN),
       dict(t="  - dates, eligibility and match are checked by plain code: 0 tokens", c=GREEN),
       dict(t="  - Claude writes documents only for the few jobs that pass,", c=GREEN),
       dict(t="    on the Claude plan you already have", c=GREEN),
       dict(t="  - you apply once, on the company's own site", c=GREEN)], 11)

# 1. fetch
head = [dict(t="$ python3 scripts/demo.py --hide-companies", c=WHITE, b=True),
        dict(t=f"Searching the free sources... (took {t_fetch/60:.1f} min, shortened here)", c=GREY), dict(t="")]
shown = reveal("Step 1 of 6", "Find jobs on free sources",
               "LinkedIn public pages, Himalayas, Y Combinator, Welcome to the Jungle, company boards",
               head, [dict(t=e["text"], c=CYAN) for e in fetch] + [dict(t=""), dict(t=total["text"], c=WHITE, b=True)], 1.0, 5)

# 2. screen
head = [dict(t="Every lead gets a decision and a reason:", c=GREY), dict(t="")]
items = [dict(t=e["text"], c=GREEN if "shortlist" in e["text"] or "consider" in e["text"] else RED if "reject" in e["text"] else WHITE)
         for e in screen]
items += [dict(t=""), dict(t="Top reasons for rejecting a lead:", c=GREY)] + [dict(t=e["text"].replace("rejected: ", ""), c=AMBER) for e in reasons]
reveal("Step 2 of 6", "Screen every lead, with a reason",
       "AI/ML work, US location, level, citizenship or clearance, student-only", head, items, 1.1, 7)

# 3-5. per job
def jline(e):
    t = e["text"]
    c = GREEN if "READY" in t else AMBER if "too old" in t else RED if "failed" in t or "match" in t else GREY
    return dict(t=t.strip(), c=c, b="READY" in t)
head = [dict(t=f"Checking the top {len(jobs)} kept jobs on the companies' own sites:", c=GREY), dict(t="")]
reveal("Steps 3 to 5 of 6", "Company date  >  eligibility  >  match",
       "Posted over 7 days ago by the company, not eligible, or a weak match: the job stops here",
       head, [jline(e) for e in jobs], 0.9, 4)

# old jobs
old = []
for e in jobs:
    m = re.search(r"date (\d{4}-\d{2}-\d{2}) > too old", e["text"])
    if m:
        old.append((m.group(1), e["text"]))
old.sort()
JOBT = re.compile(r"^\[\s*\d+/\d+\]\s(.{40})")
if old:
    day = ev["day"]
    from datetime import date
    lines = [dict(t="These looked new on job boards today. The company's own date says otherwise:", c=GREY), dict(t="")]
    for d, t in old[:6]:
        age = (date.fromisoformat(day) - date.fromisoformat(d)).days
        title = JOBT.match(t).group(1).strip()
        lines.append(dict(t=f"  {title:<40}  posted {d}  ({age} days ago)", c=AMBER))
    lines += [dict(t=""), dict(t="Old jobs are dropped before any resume is written.", c=WHITE, b=True)]
    scene("Step 3 of 6", "Old jobs caught by the company date", "A job board's \"posted today\" never counts", lines, 8)

# 6. present
lines = [dict(t=f"{'#':<3}{'Role':<42}{'Company':<12}{'Posted':<12}Match", c=GREY, b=True)]
for i, r in enumerate(ev["ready"], 1):
    lines.append(dict(t=f"{i:<3}{r['title'][:40]:<42}{r['company'][:11]:<12}{r['date']:<12}{r['score']}", c=GREEN))
if not ev["ready"]:
    lines.append(dict(t="No job passed every check in this run.", c=AMBER))
lines += [dict(t=""), dict(t="Each one: company posting date within 7 days, eligible, match 30 or more.", c=WHITE),
          dict(t="The real output also gives the company's apply link and sponsorship status.", c=GREY)]
scene("Step 6 of 6", "Present the jobs that passed", "These go on to the Document Agent", lines, 9)

# funnel
F = [("leads found", "leads"), ("kept by screening", "kept"), ("checked in depth", "checked"),
     ("with a company date", "dated"), ("fresh (7 days or less)", "fresh"), ("eligible", "eligible"), ("ready", "ready")]
mx = max(funnel["leads"], 1)
lines = [dict(t="")]
for label, k in F:
    n = funnel[k]
    bar = "█" * max(1, round(56 * n / mx)) if n else ""
    lines.append(dict(t=f"  {label:<24}{n:>5}  {bar}", c=GREEN if k == "ready" else CYAN))
    lines.append(dict(t=""))
lines.append(dict(t=f"  Whole run: {t_end/60:.1f} minutes on a laptop, free sources only.", c=GREY))
scene("Result", "From hundreds of leads to a short list", "Claude is used only for the jobs at the bottom", lines, 9)

# cost of this run
TOK = 18000  # measured: about 16k-20k Claude output tokens per package
allin, ours = funnel["leads"] * TOK, max(funnel["ready"], 0) * TOK
saved = 100 * (1 - ours / allin) if allin else 0
def fmt(n):
    return f"{n / 1e6:.1f} million" if n >= 1e6 else f"{n / 1e3:.0f} thousand"
lines = [dict(t=""),
         dict(t=f"  {'Paid job APIs or scrapers used':<38}0", c=GREEN),
         dict(t=f"  {'API keys or job-site logins needed':<38}0", c=GREEN),
         dict(t=f"  {'Claude tokens for steps 1 to 6':<38}0   (all plain code)", c=GREEN),
         dict(t=f"  {'Jobs passed on to Claude':<38}{funnel['ready']} of {funnel['leads']}", c=WHITE, b=True), dict(t=""),
         dict(t="  Claude output per job: about 16k-20k tokens (measured)", c=GREY),
         dict(t=f"  {'If every lead went to Claude':<38}about {fmt(allin)} tokens", c=AMBER),
         dict(t="  " + "█" * 56, c=AMBER),
         dict(t=f"  {'With job-agent':<38}about {fmt(ours)} tokens", c=GREEN, b=True),
         dict(t="  " + "█" * max(1, round(56 * ours / allin)) if allin else "", c=GREEN), dict(t=""),
         dict(t=f"  About {saved:.0f}% fewer tokens, on the Claude plan you already have.", c=WHITE, b=True)]
scene("What it costs", "Free to search, and very few tokens",
      "Estimate for this run, using the measured tokens per job", lines, 12, poster=True)

# outro
scene("What happens next", "The Document Agent takes over",
      "Runs on a schedule you choose, in memory/schedule.json",
      [dict(t=""), dict(t="  For each ready job:", c=WHITE, b=True), dict(t=""),
       dict(t="  - 8 fixed prompts write a tailored resume and cover letter", c=WHITE),
       dict(t="  - every claim is checked against the master resume", c=WHITE),
       dict(t="  - an ATS-friendly PDF and an editable DOCX are built and validated", c=WHITE),
       dict(t="  - packages that fail a check are held back", c=WHITE), dict(t=""),
       dict(t="  Nothing is submitted automatically. You review and apply yourself.", c=GREEN, b=True),
       dict(t="  One place, free sources, no paid APIs, no extra Claude usage bought.", c=WHITE), dict(t=""),
       dict(t="  github.com/Nirwade/job-agent", c=GREY)], 8)

json.dump(dict(w=1280, h=720, fps=30, scenes=scenes), open(sys.argv[2], "w"))
print(f"scenes {len(scenes)}, seconds {sum(s['dur'] for s in scenes):.0f}, real run {t_end/60:.1f} min")
