#!/usr/bin/env python3
"""Find each lead's official posting date on the employer's own career site or ATS, then re-rank.

Rule (2026-10-29): a job's posting date comes ONLY from the company's official website or its ATS.
When no date can be found there, the job is reported as "Date not found on official company website",
and the job platform's date is shown separately, labelled as the platform's unverified claim. A platform
date is never used, inferred or substituted as the official date.

Free, no login. For every job in today's lead file (or a JSON/CSV you pass):
  1. Employer/ATS link already (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, any page with
     JSON-LD): read the date from the ATS API or from JobPosting.datePosted, and check that the
     posting there has the same title (ATS links can point at a different, renamed requisition).
  2. Aggregator link (LinkedIn, HiringCafe, Himalayas, WTTJ, YC): look the job up on the company's public
     Greenhouse / Lever / Ashby / SmartRecruiters / Workable board by company name, or on its Workday
     site (memory/workday_sites.json, learned from earlier runs), and match the title.
  3. Not found: official date "Date not found on official company website"; the platform's age is kept in
     separate platform_* fields.

Usage:
  verify_employer_dates.py                      # today's shortlist + consider + worth a look
  verify_employer_dates.py --all                # every lead in today's screened file
  verify_employer_dates.py --file jobs.json     # list of {title, company, url, source?, hours_old?, fit?}
  verify_employer_dates.py --check --company Unity --title "Senior ML Engineer" --url URL   # one job, prints JSON
Writes outputs/leads/<date>.employer_dates.md / .json
"""
import argparse, csv, datetime as dt, difflib, html, json, re, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LEADS = ROOT / "outputs" / "leads"
RUNS = ROOT / "outputs" / "runs"
WORKDAY_SITES = ROOT / "memory" / "workday_sites.json"
NOT_FOUND = "Date not found on official company website"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36", "Accept-Language": "en-US"}
# job boards: their dates are never the company's posting date (jobleads.com dated Vellstone on 2026-11-25)
AGGREGATORS = ("linkedin.com", "hiring.cafe", "hiringcafe", "himalayas.app", "welcometothejungle",
               "ycombinator.com", "workatastartup", "joinhandshake", "indeed.", "glassdoor.", "google.com",
               "jobleads.", "adzuna.", "arc.dev", "talent.com", "jooble.", "simplyhired.", "ziprecruiter.",
               "dice.com", "monster.", "careerbuilder.", "builtin", "jobgether", "remoterocketship", "wellfound.",
               "otta.com", "lensa.", "jobright.", "tealhq.", "freehire", "remotive.", "weworkremotely",
               "remote.co", "flexjobs", "snagajob", "theladders", "getwork", "jobtarget", "recruit.net",
               "careerjet", "learn4good", "efinancialcareers", "ai-jobs.net", "aijobs.")
