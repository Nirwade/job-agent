#!/usr/bin/env python3
"""Watch companies' own job boards (Greenhouse, Lever, Ashby, Workday, ADP) and report genuinely new jobs.

Every few hours (launchd com.jobagent.ats): for each known company board, list its open jobs, keep the
AI/ML ones in the US, and compare their job IDs with what was seen before. A new ID is a new listing, even
when a job board shows an old date. Being on the company's own board means the job is open and has an
Apply button there, and its date is the company's official date.

Boards are learned automatically from every company link the job search has seen (lead files, the shared
ledger, run states), so the list grows by itself.

    ats_watch.py            check every board, write outputs/leads/ats_new.json
    ats_watch.py --boards   list the boards it knows
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_dates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SEEN = ROOT / "memory" / "ats_seen.json"
BOARDS = ROOT / "memory" / "ats_boards.json"
OUT = ROOT / "outputs" / "leads" / "ats_new.json"
KEEP_NEW_HOURS = 48       # how long a new job stays in the file for the lead finder
AI_TITLE = re.compile(r"\b(machine learning|ml|ai|artificial intelligence|llm|nlp|genai|generative|data scien|"
                      r"applied scien|research (engineer|scientist|intern)|mlops|forward deployed|computer vision|"
                      r"deep learning|agent)", re.I)
US = re.compile(r"\b(united states|usa|u\.s\.|remote|new york|ny|ca|wa|ma|tx|il|nj|pa|ga|co|va|dc|nc|or|fl|"
                r"san francisco|seattle|boston|austin|chicago|atlanta|denver|los angeles)\b", re.I)
PATTERNS = {"greenhouse": re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/"),
            "lever": re.compile(r"jobs\.lever\.co/([\w-]+)/"),
            "ashby": re.compile(r"jobs\.ashbyhq\.com/([\w.-]+)/"),
            "workday": re.compile(r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)")}


def fetch(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None,
                                 headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                                          **({"Content-Type": "application/json"} if data else {})})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())


def learn_boards():
    """Every company board seen anywhere in the job search."""
    boards = json.loads(BOARDS.read_text()) if BOARDS.exists() else {}
    text = []
    for p in list((ROOT / "outputs" / "leads").glob("*.json")) + list((ROOT / "outputs" / "runs").glob("*/state.json")) \
            + [ROOT / "memory" / "shared_jobs.json", ROOT / "memory" / "workday_sites.json"]:
        try:
            text.append(p.read_text())
        except OSError:
            pass
    blob = "\n".join(text)
    for ats, pat in PATTERNS.items():
        for m in pat.finditer(blob):
            key = f"{ats}:{'|'.join(m.groups())}"
            boards.setdefault(key, {"added": job_dates.now_utc().date().isoformat()})
    # ADP Workforce Now boards: the link names only an account id, so the company comes from the run state's job
    for p in (ROOT / "outputs" / "runs").glob("*/state.json"):
        try:
            for j in json.loads(p.read_text()).get("jobs", {}).values():
                m = re.search(r"workforcenow\.adp\.com/\S*?[?&]cid=([0-9a-f-]{36})", j.get("official_url") or "")
                if m and j.get("company"):
                    boards.setdefault(f"adp:{m.group(1)}|{j['company']}",
                                      {"added": job_dates.now_utc().date().isoformat()})
        except (OSError, ValueError):
            pass
    for k, v in json.loads((ROOT / "memory" / "workday_sites.json").read_text()).items() \
            if (ROOT / "memory" / "workday_sites.json").exists() else []:
        if isinstance(v, str):
            boards.setdefault("workday:" + v, {"added": job_dates.now_utc().date().isoformat()})
    BOARDS.write_text(json.dumps(boards, indent=0, sort_keys=True))
    return boards


def board_jobs(key):
    """[(job id, title, location, official date, link)] for one board."""
    ats, ref = key.split(":", 1)
    if ats == "greenhouse":
        return [(f"gh:{ref}:{j['id']}", j["title"], (j.get("location") or {}).get("name", ""),
                 j.get("first_published") or "", j["absolute_url"])
                for j in fetch(f"https://boards-api.greenhouse.io/v1/boards/{ref}/jobs").get("jobs", [])]
    if ats == "lever":
        return [(f"lv:{ref}:{j['id']}", j["text"], (j.get("categories") or {}).get("location", ""),
                 _ms(j.get("createdAt")), j["hostedUrl"])
                for j in fetch(f"https://api.lever.co/v0/postings/{ref}?mode=json")]
    if ats == "ashby":
        return [(f"ab:{ref}:{j['id']}", j["title"], j.get("location", ""), j.get("publishedAt") or "", j.get("jobUrl", ""))
                for j in fetch(f"https://api.ashbyhq.com/posting-api/job-board/{ref}").get("jobs", [])]
    if ats == "adp":
        cid = ref.split("|")[0]
        d = fetch("https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/"
                  f"job-requisitions?cid={cid}&lang=en_US&ccId=19000101_000001&$top=100")
        out = []
        for j in d.get("jobRequisitions", []):
            ext = next((x.get("stringValue") for x in (j.get("customFieldGroup") or {}).get("stringFields", [])
                        if (x.get("nameCode") or {}).get("codeValue") == "ExternalJobID"), "")
            loc = "; ".join((x.get("nameCode") or {}).get("shortName", "").strip() for x in j.get("requisitionLocations", []))
            out.append((f"adp:{cid}:{j.get('itemID')}", j.get("requisitionTitle", ""), loc, j.get("postDate") or "",
                        "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?"
                        f"cid={cid}&ccId=19000101_000001&jobId={ext}"))
        return out
    if ats == "workday":
        tenant, wd, site = ref.split("|")
        base = f"https://{tenant}.{wd}.myworkdayjobs.com"
        out = []
        for q in ("machine learning", "AI engineer", "data scientist"):
            for j in fetch(f"{base}/wday/cxs/{tenant}/{site}/jobs",
                           {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q}).get("jobPostings", []):
                h = job_dates.parse_age(j.get("postedOn", ""))
                out.append((f"wd:{tenant}:{j['externalPath']}", j["title"], j.get("locationsText", ""),
                            job_dates.posted_at(h) if h is not None else "", f"{base}/en-US/{site}{j['externalPath']}"))
        return out
    return []


def _ms(v):
    if not v:
        return ""
    import datetime as dt
    return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def main():
    boards = learn_boards()
    if "--boards" in sys.argv:
        print("\n".join(sorted(boards)))
        return
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    first_time = not seen
    now = job_dates.now_utc().isoformat(timespec="minutes")
    new, failed = [], 0
    for key in sorted(boards):
        try:
            jobs = board_jobs(key)
        except Exception:
            failed += 1
            continue
        known_board = any(k.startswith(key.split(":")[0][:2]) for k in seen) and boards[key].get("checked")
        boards[key]["checked"] = now
        for jid, title, loc, posted, link in jobs:
            if not AI_TITLE.search(title) or (loc and not US.search(loc)):
                continue
            if jid in seen:
                continue
            seen[jid] = now
            h = job_dates.hours_since(posted)
            # the first look at a board only reports what the company posted in the last 2 days
            if (first_time or not known_board) and (h is None or h > KEEP_NEW_HOURS):
                continue
            parts = key.split(":", 1)[1].split("|")
            company = parts[1] if key.startswith("adp:") and len(parts) > 1 else parts[0]
            new.append({"id": jid, "title": title, "company": company, "location": loc, "url": link,
                        "official_date": posted, "found": now, "board": key})
        time.sleep(0.3)
    BOARDS.write_text(json.dumps(boards, indent=0, sort_keys=True))
    SEEN.write_text(json.dumps(seen, indent=0))
    old = json.loads(OUT.read_text()) if OUT.exists() else []
    keep = [x for x in old if (job_dates.hours_since(x["found"]) or 0) <= KEEP_NEW_HOURS] + new
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(keep, indent=1))
    print(f"{len(boards)} company boards checked ({failed} failed); {len(new)} new AI/ML jobs; {len(keep)} in the file.")


if __name__ == "__main__":
    main()
