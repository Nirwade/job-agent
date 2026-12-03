#!/usr/bin/env python3
"""Find fresh job leads from free sources, filter them, and rank them for the Daily Briefing.

    python3 scripts/find_leads.py                 # full run, writes outputs/leads/<date>.md/.json
    python3 scripts/find_leads.py --quick         # fewer queries, for testing

Free sources only, no API keys: Himalayas API, Y Combinator jobs pages, Welcome to the Jungle's
public search index, LinkedIn's public (logged-out) job listings, and an optional university job board. Where to look comes from
memory/search.json (home area, nearby, region, country, remote preference).
HiringCafe, Handshake and X need a browser or a login, so the Daily Briefing covers those in Chrome.

Rules (the candidate's guardrails, 2026-10-16):
- Never exclude for "no visa sponsorship". Hard-exclude only US-citizens-only or security-clearance roles.
- Judge by responsibilities, not title: a role is relevant when its title or description shows AI/ML work.
- Read the description when one is available before deciding; leads without one are kept and flagged.
- Experience up to 6 years; Senior/Staff/Lead titles skipped unless the posting allows 6 years or fewer.
  In the home area every seniority level is kept (flagged), because local jobs are worth a look (search.json).
- Internships, research roles and AI/technical Product Manager roles are in scope; research roles rank higher.
- Big, highly competitive companies (Google, Meta, OpenAI, Anthropic...) are kept but ranked last.
- Ranking: recency group P1 (<=24h), P2 (1-2 days), P3 (3-7 days), P4 (older/unknown); then location tier
  (home area first, then nearby, region, major markets, remote, rest of the country; all from search.json);
  then company size (small/mid first); then fit score; newest first.
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "outputs" / "leads"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
NOW = dt.datetime.now(dt.timezone.utc)

# ---------------------------------------------------------------- vocabulary

AI_TERMS = {
    # strong signals (weight 3)
    "machine learning": 3, "deep learning": 3, "artificial intelligence": 3, "large language model": 3,
    "llm": 3, "generative ai": 3, "genai": 3, "neural network": 3, "graph neural": 3, "gnn": 3,
    "rag": 3, "retrieval-augmented": 3, "retrieval augmented": 3, "nlp": 3, "natural language processing": 3,
    "computer vision": 3, "pytorch": 3, "tensorflow": 3, "transformer": 3, "fine-tuning": 3,
    "fine tuning": 3, "agentic": 3, "ai agent": 3, "langchain": 3, "langgraph": 3, "hugging face": 3,
    "reinforcement learning": 3, "recommendation system": 3, "recommender": 3, "mlops": 3,
    "model training": 3, "foundation model": 3, "prompt engineering": 3, "vector database": 3,
    # supporting signals (weight 1)
    "data science": 1, "predictive model": 1, "scikit-learn": 1, "xgboost": 1, "lightgbm": 1,
    "embedding": 1, "classification": 1, "forecasting": 1, "python": 1, "statistical model": 1,
    "ai": 1, "ml": 1, "chatbot": 1, "conversational": 1, "automation": 1, "analytics": 1,
}
TITLE_AI = re.compile(r"\b(ai|a\.i\.|ml|machine learning|deep learning|llm|genai|generative|nlp|data scien\w*|"
                      r"applied scien\w*|research (engineer|scientist|assistant|intern)|computer vision|"
                      r"mlops|prompt|agent\w*|intelligence)\b", re.I)
TITLE_ENG = re.compile(r"\b(engineer|developer|scientist|programmer|analyst|associate|architect|"
                       r"researcher|specialist|intern|fellow|product manager)\b", re.I)
PM = re.compile(r"\b(product manager|associate product manager|apm|technical product)\b", re.I)
INTERN = re.compile(r"\b(intern|internship|co-?op|fellowship|research assistant|graduate assistant)\b", re.I)
RESEARCH = re.compile(r"\b(research|researcher|scientist|phd|publication|lab)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|director|head of|vice president|vp|"
                    r"distinguished|chief|manager)\b", re.I)
CITIZEN_ONLY = re.compile(
    r"(must be a u\.?s\.? citizen|u\.?s\.? citizenship (is )?required|requires? u\.?s\.? citizenship|"
    r"only u\.?s\.? citizens|u\.?s\.? citizens only|security clearance (is )?required|"
    r"(active|current|ability to obtain)( and maintain)? (a |an )?(secret|top secret|ts/sci|ts|dod|public trust)"
    r"( security)? clearance|clearance is required|itar)", re.I)
NO_SPONSOR = re.compile(r"(not (be )?(able|willing) to sponsor|no (visa )?sponsorship|"
                        r"without (the need for )?(visa )?sponsorship|unable to sponsor|"
                        r"us citizen/visa only)", re.I)
NON_US = re.compile(r"\b(india|canada|united kingdom|uk|germany|france|spain|poland|brazil|mexico|"
                    r"philippines|pakistan|nigeria|australia|singapore|netherlands|ireland|toronto|"
                    r"london|bangalore|bengaluru|hyderabad|berlin|paris|vancouver|montreal|"
                    r"amsterdam|dublin|lisbon|warsaw)\b", re.I)

STUDENT_ONLY = re.compile(
    r"(currently (enrolled|pursuing)|must be (currently )?(enrolled|pursuing)|returning to (school|your studies)|"
    r"current (ph\.?d\.?|master'?s|graduate|undergraduate|bachelor'?s) student|currently a student|"
    r"enrolled (full[- ]time )?in an? .{0,40}(degree|program)|graduating (in|between|by) .{0,25}20(2[7-9]))", re.I)
PHD_ONLY_TITLE = re.compile(r"\bph\.?\s?d\b", re.I)
PHD_REQUIRED = re.compile(r"(ph\.?\s?d\.? (is )?required|must (have|hold) a ph\.?\s?d|requires? a ph\.?\s?d)", re.I)
GRAD_YEAR_TITLE = re.compile(r"\b20(2[7-9])\b", re.I)
PART_TIME = re.compile(r"\b(part[- ]time|contract(or)?|freelance|project[- ]based|temporary|1099|hourly)\b", re.I)


def load_ledger():
    path = ROOT / "outputs" / "reported_jobs.csv"
    out = {}
    if path.exists():
        import csv
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                key = (re.sub(r"\W+", " ", (row.get("company") or "").lower()).strip(),
                       re.sub(r"\W+", " ", (row.get("title") or "").lower()).strip())
                out.setdefault(key, row.get("date_reported", ""))
    return out


LEDGER = {}
APPLIED = []   # (compact company, normalised role, status) from memory/application_history.json
# In a company's name these words mean an agency. In a description they usually do not: every employer
# writes about "talent" and "recruiting", so only phrases that say "we hire for a client" count there.
STAFFING_CO = re.compile(r"(staffing|\btalent\b|recruit|consult(ing|ants) group|harnham|pop-up talent|insight global|"
                         r"teksystems|robert half|randstad|kforce|apex systems|cybercoders|jobot|motion recruitment)", re.I)
STAFFING_JD = re.compile(r"(on behalf of (our|a) client|our client is|our client,|my client|\bc2c\b|corp[- ]to[- ]corp|"
                         r"w2 only|end client)", re.I)
# Pages that list many jobs ("Machine Learning Engineer jobs in New York (94)") and job-board companies.
NOT_A_JOB = re.compile(r"\bjobs in\b|\(\d+\)\s*$|\bjob openings\b|\bhiring now\b", re.I)
JOB_BOARD_CO = re.compile(r"\b(jobs ai|jobs inc|job board|jobright|jooble|talent\.com|ziprecruiter|lensa|jobot)\b|jobs$", re.I)
# AI words in a recruiting, sales or support title do not make it an AI/ML job ("Talent Advisor (AI Labs)").
NON_ROLE = re.compile(r"\b(talent advisor|talent acquisition|recruiter|sourcer|account executive|sales|business "
                      r"development|customer success|support specialist|marketing manager|security specialist)\b", re.I)
CONSULTING_CO = re.compile(r"\b(deloitte|accenture|pwc|ey|kpmg|cognizant|infosys|capgemini|wipro|tcs|slalom|huron|"
                           r"virtusa|genpact|hcl|booz allen|guidehouse|bain|mckinsey|bcg)\b", re.I)


def learned_adjustment(item):
    """A small, capped change to fit from what job_feedback.py learned. It only reorders jobs:
    it never touches the eligibility rules, and companies are skipped only when you said so."""
    global LEARNED
    if LEARNED is None:
        try:
            LEARNED = json.loads((ROOT / "memory" / "learned_rules.json").read_text())
        except (OSError, ValueError):
            LEARNED = {}
    adj = LEARNED.get("fit_adjust", {})
    family = role_family(item["title"])
    src = item["source"].split(" (")[0]
    change = adj.get("source", {}).get(src, 0) + adj.get("role_family", {}).get(family, 0)
    change = max(-1.0, min(1.0, change))
    return (round(change, 2), f"{src} / {family} {change:+.1f}") if change else (0, "")


def role_family(title):
    t = title.lower()
    for name, words in (("product", ("product manager", " pm", "program manager")),
                        ("research", ("research", "scientist")), ("data science", ("data scien", "analyst")),
                        ("forward deployed", ("forward deployed", "fde", "solutions", "consultant")),
                        ("machine learning / AI", ("machine learning", " ml", "ai ", "llm", "nlp", "genai", "mlops"))):
        if any(w in f" {t} " for w in words):
            return name
    return "other"


LEARNED = None


def load_applied():
    path = ROOT / "memory" / "application_history.json"
    out = []
    try:
        for r in json.loads(path.read_text()).values():
            out.append((re.sub(r"[^a-z0-9]", "", (r.get("company") or "").lower()),
                        re.sub(r"\W+", " ", (r.get("role") or "").lower()).strip(),
                        f"{r.get('status')} {r.get('applied_on') or ''}".strip()))
    except Exception:
        pass
    return out

BIG_COMPETITIVE = {
    "google", "alphabet", "deepmind", "meta", "facebook", "apple", "amazon", "aws", "microsoft",
    "netflix", "nvidia", "openai", "anthropic", "tesla", "spacex", "x.ai", "xai", "uber", "airbnb",
    "stripe", "databricks", "scale ai", "salesforce", "adobe", "oracle", "ibm", "intel", "qualcomm",
    "waymo", "linkedin", "tiktok", "bytedance", "snowflake", "palantir", "jane street",
    "citadel", "two sigma", "de shaw", "bloomberg", "capital one", "american express", "jpmorgan",
    "jp morgan", "goldman sachs", "morgan stanley", "walmart", "cisco", "servicenow", "workday",
    # added 2026-11-26: large employers that got packages while startups waited
    "citi", "citigroup", "thomson reuters", "lockheed martin", "boeing", "bank of america", "wells fargo",
    "intuit", "paypal", "visa", "mastercard", "dell", "hp", "general electric", "ge healthcare", "smartsheet",
}
SERVICE_HINT = re.compile(r"\b(consult\w*|solutions|services|technologies|infotech|systems|staffing|"
                          r"global|digital|software labs|it )\b", re.I)

import user_profile  # noqa: E402  memory/search.json: where to look
SEARCH = user_profile.search_config()
HOME_LABEL = SEARCH["home"]["label"] or "home area"
LOC_TIERS = [   # ranking order; a tier with no places in memory/search.json never matches
    (f"L1 {HOME_LABEL}", user_profile.places_regex(SEARCH["home"]["places"])),
    (f"L2 {SEARCH['nearby']['label'] or 'nearby'}", user_profile.places_regex(SEARCH["nearby"]["places"])),
    (f"L3 {SEARCH['region']['label'] or 'region'}", user_profile.places_regex(SEARCH["region"]["places"])),
    ("L4 Major markets", user_profile.places_regex(SEARCH["major_markets"])),
    ("L5 Remote", re.compile(r"\bremote\b", re.I)),
]

# ---------------------------------------------------------------- helpers

ERRORS = []
HOST_FAILS = {}            # host -> consecutive failures
HOST_DOWN = set()          # hosts skipped for the rest of the run
LOG_LINES = []
START = time.monotonic()   # stops while the Mac sleeps: a run frozen by sleep resumes instead of skipping every source (2026-11-25)
MAX_SECONDS = 15 * 60


def log(msg):
    line = f"{dt.datetime.now():%H:%M:%S} {msg}"
    LOG_LINES.append(line)
    print(line, file=sys.stderr, flush=True)


def get(url, data=None, headers=None, tries=3, delay=1.2, timeout=20):
    """Fetch a URL with a timeout, retries and a log line per attempt.

    - 403/404/410 are not retried (they will not change); 429 and 5xx/timeouts are.
    - A host that fails 3 times in a row is skipped for the rest of the run, so a blocked
      host cannot make the script hang.
    - A 403 that looks like it came from a network proxy is labelled as such.
    """
    host = urllib.parse.urlparse(url).netloc
    if host in HOST_DOWN:
        return None
    if time.monotonic() - START > MAX_SECONDS:
        log(f"SKIP {host}: overall time limit reached")
        return None
    last = "unknown error"
    for attempt in range(1, tries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "ignore")
                log(f"OK   {r.status} {host} {time.time() - t0:.1f}s {url[:100]}")
                HOST_FAILS[host] = 0
                time.sleep(delay)
                return body
        except urllib.error.HTTPError as e:
            snippet = ""
            try:
                snippet = e.read(400).decode("utf-8", "ignore").lower()
            except Exception:
                pass
            via = (e.headers.get("Via", "") + e.headers.get("Server", "") + e.headers.get("X-Proxy", "")).lower() if e.headers else ""
            proxy = e.code == 403 and ("proxy" in snippet or "proxy" in via or "blocked" in snippet
                                       or "not allowed" in snippet or "allowlist" in snippet)
            last = f"HTTP {e.code}" + (" (blocked by a network proxy/allowlist)" if proxy else "")
            log(f"FAIL {e.code} {host} attempt {attempt}/{tries} {last} {url[:100]}")
            if e.code in (403, 404, 410):
                break
            time.sleep(10 if e.code == 429 else 3 * attempt)
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:80]}"
            log(f"FAIL ---  {host} attempt {attempt}/{tries} {last} {url[:100]}")
            time.sleep(3 * attempt)
    HOST_FAILS[host] = HOST_FAILS.get(host, 0) + 1
    if HOST_FAILS[host] >= 3 or "proxy" in last:
        HOST_DOWN.add(host)
        log(f"GIVE UP on {host} for this run ({last})")
    ERRORS.append(f"{host}: {last} ({url[:80]})")
    return None


PREFLIGHT = {
    "himalayas.app": "https://himalayas.app/jobs/api/search?q=engineer&country=US&page=1",
    "www.ycombinator.com": "https://www.ycombinator.com/jobs/role/software-engineer",
    "CSEKHVMS53-dsn.algolia.net": None,
    "www.linkedin.com": "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=engineer&location=United%20States&start=0",
}
if SEARCH["university_board"].get("search_url"):
    PREFLIGHT[re.sub(r"https?://([^/]+).*", r"\1", SEARCH["university_board"]["search_url"])] = \
        SEARCH["university_board"]["search_url"] + "?query=data"


def preflight():
    """Quick reachability check of every source; returns {host: 'ok' | reason}."""
    status = {}
    for host, url in PREFLIGHT.items():
        if not url:
            continue
        body = get(url, tries=1, delay=0.5, timeout=12)
        status[host] = "ok" if body else (ERRORS[-1].split(": ", 1)[1] if ERRORS else "failed")
    return status


def strip_html(text):
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text or "", flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def hours_from_age(text):
    """'3 days ago', 'about 3 hours', '21h', '1 minute ago', 'Just now', '30+ days' -> hours (scripts/job_dates.py)."""
    return job_dates.parse_age(text)


def hours_since(iso_or_ts):
    try:
        if isinstance(iso_or_ts, (int, float)):
            when = dt.datetime.fromtimestamp(iso_or_ts, dt.timezone.utc)
        else:
            when = dt.datetime.fromisoformat(str(iso_or_ts).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=dt.timezone.utc)
        return max(0.0, (NOW - when).total_seconds() / 3600)
    except Exception:
        return None


def lead(source, title, company, location, url, hours=None, description="", **extra):
    return {"source": source, "title": title.strip(), "company": (company or "").strip(),
            "location": (location or "").strip(), "url": url, "hours_old": hours,
            "description": description or "", **extra}

# ---------------------------------------------------------------- sources


def src_himalayas(queries):
    out = []
    for q in queries:
        raw = get("https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode(
            {"q": q, "country": "US", "sort": "recent", "page": 1}))
        if not raw:
            continue
        for j in json.loads(raw).get("jobs", []):
            out.append(lead("Himalayas", j.get("title", ""), j.get("companyName"),
                            "Remote (" + ", ".join(j.get("locationRestrictions") or ["US"]) + ")",
                            j.get("applicationLink") or j.get("guid"), hours_since(j.get("pubDate")),
                            strip_html(j.get("description", "")), seniority=j.get("seniority")))
    return out


def src_yc(roles):
    out = []
    for role in roles:
        raw = get(f"https://www.ycombinator.com/jobs/role/{role}")
        m = raw and re.search(r'data-page="([^"]+)"', raw)
        if not m:
            continue
        for j in json.loads(html.unescape(m.group(1)))["props"].get("jobPostings", []):
            out.append(lead("Y Combinator", j.get("title", ""), j.get("companyName"), j.get("location"),
                            "https://www.ycombinator.com" + j.get("url", ""), hours_from_age(j.get("createdAt")),
                            " ".join(filter(None, [j.get("companyOneLiner"), " ".join(j.get("skills") or [])])),
                            min_experience=j.get("minExperience"), visa=j.get("visa"),
                            needs_jd_fetch=True))
    return out


def src_wttj(queries):
    out = []
    for q in queries:
        body = json.dumps({"query": q, "hitsPerPage": 40, "filters": "offices.country_code:US"}).encode()
        raw = get("https://CSEKHVMS53-dsn.algolia.net/1/indexes/wttj_jobs_production_en_published_at_desc/query",
                  data=body, headers={"X-Algolia-Application-Id": "CSEKHVMS53",
                                      "X-Algolia-API-Key": "4bd8f6215d0cc52b26430765769e65a0",
                                      "Referer": "https://www.welcometothejungle.com/",
                                      "Origin": "https://www.welcometothejungle.com",
                                      "Content-Type": "application/json"})
        if not raw:
            continue
        for h in json.loads(raw).get("hits", []):
            org = h.get("organization") or {}
            office = (h.get("offices") or [{}])[0]
            loc = ", ".join(filter(None, [office.get("city"), office.get("state")])) or "US"
            if h.get("remote") in ("fulltime", "full"):
                loc += " (Remote)"
            desc = " ".join(filter(None, [h.get("summary"), h.get("key_missions") and " ".join(h["key_missions"]),
                                          h.get("profile")]))
            out.append(lead("Welcome to the Jungle", h.get("name", ""), org.get("name"), loc,
                            f"https://www.welcometothejungle.com/en/companies/{org.get('slug')}/jobs/{h.get('slug')}",
                            hours_since(h.get("published_at")), strip_html(desc),
                            employees=org.get("nb_employees"),
                            min_years=h.get("experience_level_minimum")))
    return out


LINKEDIN_BLOCKED = []


def src_linkedin(queries, location, distance=None, days=7, tag=None, pages=1):
    out = []
    for q in queries:
        if LINKEDIN_BLOCKED:
            break
        for page in range(pages):
            params = {"keywords": q, "location": location, "f_TPR": f"r{int(days * 86400)}",
                      "sortBy": "DD", "start": page * 25}
            if distance:
                params["distance"] = distance
            raw = get("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
                      + urllib.parse.urlencode(params), delay=3.0)
            if not raw:
                if (ERRORS and "429" in ERRORS[-1]) or "www.linkedin.com" in HOST_DOWN:
                    LINKEDIN_BLOCKED.append(True)
                break
            for card in raw.split("<li>")[1:]:
                url = re.search(r'href="(https://www\.linkedin\.com/jobs/view/[^"?]+)', card)
                title = re.search(r'base-search-card__title">\s*(.*?)\s*<', card, re.S)
                comp = re.search(r'base-search-card__subtitle">.*?>\s*(.*?)\s*<', card, re.S)
                loc = re.search(r'job-search-card__location">\s*(.*?)\s*<', card, re.S)
                when = re.search(r'datetime="([^"]+)"', card)
                age = re.search(r'listdate[^>]*>\s*(.*?)\s*<', card, re.S)
                if not (url and title):
                    continue
                hrs = hours_from_age(age.group(1)) if age else None
                if hrs is None and when:
                    hrs = hours_since(when.group(1))
                out.append(lead("LinkedIn" + (f" ({tag})" if tag else ""), html.unescape(title.group(1)),
                                html.unescape(comp.group(1)) if comp else "", html.unescape(loc.group(1)) if loc else "",
                                url.group(1), hrs, needs_jd_fetch=True,
                                job_id=url.group(1).rsplit("-", 1)[-1]))
    return out


def linkedin_hyper_recent(queries):
    """LinkedIn's time filter takes seconds (f_TPR=r<seconds>): 86400 is 24 hours, 900 is 15 minutes.
    Check the last 15 minutes and the last hour first; only if fewer than 5 jobs turn up, widen
    step by step to 3, 6 and 12 hours. Jobs this fresh usually have very few applicants."""
    found, seen = [], set()
    for seconds, label in ((900, "15 min"), (3600, "1 hour"), (10800, "3 hours"), (21600, "6 hours"), (43200, "12 hours")):
        if LINKEDIN_BLOCKED:
            break
        batch = src_linkedin(queries, SEARCH["country"], None, seconds / 86400, f"{SEARCH['country']}, last {label}")
        for it in batch:
            if it["url"] not in seen:
                seen.add(it["url"])
                it["window"] = label
                found.append(it)
        log(f"LinkedIn window {label}: {len(found)} jobs so far")
        if seconds >= 3600 and len(found) >= 5:
            break
    return found


def src_freehire(queries):
    """FreeHire: free public catalogue of company career pages, no key. Links usually go straight to the ATS.
    Its posted_at is a platform date like any other; the official date still comes from the employer."""
    out = []
    for q in queries:
        url = "https://freehire.me/api/v1/agent/jobs/search?" + urllib.parse.urlencode(
            {"q": q, "countries": "US", "limit": 20})
        raw = get(url)
        if not raw:
            continue
        for j in json.loads(raw).get("data", []):
            if not j.get("url") or not j.get("title"):
                continue
            link = re.sub(r"[?&]utm_[^&#]*", "", j["url"])
            loc = j.get("location") or "US"
            if j.get("work_mode") == "remote" and "remote" not in loc.lower():
                loc += " (Remote)"
            # FreeHire's posted_at is when FreeHire found the job, not when the company posted it (MONTICELLOAM: 1.4
            # days on FreeHire, 283 days on the company site), so it is not used as a date; the company's date decides.
            out.append(lead("FreeHire", j["title"], j.get("company"), loc, link, None,
                            strip_html(j.get("description") or "")))
    return out


def src_company_ats():
    """New jobs found on companies' own boards by ats_watch.py. Their date is the company's official date."""
    path = ROOT / "outputs" / "leads" / "ats_new.json"
    out = []
    for j in json.loads(path.read_text()) if path.exists() else []:
        h = job_dates.hours_since(j.get("official_date")) if j.get("official_date") else None
        out.append(lead("Company job board", j["title"], j["company"].replace("-", " ").title(), j.get("location", ""),
                        j["url"], h, "", official_date=j.get("official_date", "")))
    return out


def src_university_board(queries):
    """A university job board on PeopleAdmin (".../postings/search"), when memory/search.json names one."""
    ub = SEARCH["university_board"]
    if not ub.get("search_url"):
        return []
    base = re.match(r"https?://[^/]+", ub["search_url"]).group(0)
    out, seen = [], set()
    for q in queries:
        raw = get(ub["search_url"] + "?" + urllib.parse.urlencode({"query": q}))
        for path, title in re.findall(r'<a [^>]*href="(/postings/\d+)"[^>]*>([^<]{4,160})</a>', raw or ""):
            if path in seen or "View Details" in title:
                continue
            seen.add(path)
            out.append(lead("University job board", html.unescape(title), ub.get("name") or "University",
                            SEARCH["home"]["label"], base + path, None, needs_jd_fetch=True))
    return out


def fetch_jd(item):
    """Read the full description for leads that only had a card."""
    url = item["url"]
    if item["source"].startswith("LinkedIn"):
        if LINKEDIN_BLOCKED:
            return
        raw = get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{item.get('job_id')}", delay=2.0)
    else:
        raw = get(url)
    text = strip_html(raw or "")
    if item["source"].startswith("LinkedIn") and text:
        first = re.search(r"Be among the first (\d+) applicants", text, re.I)
        m = re.search(r"(Over )?(\d[\d,]*)\s+applicants", text, re.I)
        if first:
            item["applicants"] = int(first.group(1)) - 1
            item["applicants_label"] = f"fewer than {first.group(1)} applicants"
        elif m:
            item["applicants"] = int(m.group(2).replace(",", "")) + (1 if m.group(1) else 0)
            item["applicants_label"] = f"{'over ' if m.group(1) else ''}{m.group(2)} applicants"
        elif re.search(r"be an early applicant", text, re.I):
            item["applicants"] = 9
            item["applicants_label"] = "early applicant (few applicants)"
    if item["source"].startswith("University job board"):
        m = re.search(r"Posted (\d{2}/\d{2}/\d{4})", text)
        if m:
            item["hours_old"] = hours_since(dt.datetime.strptime(m.group(1), "%m/%d/%Y").isoformat())
    if text:
        item["description"] = text[:12000]
        item["jd_read"] = True

# ---------------------------------------------------------------- judging


def years_required(text):
    nums = []
    for m in re.finditer(r"(?:at least |minimum of |minimum )?(\d{1,2})\s*(?:\+|plus)?\s*(?:-|to|–)?\s*\d{0,2}\s*\+?\s*"
                         r"(?:years|yrs)(?:'|’)?\s*(?:of\s+)?(?:\w+\s+){0,4}?(?:experience|exp\b)", text, re.I):
        n = int(m.group(1))
        if 0 < n < 25:
            nums.append(n)
    return min(nums) if nums else None


def judge(item):
    title, desc = item["title"], item["description"]
    text = f"{title} {desc}".lower()
    notes, reasons_out = [], []

    # location
    loc = item["location"] or ""
    city_loc = re.sub(r"\((remote|hybrid)\)", "", loc, flags=re.I)
    tier = next((name for name, rx in LOC_TIERS if rx.search(city_loc)), None) or \
        ("L5 Remote" if re.search(r"\bremote\b", loc, re.I) else "L6 Rest of the country")
    if NON_US.search(loc) and not re.search(r"\b(us|usa|united states)\b", loc, re.I):
        reasons_out.append("outside the US")
    item["location_tier"] = tier
    home = tier.startswith("L1") and SEARCH["home"]["keep_all_levels"]
    is_remote = bool(re.search(r"\bremote\b", f"{loc} {item.get('work_mode', '')}", re.I))
    if SEARCH["remote"]["remote_only"] and not is_remote:
        reasons_out.append("not remote (search.json: remote_only)")
    elif not SEARCH["remote"]["include"] and is_remote and not tier.startswith(("L1", "L2", "L3")):
        reasons_out.append("remote job (search.json: remote.include is false)")
    hybrid_desc = re.search(r"hybrid (work|schedule|role|position|model|environment|arrangement|opportunity)|"
                            r"\b[1-4] days (a|per) week (in|on)[- ]?(the )?(office|site)|in[- ]office \d", desc, re.I)
    if re.search(r"hybrid", loc, re.I) or hybrid_desc:
        item["work_mode"] = "Hybrid"
    elif re.search(r"\bremote\b", loc, re.I) or re.search(r"\bfully remote\b|\bremote[- ]first\b", desc, re.I):
        item["work_mode"] = "Remote"
    else:
        item["work_mode"] = "Onsite/not stated"

    # hard filters: citizenship/clearance only
    m = CITIZEN_ONLY.search(text)
    if m:
        reasons_out.append(f"US citizens/clearance only ('{m.group(0)[:40]}')")
    # sponsorship never decides anything: a posting that says nothing is "unknown", never a reason to drop a job
    if NO_SPONSOR.search(text):
        item["sponsorship"] = "says no sponsorship (kept)"
        notes.append("says no visa sponsorship (kept)")
    elif re.search(r"(will|can|able to|we) (provide |offer )?(visa )?sponsor|sponsorship (is )?(available|provided)|"
                   r"h-?1b (sponsorship|transfer)", text):
        item["sponsorship"] = "offers sponsorship"
    else:
        item["sponsorship"] = "unknown (not stated)"

    # relevance by responsibilities, not just title
    hits = {t for t in AI_TERMS if re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", text)}
    score = sum(AI_TERMS[t] for t in hits)
    strong = sum(1 for t in hits if AI_TERMS[t] >= 3)
    title_ai = bool(TITLE_AI.search(title))
    item["kind"] = ("Internship" if INTERN.search(title) else "Product" if PM.search(title)
                    else "Research" if RESEARCH.search(title) else "Engineering/Other")
    # a non-AI title needs clear AI/ML responsibilities: 3+ distinct strong terms in the description
    relevant = title_ai or strong >= 3
    if not item.get("jd_read") and not desc:
        notes.append("description not read yet: verify before deciding")
    if not relevant:
        reasons_out.append("no AI/ML work in title or description")
    if not title_ai and relevant:
        notes.append("title is not AI, but the description shows AI/ML work")

    # seniority and years (the home area keeps everything, flagged)
    yrs = item.get("min_years") or years_required(desc)
    if isinstance(item.get("min_experience"), str):
        m2 = re.search(r"(\d+)", item["min_experience"])
        yrs = yrs or (int(m2.group(1)) if m2 else None)
    yrs = int(yrs) if isinstance(yrs, (int, float)) else yrs
    item["years_required"] = yrs
    senior_title = bool(SENIOR.search(title)) and not PM.search(title)
    top_title = re.search(r"\b(staff|principal|principle|director|head of|vice president|vp|distinguished|chief)\b", title, re.I)
    if top_title:
        (notes if home else reasons_out).append("staff/principal/director-level title")
    elif senior_title:
        # judged by the posting, not the title: a senior title is dropped only when it asks for 7+ years (below);
        # with years not stated it stays, flagged (about 70 good leads a day were dropped here until 2026-12-02)
        notes.append("senior/lead title" + ("" if yrs is not None else ", years not stated: check the posting"))
    if yrs is not None and yrs >= 7:
        (notes if home else reasons_out).append(f"{yrs}+ years required")

    # company size
    comp = item["company"].lower()
    emp = item.get("employees")
    if any(re.search(r"(?<![a-z])" + re.escape(b) + r"(?![a-z])", comp) for b in BIG_COMPETITIVE) or (emp and emp > 10000):
        size, size_rank = "large / highly competitive (ranked last)", 2
    elif emp and emp > 1000:
        size, size_rank = "mid-large", 1
    else:
        size, size_rank = ("small/mid" if emp else "unknown (likely small/mid)"), 0
    if SERVICE_HINT.search(item["company"]):
        notes.append("service/consulting-type company")
    item["company_size"] = size

    # recency group
    h = item.get("hours_old")
    # 15, 30, 45 minutes, 1 hour, then each hour to 1 day, then each day (platform date until the company's is known)
    item["fresh_label"] = ("" if h is None else ("🔴 " if h <= 1 else "🟠 " if h <= 6 else "🟢 " if h <= 24 else "")
                           + job_dates.freshness_label(h))
    item["priority"] = ("P1" if h is not None and h <= 24 else "P2" if h is not None and h <= 48
                        else "P3" if h is not None and h <= 168 else "P4")
    fit = min(10.0, 2 + score / 4 + (2 if title_ai else 0) + (1 if item["kind"] in ("Research", "Internship")
                                                              and RESEARCH.search(text) else 0))
    # eligibility: the candidate has graduated and is not a current student or PhD holder
    if PHD_ONLY_TITLE.search(title) or PHD_REQUIRED.search(desc):
        reasons_out.append("PhD-only role (you hold an MS)")
    m3 = STUDENT_ONLY.search(desc) or STUDENT_ONLY.search(title)
    if m3:
        reasons_out.append(f"requires current student enrollment ('{m3.group(0)[:40]}'); the candidate has graduated")
    if GRAD_YEAR_TITLE.search(title) and re.search(r"grad|intern|university|campus|new grad", title, re.I):
        notes.append("2027 program: check the graduation window (the candidate has graduated)")
        fit -= 1.5
    key = (re.sub(r"\W+", " ", item["company"].lower()).strip(), re.sub(r"\W+", " ", title.lower()).strip())
    ck = re.sub(r"[^a-z0-9]", "", item["company"].lower())
    for app in APPLIED:
        if app[0] == ck and app[1] and (app[1] in key[1] or key[1] in app[1]):
            reasons_out.append(f"already applied ({app[2]})")
            break
    if NOT_A_JOB.search(title) or JOB_BOARD_CO.search(item["company"]):
        reasons_out.append("not a real job posting (job-board page or listing of many jobs)")
    if NON_ROLE.search(title):
        reasons_out.append("not an AI/ML role (recruiting, sales or support title)")
    if STAFFING_CO.search(item["company"]) or STAFFING_JD.search(desc[:3000]):
        item["employer_type"] = "staffing agency: identify the end client before applying"
        notes.append("staffing agency: check the end client and that you have not been submitted already")
    elif CONSULTING_CO.search(item["company"]):
        item["employer_type"] = "consultancy"
    else:
        item["employer_type"] = "direct employer"
    if key in LEDGER:
        reasons_out.append(f"already reported on {LEDGER[key]}")
    item["work_type"] = "Part-time/contract" if PART_TIME.search(f"{title} {loc} {desc[:2000]}") else "Full-time/not stated"
    change, why = learned_adjustment(item)
    if change:
        fit += change
        notes.append(f"learned from your feedback: {why}")
    item["fit"] = round(max(fit, 0), 1)
    item["ai_terms"] = sorted(hits)[:12]
    item["notes"] = notes
    item["excluded"] = reasons_out
    if reasons_out:
        item["decision"], item["reason"] = "reject", "; ".join(reasons_out)
    elif item["work_type"] == "Part-time/contract":
        item["decision"], item["reason"] = "worth a look", "part-time / contract / project-based: your call"
    elif item["fit"] >= 6 or home:
        item["decision"], item["reason"] = "shortlist", f"fit {item['fit']}: " + ", ".join(sorted(hits)[:5])
    elif item["fit"] >= 4.5:
        item["decision"], item["reason"] = "consider", f"moderate fit {item['fit']}: " + ", ".join(sorted(hits)[:4])
    else:
        item["decision"], item["reason"] = "reject", f"low AI/ML fit ({item['fit']}/10)"
        item["excluded"] = [item["reason"]]
    band = job_dates.freshness_bucket(h)
    apps_n = item.get("applicants")
    if apps_n is not None and apps_n < 10:
        notes.append(f"{item.get('applicants_label', str(apps_n) + ' applicants')}: apply early")
        fit += 0.5
    item["_sort"] = (item["priority"], band, int(tier[1]), size_rank, -fit, h if h is not None else 1e9)
    return item

# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="fewer queries (for testing)")
    ap.add_argument("--max-jd", type=int, default=90, help="max descriptions to fetch")
    ap.add_argument("--max-minutes", type=int, default=15, help="overall time limit")
    args = ap.parse_args()
    global MAX_SECONDS
    MAX_SECONDS = args.max_minutes * 60

    core = ["machine learning engineer", "AI engineer", "research intern AI", "AI product manager"]
    wide = core + ["applied scientist", "LLM engineer", "data scientist", "machine learning intern",
                   "research engineer", "NLP engineer"]
    q = core[:2] if args.quick else wide
    li_q = ["machine learning", "AI engineer"] if args.quick else ["machine learning engineer", "AI engineer",
                                                                    "AI research intern", "AI product manager",
                                                                    "applied scientist"]
    buf_q = ["machine learning", "artificial intelligence"] if args.quick else [
        "machine learning", "artificial intelligence", "AI", "data scientist", "data analyst",
        "software engineer", "python", "research assistant"]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = NOW.astimezone().date().isoformat()
    status_path = OUT_DIR / f"{today}.status.json"
    log(f"find_leads start (python {sys.version.split()[0]})")
    reach = preflight()
    log("preflight: " + json.dumps(reach))
    if not any(v == "ok" for v in reach.values()):
        msg = ("No job site is reachable from here. If every host shows a proxy block, this is running "
               "inside a sandbox with restricted network; run it on the Mac itself (launchd job) instead.")
        log(msg)
        status_path.write_text(json.dumps({"ok": False, "reason": msg, "preflight": reach,
                                           "log": LOG_LINES}, indent=1))
        (OUT_DIR / f"{today}.log").write_text("\n".join(LOG_LINES))
        sys.exit(2)

    global LEDGER, APPLIED
    LEDGER = load_ledger()
    APPLIED = load_applied()
    log(f"ledger: {len(LEDGER)} previously reported jobs")
    leads, counts = [], {}
    # a checkpoint after every source: a run cut short (Mac asleep, killed, time limit) resumes at the next source
    # instead of searching every source again. Kept for 2 hours at most, so a later run starts fresh.
    ckpt_path = OUT_DIR / f"{today}.sources_checkpoint.json"
    try:
        ckpt = json.loads(ckpt_path.read_text())
        age_h = (dt.datetime.now() - dt.datetime.fromisoformat(ckpt["started"])).total_seconds() / 3600
        if age_h > 2:
            ckpt = None
    except (OSError, ValueError, KeyError):
        ckpt = None
    ckpt = ckpt or {"started": dt.datetime.now().isoformat(timespec="seconds"), "sources": {}}
    if ckpt["sources"]:
        log(f"resuming from the checkpoint of {ckpt['started']}: {len(ckpt['sources'])} source(s) already done")
    cut_any = False
    for name, fn in [
        (f"{HOME_LABEL} (LinkedIn, {SEARCH['home']['radius_miles']} mi, all levels)",
         lambda: src_linkedin(buf_q, SEARCH["home"]["linkedin_location"], SEARCH["home"]["radius_miles"], 7, "home")
         if SEARCH["home"]["linkedin_location"] else []),
        ("University job board", lambda: src_university_board(["machine learning", "artificial intelligence",
                                                               "data science", "research"])),
        ("Himalayas", lambda: src_himalayas(q[:4])),
        ("Y Combinator", lambda: src_yc(["machine-learning-engineer", "software-engineer"]
                                        + ([] if args.quick else ["product-manager", "science"]))),
        ("Welcome to the Jungle", lambda: src_wttj(q)),
        ("FreeHire", lambda: src_freehire(q)),
        ("Company job boards (new IDs)", src_company_ats),
        (f"LinkedIn {SEARCH['region']['label'] or 'region'}",
         lambda: src_linkedin(li_q, SEARCH["region"]["linkedin_location"], None, 3, "region")
         if SEARCH["region"]["linkedin_location"] else []),
        (f"LinkedIn {SEARCH['country']}, hyper-recent", lambda: linkedin_hyper_recent(li_q[:3])),
        (f"LinkedIn {SEARCH['country']}", lambda: src_linkedin(li_q, SEARCH["country"], None, 1, "country")),
    ]:
        if name in ckpt["sources"]:
            found = ckpt["sources"][name]
            counts[name] = len(found)
            log(f"source {name}: {len(found)} leads (from the checkpoint, not searched again)")
            leads += found
            continue
        t0 = time.time()
        cut_before = sum("overall time limit reached" in x for x in LOG_LINES)
        failed = False
        try:
            found = fn()
        except Exception as e:  # one broken source never stops the others
            log(f"SOURCE ERROR {name}: {type(e).__name__}: {e}")
            ERRORS.append(f"{name}: {type(e).__name__}: {str(e)[:80]}")
            found, failed = [], True
        counts[name] = len(found)
        log(f"source {name}: {len(found)} leads in {time.time() - t0:.0f}s")
        leads += found
        cut = sum("overall time limit reached" in x for x in LOG_LINES) > cut_before
        cut_any = cut_any or cut or failed
        if not (cut or failed) and found:   # only a complete source is saved; a cut, failed or empty one is searched again
            ckpt["sources"][name] = found
            ckpt_path.write_text(json.dumps(ckpt, default=str))

    # de-duplicate (same company + title + location)
    uniq = {}
    for it in leads:
        key = (it["company"].lower(), re.sub(r"\W+", " ", it["title"].lower()).strip(), it["location"].lower()[:20])
        uniq.setdefault(key, it)
    leads = list(uniq.values())

    # first pass on what we have, then read descriptions for the most promising unread leads
    for it in leads:
        judge(it)
    # read the description before deciding: also for leads rejected only because the title is not AI
    def worth_reading(it):
        if not it.get("needs_jd_fetch") or it.get("jd_read"):
            return False
        rest = [r for r in it["excluded"] if not r.startswith(("no AI/ML work", "low AI/ML fit"))]
        return not rest
    pending = sorted([it for it in leads if worth_reading(it)], key=lambda x: x["_sort"])
    for it in pending[: args.max_jd]:
        fetch_jd(it)
        judge(it)

    seen_path = OUT_DIR / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    for it in leads:
        it["first_seen"] = seen.setdefault(it["url"], today)
        it["new_today"] = it["first_seen"] == today

    kept = sorted([it for it in leads if not it["excluded"]], key=lambda x: x["_sort"])
    dropped = [it for it in leads if it["excluded"]]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seen_path.write_text(json.dumps(seen, indent=0))
    for it in leads:
        it.pop("_sort", None)
        it["description"] = it["description"][:1500]
    (OUT_DIR / f"{today}.json").write_text(json.dumps({"generated": NOW.isoformat(), "counts": counts,
                                                       "kept": kept, "excluded": dropped, "errors": ERRORS}, indent=1))

    import csv
    dec_counts = {}
    for it in leads:
        dec_counts[it["decision"]] = dec_counts.get(it["decision"], 0) + 1
    with (OUT_DIR / f"{today}.screened.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["decision", "reason", "fit", "priority", "freshness", "hours_old", "source", "company", "title",
                    "location", "location_tier", "work_mode", "work_type", "company_size", "employer_type", "url",
                    "platform_posted_at", "sponsorship"])
        order = {"shortlist": 0, "worth a look": 1, "consider": 2, "reject": 3}
        for it in sorted(leads, key=lambda x: (order[x["decision"]], x["priority"], -x["fit"])):
            w.writerow([it["decision"], it["reason"], it["fit"], it["priority"], it.get("fresh_label", ""),
                        "" if it["hours_old"] is None else round(it["hours_old"], 1), it["source"], it["company"],
                        it["title"], it["location"], it["location_tier"], it["work_mode"], it["work_type"],
                        it["company_size"], it.get("employer_type", ""), it["url"],
                        job_dates.posted_at(it.get("hours_old"), NOW.astimezone(dt.timezone.utc)),
                        it.get("sponsorship", "unknown (not stated)")])

    lines = [f"# Job leads {today}", "",
             "Decisions: " + ", ".join(f"{k}: {v}" for k, v in sorted(dec_counts.items()))
             + f". Every lead's decision and reason: {today}.screened.csv", "",
             f"Generated {NOW.astimezone():%Y-%m-%d %H:%M %Z}. Raw leads per source: "
             + "; ".join(f"{k}: {v}" for k, v in counts.items()) + ".",
             f"Kept {len(kept)}, excluded {len(dropped)} (reasons in the JSON). "
             "Sorted by recency group, then location (home area first, from memory/search.json), then company size, then fit.", "",
             "IMPORTANT: every age, freshness label and P1-P4 group in this file is the JOB PLATFORM's claim, not "
             "verified. Official posting dates come only from the company's own website: see "
             f"{today}.employer_dates.md and briefing_run.py dates. Never report a platform age as the official date.",
             ""]
    for p, label in [("P1", "P1 (platform claim): posted in the last 24 hours"), ("P2", "P2 (platform claim): 1-2 days ago"),
                     ("P3", "P3 (platform claim): 3-7 days ago"), ("P4", "P4 (platform claim): older or date unknown")]:
        group = [it for it in kept if it["priority"] == p]
        lines += [f"## {label} ({len(group)})", ""]
        for it in group[:60]:
            age = f"{it['hours_old']:.0f}h ago" if it["hours_old"] is not None else "age unknown"
            lines.append(f"- {it.get('fresh_label','') + ' ' if it.get('fresh_label') else ''}{'(' + it['applicants_label'] + ') ' if it.get('applicants_label') else ''}**{it['title']}**, {it['company']} | {it['location']} ({it['location_tier']}) | {age} | "
                         f"{it['work_mode']} | {it['kind']} | fit {it['fit']} | {it['company_size']} | {it['source']}"
                         + (" | NEW" if it["new_today"] else "") + f"\n  {it['url']}"
                         + (f"\n  Notes: {'; '.join(it['notes'])}" if it["notes"] else ""))
        lines.append("")
    by_src = {}
    for it in kept:
        if it["decision"] == "shortlist":
            by_src.setdefault(it["source"].split(" (")[0], []).append(it)
    lines += ["## Shortlist by source (top 6 each, in priority order)", ""]
    for src, items in by_src.items():
        lines.append(f"### {src} ({len(items)} shortlisted)")
        for it in items[:6]:
            lines.append(f"- {it.get('fresh_label') or it['priority']} **{it['title']}**, {it['company']} | "
                         f"{it['location']} | fit {it['fit']} | {it['url']}")
        lines.append("")
    worth = [it for it in kept if it["decision"] == "worth a look"]
    if worth:
        lines += ["## Also worth a look (part-time / contract / project-based)", ""]
        lines += [f"- **{it['title']}**, {it['company']} | {it['location']} | {it['url']}" for it in worth[:30]] + [""]
    if ERRORS:
        lines += ["## Fetch problems", ""] + [f"- {e}" for e in ERRORS[:20]]
    (OUT_DIR / f"{today}.md").write_text("\n".join(lines))
    status_path.write_text(json.dumps({"ok": True, "finished": dt.datetime.now().isoformat(timespec="seconds"),
                                       "kept": len(kept), "excluded": len(dropped), "counts": counts, "decisions": dec_counts,
                                       "preflight": reach, "hosts_given_up": sorted(HOST_DOWN),
                                       "errors": ERRORS}, indent=1))
    (OUT_DIR / f"{today}.log").write_text("\n".join(LOG_LINES))
    if not cut_any:                     # every source finished: the next run searches them all again, fresh
        ckpt_path.unlink(missing_ok=True)
    print(f"kept {len(kept)} / excluded {len(dropped)} -> {OUT_DIR / (today + '.md')}")
    print(json.dumps(counts))
    if ERRORS:
        print(f"{len(ERRORS)} fetch problems (see report)", file=sys.stderr)


if __name__ == "__main__":
    main()