WD_RE = re.compile(r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/[^?#\s]+)?")
BOARD_RE = re.compile(r"greenhouse\.io/([\w-]+)/jobs/|jobs\.lever\.co/([\w-]+)/|jobs\.ashbyhq\.com/([\w.-]+)/")
TITLE_MATCH = 0.72
_board_cache = {}
_wd_sites = None


FETCH_FAILED = "The company site could not be reached from here (network)"
NET_ERRORS = []      # network failures during the current verify() call: not the same as "no date on the site"


def is_aggregator(url):
    return any(a in (url or "").lower() for a in AGGREGATORS)


def browser_date(date, url, how=""):
    """A posting date read in Chrome on the company's own page (or its ATS page) is the company's date: used when
    the Mac's own lookup finds nothing or cannot reach the site. Never a job board's date."""
    if not date or not url or is_aggregator(url):
        return None
    try:
        dt.date.fromisoformat(date[:10])
    except ValueError:
        return None
    return ok(date, f"checked in Chrome on the company page{': ' + how if how else ''}", url)


def fetch(url, timeout=15, as_json=False, data=None):
    try:
        return _fetch(url, timeout, as_json, data)
    except urllib.error.HTTPError as e:
        if e.code in (407, 429, 502, 503, 504):
            NET_ERRORS.append(f"{urllib.parse.urlparse(url).netloc}: HTTP {e.code}")
        raise
    except (urllib.error.URLError, OSError) as e:      # DNS, refused, proxy allowlist (403 tunnel), timeouts
        NET_ERRORS.append(f"{urllib.parse.urlparse(url).netloc}: {e}"[:160])
        raise


def _fetch(url, timeout=15, as_json=False, data=None):
    headers = dict(UA)
    if as_json:
        headers["Accept"] = "application/json"
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    req = urllib.request.Request(url, headers=headers, data=data)
    body = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
    return json.loads(body) if as_json else body


def iso(value):
    """Any date (ISO string, epoch ms/s) -> 'YYYY-MM-DDTHH:MMZ' (UTC) when a time is known,
    'YYYY-MM-DD' when only the day is known, or ''."""
    if value in (None, ""):
        return ""
    try:
        if m := re.fullmatch(r"\s*([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})\s*", str(value)):   # "November  6, 2026"
            return dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").date().isoformat()
        if isinstance(value, (int, float)) or str(value).isdigit():
            v = float(value)
            return dt.datetime.fromtimestamp(v / 1000 if v > 1e11 else v, dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        s = str(value).strip().replace("Z", "+00:00")
        if "T" not in s:
            return dt.date.fromisoformat(s[:10]).isoformat()
        d = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", s))
        if not d.tzinfo:
            return d.strftime("%Y-%m-%dT%H:%M")
        return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    except Exception:
        m = re.search(r"\d{4}-\d{2}-\d{2}", str(value))
        return m.group(0) if m else ""


def slugs(company):
    base = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|technology|labs|group|"
                  r"holdings|plc|gmbh|the)\b\.?", " ", company.lower())
    words = re.findall(r"[a-z0-9]+", base)
    out = []
    for s in ("".join(words), "-".join(words), words[0] if words else ""):
        if s and s not in out:
            out.append(s)
    return out[:3]


def ckey(company):
    return slugs(company)[0] if company and slugs(company) else ""


def title_score(a, b):
    norm = lambda t: " ".join(re.findall(r"[a-z0-9]+", t.lower()))
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


# ---- Workday ---------------------------------------------------------------------------------------
def workday_sites():
    """company key -> 'tenant|wdN|site'. Learned from Workday links that earlier runs recorded."""
    global _wd_sites
    if _wd_sites is not None:
        return _wd_sites
    sites = json.loads(WORKDAY_SITES.read_text()) if WORKDAY_SITES.exists() else {}
    changed = False
    for state in sorted(RUNS.glob("*/state.json"))[-14:]:
        try:
            jobs = json.loads(state.read_text()).get("jobs", {}).values()
        except Exception:
            continue
        for j in jobs:
            for u in (j.get("official_url"), j.get("employer_url"), j.get("url")):
                k = ckey(j.get("company", ""))
                m = WD_RE.match(u or "")
                if m and k and k not in sites:
                    sites[k] = f"{m.group(1)}|{m.group(2)}|{m.group(3)}"
                    changed = True
                # Greenhouse / Lever / Ashby board names, e.g. "addepar1", which cannot be guessed from the name
                b = BOARD_RE.search(u or "")
                if b and k:
                    ats, slug = next((n, v) for n, v in zip(("greenhouse", "lever", "ashby"), b.groups()) if v)
                    if f"{ats}:{slug}" not in sites.get("_boards", {}).get(k, []):
                        sites.setdefault("_boards", {}).setdefault(k, []).append(f"{ats}:{slug}")
                        changed = True
    if changed:
        WORKDAY_SITES.write_text(json.dumps(sites, indent=1, sort_keys=True))
    _wd_sites = sites
    return sites


def workday_detail(tenant, wd, site, path):
    d = fetch(f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}{path}", as_json=True)
    info = d.get("jobPostingInfo", {})
    return info.get("title", ""), iso(info.get("startDate")), info.get("postedOn", ""), \
        f"https://{tenant}.{wd}.myworkdayjobs.com/en-US/{site}{path}"


def workday_search(tenant, wd, site, title):
    """Every posting on the Workday site whose title matches -> [(score, title, date, postedOn, url)]."""
    d = fetch(f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs", as_json=True,
              data={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": title})
    hits = []
    for p in d.get("jobPostings", []):
        s = title_score(title, p.get("title", ""))
        if s >= TITLE_MATCH:
            t, date, posted_on, url = workday_detail(tenant, wd, site, p["externalPath"])
            hits.append((s, t, date, posted_on, url))
    return hits


def from_workday(url, title, company):
    """Direct Workday link or the company's known Workday site -> result dict or None."""
    m = WD_RE.match(url or "")
    tenant = wd = site = None
    if m:
        tenant, wd, site = m.group(1), m.group(2), m.group(3)
        if m.group(4):
            t, date, posted_on, link = workday_detail(tenant, wd, site, m.group(4))
            if date and title_score(title, t) >= TITLE_MATCH:
                return ok(date, f"Workday startDate ({posted_on})", link)
    elif isinstance(workday_sites().get(ckey(company)), str):
        tenant, wd, site = workday_sites()[ckey(company)].split("|")
    if not tenant:
        return None
    hits = sorted(workday_search(tenant, wd, site, title), key=lambda h: (h[0], h[2]), reverse=True)
    if not hits:
        return None
    best = hits[0]
    same = [h for h in hits if abs(h[0] - best[0]) < 0.02 and h[2]]
    if not same:
        return None
    newest = max(same, key=lambda h: h[2])
    note = ""
    if len(same) > 1:
        note = ("the official site lists this title more than once: "
                + "; ".join(f"{h[2]} ({h[3]})" for h in sorted(same, key=lambda h: h[2], reverse=True))
                + "; the newest is used")
    if m and m.group(4) and m.group(4) not in newest[4]:
        note = (note + "; " if note else "") + "the recorded Workday link pointed at a different posting"
    return ok(newest[2], f"Workday startDate ({newest[3]}, title match {newest[0]:.2f})", newest[4], note)


# ---- Other ATS readers -----------------------------------------------------------------------------
def board_jobs(ats, slug):
    """All jobs on a company's public ATS board -> [(title, official date, url, field)]."""
    key = (ats, slug)
    if key in _board_cache:
        return _board_cache[key]
    jobs = []
    try:
        if ats == "greenhouse":
            d = fetch(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", as_json=True)
            # updated_at is an edit time, not a posting date, so it is never used as the official date
            jobs = [(j["title"], iso(j.get("first_published")), j["absolute_url"], "first_published")
                    for j in d.get("jobs", [])]
        elif ats == "lever":
            d = fetch(f"https://api.lever.co/v0/postings/{slug}?mode=json", as_json=True)
            jobs = [(j["text"], iso(j.get("createdAt")), j["hostedUrl"], "createdAt") for j in d]
        elif ats == "ashby":
            d = fetch(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", as_json=True)
            jobs = [(j["title"], iso(j.get("publishedAt")), j.get("jobUrl", ""), "publishedAt") for j in d.get("jobs", [])]
        elif ats == "smartrecruiters":
            d = fetch(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100", as_json=True)
            jobs = [(j["name"], iso(j.get("releasedDate")),
                     f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", "releasedDate") for j in d.get("content", [])]
        elif ats == "workable":
            d = fetch(f"https://apply.workable.com/api/v1/widget/accounts/{slug}", as_json=True)
            jobs = [(j["title"], iso(j.get("published_on")), j.get("url", ""), "published_on") for j in d.get("jobs", [])]
    except Exception:
        jobs = []
    _board_cache[key] = jobs
    return jobs


def ok(date, how, url, note=""):
    return {"official_date": date, "official_status": "found", "official_how": how, "official_url": url,
            "official_note": note}


def from_ats_url(url, title):
    """Direct ATS link -> result dict or None. The posting's own title must match the job's title."""
    u = url
    try:
        if m := re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", u):
            d = fetch(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}", as_json=True)
            if d.get("first_published") and title_score(title, d.get("title", "")) >= TITLE_MATCH:
                return ok(iso(d["first_published"]), "Greenhouse first_published", d.get("absolute_url", u))
            return None
        if m := re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", u):
            d = fetch(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}", as_json=True)
            if d.get("createdAt") and title_score(title, d.get("text", "")) >= TITLE_MATCH:
                return ok(iso(d["createdAt"]), "Lever createdAt", d.get("hostedUrl", u))
            return None
        if m := re.search(r"jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})", u):
            for t, date, link, f in board_jobs("ashby", m.group(1)):
                if m.group(2) in link and date and title_score(title, t) >= TITLE_MATCH:
                    return ok(date, "Ashby publishedAt", link)
            return None
        if "workforcenow.adp.com" in u and (q := urllib.parse.parse_qs(urllib.parse.urlparse(u).query)).get("jobId"):
            d = fetch(adp_api(q), as_json=True)
            fields = {(x.get("nameCode") or {}).get("codeValue"): x.get("dateValue")
                      for x in (d.get("customFieldGroup") or {}).get("dateFields", [])}
            date = fields.get("PostingDate") or d.get("postDate")
            if date and title_score(title, d.get("requisitionTitle", "")) >= TITLE_MATCH:
                return ok(iso(date), "ADP PostingDate", u)
            return None
        if m := re.search(r"smartrecruiters\.com/([\w-]+)/(\d+)", u):
            d = fetch(f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{m.group(2)}", as_json=True)
            if d.get("releasedDate") and title_score(title, d.get("name", "")) >= TITLE_MATCH:
                return ok(iso(d["releasedDate"]), "SmartRecruiters releasedDate", u)
            return None
    except Exception:
        return None
    return None


def adp_api(q):
    """ADP Workforce Now's public career-center API for one requisition (q: the page link's query parameters)."""
    get = lambda k: (q.get(k) or [""])[0]
    return ("https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/job-requisitions/"
            f"{get('jobId')}?cid={get('cid')}&lang=en_US&ccId={get('ccId') or '19000101_000001'}")


def from_jsonld(url, title):
    """Any employer page: JobPosting.datePosted from JSON-LD (title must match), or a datePosted string."""
    try:
        page = fetch(url)
    except Exception:
        return None
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(html.unescape(block.strip()))
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                if node.get("@type") in ("JobPosting", ["JobPosting"]) and node.get("datePosted"):
                    if not node.get("title") or title_score(title, node["title"]) >= TITLE_MATCH:
                        return ok(iso(node["datePosted"]), "JSON-LD datePosted on the employer page", url)
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
            elif isinstance(node, list):
                stack.extend(node)
    if m := re.search(r'"datePosted"\s*:\s*"([^"]+)"', page):
        return ok(iso(m.group(1)), "datePosted in the employer page data", url)
    return None


def from_amazon(company, title, url=""):
    """Amazon's own job site (amazon.jobs) gives each posting's date in its search data."""
    if not re.search(r"\b(amazon|aws|amazon web services)\b", (company or "").lower()) and "amazon.jobs" not in url:
        return None
    job_id = (re.search(r"amazon\.jobs/\w+/jobs/(\d+)", url) or [None, None])[1]
    try:
        data = fetch("https://www.amazon.jobs/en/search.json?result_limit=20&base_query="
                     + urllib.parse.quote(title[:80]), as_json=True)
    except Exception:
        return None
    best = None
    for j in data.get("jobs", []):
        s = 1.0 if job_id and str(j.get("id_icims")) == job_id else title_score(title, j.get("title", ""))
        if s >= TITLE_MATCH and j.get("posted_date") and (best is None or s > best[0]):
            best = (s, j)
    if not best:
        return None
    j = best[1]
    return ok(iso(j["posted_date"]), f"amazon.jobs posted_date (title match {best[0]:.2f})",
              "https://www.amazon.jobs" + j.get("job_path", ""))


def find_on_company_board(company, title):
    best = None
    known = [tuple(x.split(":", 1)) for x in workday_sites().get("_boards", {}).get(ckey(company), [])]
    guessed = [(ats, slug) for slug in slugs(company)
               for ats in ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")]
    for ats, slug in known + guessed:
            for t, date, link, f in board_jobs(ats, slug):
                s = title_score(title, t)
                if date and s >= TITLE_MATCH and (best is None or s > best[0]):
                    best = (s, date, f"{ats.capitalize()} {f} (title match {s:.2f})", link)
            if best and best[0] > 0.9:
                break
    return ok(best[1], best[2], best[3]) if best else None


def platform_fields(job):
    src = (job.get("source") or "").split(" (")[0] or "job platform"
    h = job_dates.hours_since(job.get("platform_posted_at")) if job.get("platform_posted_at") else None
    if h is None:
        h = job_dates.parse_age(job.get("hours_old") if job.get("hours_old") not in (None, "") else job.get("posted"))
    return {"platform": src, "platform_age": job_dates.age_words(h) if h is not None else "no date shown",
            "platform_hours": h, "platform_note": f"from {src}; used only when the company site shows no date"}


def verify(job):
    NET_ERRORS.clear()
    url, title, company = job.get("url", ""), job.get("title", ""), job.get("company", "")
    is_agg = any(a in url for a in AGGREGATORS)
    res = None
    try:
        if not is_agg:
            res = from_workday(url, title, company) if WD_RE.match(url) else (from_ats_url(url, title)
                                                                              or from_jsonld(url, title))
        res = res or from_amazon(company, title, url) or find_on_company_board(company, title) \
            or from_workday("", title, company)
    except Exception:
        res = res or None
    res = res or {"official_date": "", "official_status": NOT_FOUND,
                  "official_how": "no matching posting with a date on the company's own site or ATS "
                                  "(check in Chrome: follow Apply to the employer page)",
                  "official_url": "" if is_agg else url, "official_note": ""}
    if not res.get("official_date") and NET_ERRORS:
        res = {**res, "official_status": FETCH_FAILED, "fetch_error": "; ".join(NET_ERRORS[:3]),
               "official_how": f"{FETCH_FAILED}: {NET_ERRORS[0]}"}
    out = {**res, **platform_fields(job)}
    out["date_check"] = job_dates.compare(job_dates.hours_since(out["official_date"]), out["platform_hours"], out["platform"])
    return out


def official_label(r):
    if not r.get("official_date"):
        return f"{NOT_FOUND}; using {r['platform']}'s date: {r['platform_age']} (platform date)"
    return r["official_date"]


def load_jobs(a):
    if a.file:
        p = Path(a.file)
        if p.suffix == ".csv":
            return list(csv.DictReader(p.open()))
        d = json.loads(p.read_text())
        return d if isinstance(d, list) else d.get("kept", [])
    day = a.date or job_dates.today_local().isoformat()
    screened = LEADS / f"{day}.screened.csv"
    rows = list(csv.DictReader(screened.open())) if screened.exists() else []
    if not a.all:
        rows = [r for r in rows if r.get("decision") in ("shortlist", "consider", "worth a look")]
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file"); ap.add_argument("--date"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--check", action="store_true", help="check one job given by --company/--title/--url")
    ap.add_argument("--company"); ap.add_argument("--title"); ap.add_argument("--url", default="")
    ap.add_argument("--source"); ap.add_argument("--hours", type=float)
    a = ap.parse_args()
    if a.check:
        r = verify({"company": a.company, "title": a.title, "url": a.url, "source": a.source, "hours_old": a.hours})
        print(json.dumps({"official": official_label(r), **r}, indent=1))
        return
    jobs = load_jobs(a)
    if a.limit:
        jobs = jobs[: a.limit]
    out = []
    import jobdb
    cache = jobdb.date_cache()
    reused = 0
    for i, j in enumerate(jobs, 1):
        # checked before: a company date found is kept (it does not change); "no date" is checked again after 24 h
        hit = cache.get(j.get("url", ""))
        if hit and (hit["official_date"] or jobdb.hours_ago(hit["_checked"]) < 24):
            r = {k: v for k, v in hit.items() if k != "_checked"}
            r.update(platform_fields(j))
            r["date_check"] = job_dates.compare(job_dates.hours_since(r["official_date"]), r["platform_hours"], r["platform"])
            reused += 1
        else:
            r = verify(j)
            if r.get("official_status") != FETCH_FAILED:      # a network failure is checked again next run, not cached
                jobdb.save_date_check(j.get("url", ""), r)
        out.append({"title": j.get("title", ""), "company": j.get("company", ""), "source_url": j.get("url", ""),
                    "fit": j.get("fit", ""), **r})
        print(f"[{i}/{len(jobs)}] {j.get('company','')[:28]:28} {r['official_date'] or '-':17} "
              f"{r['official_how'][:60]}", file=sys.stderr)
    # official dates newest first; jobs without an official date after them, never ranked by the platform's date
    dated = sorted([x for x in out if x["official_date"]], key=lambda x: x["official_date"], reverse=True)
    out = dated + [x for x in out if not x["official_date"]]
    day = a.date or job_dates.today_local().isoformat()
    stem = str(LEADS / f"{day}.employer_dates")
    Path(stem + ".json").write_text(json.dumps(out, indent=1))
    lines = ["Posting date: the company website's when it shows one; otherwise the job platform's, marked as such.", "",
             "| Rank | Job Title | Company | Official Posted Date (company website) | Official Link | "
             "Platform Date | Date Check | Relevancy Score |",
             "|---|---|---|---|---|---|---|---|"]
    for n, x in enumerate(out, 1):
        official = x["official_date"] or f"{NOT_FOUND} (using the platform date)"
        if x.get("official_note"):
            official += f" (note: {x['official_note']})"
        link = x["official_url"] or "(none found)"
        lines.append(f"| {n} | {x['title']} | {x['company']} | {official} | {link} | "
                     f"{x['platform']}: {x['platform_age']} | {x.get('date_check') or '-'} | {x['fit']} |")
    Path(stem + ".md").write_text("\n".join(lines) + "\n")
    print(f"official date found for {len(dated)}/{len(out)}; {reused} reused from earlier checks; wrote {stem}.md")


if __name__ == "__main__":
    main()
