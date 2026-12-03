#!/usr/bin/env python3
"""Application history, outcome learning, and job-route checks for the candidate's job agent.

Reads job-related email events (one JSON object per line), classifies them, and keeps:
  memory/application_events.jsonl   every classified email event (deduplicated by message_id)
  memory/application_history.json   one record per application with its status timeline
  memory/recruiter_history.json     recruiters / agencies / gig platforms seen, with counts

    python3 scripts/job_intel.py ingest <events.jsonl>     # add new email events (safe to re-run)
    python3 scripts/job_intel.py report                     # outcome patterns, conflicts, follow-ups
    python3 scripts/job_intel.py check --company C --title T  # applied / reported / recruiter conflict?
    python3 scripts/job_intel.py route <url>                # is this job's application route active?

Input line format (from the Gmail task):
  {"message_id": "...", "date": "2026-10-24T15:48:43Z", "sender": "alerts@virtusa.com",
   "subject": "...", "snippet": "first 300 characters", "thread_id": "..."}

Only extracted facts are stored (no full email bodies). Read-only toward the outside world:
nothing here sends email, applies to jobs, or shares documents.
"""
import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEM = ROOT / "memory"
EVENTS = MEM / "application_events.jsonl"
HISTORY = MEM / "application_history.json"
RECRUITERS = MEM / "recruiter_history.json"
LEDGER = ROOT / "outputs" / "reported_jobs.csv"
MIN_SAMPLE = 20   # below this, a pattern is shown as "not enough data"

# ---------------------------------------------------------------- vocabulary

ATS_DOMAINS = {
    "greenhouse-mail.io": "Greenhouse", "greenhouse.io": "Greenhouse", "ashbyhq.com": "Ashby",
    "hire.lever.co": "Lever", "lever.co": "Lever", "myworkday.com": "Workday", "workablemail.com": "Workable",
    "jobvite.com": "Jobvite", "smartrecruiters.com": "SmartRecruiters", "successfactors.com": "SuccessFactors",
    "adp.com": "ADP", "clearcompany.com": "ClearCompany", "icims.com": "iCIMS", "gem.com": "Gem",
    "taleo.net": "Taleo", "bamboohr.com": "BambooHR", "recruitee.com": "Recruitee",
}
LINKEDIN = ("jobs-noreply@linkedin.com",)
FREELANCE = ("dataannotation", "mercor", "project-sandbox@uber.com", "outlier", "remotasks", "alignerr",
             "micro1", "turing.com", "enthu.com", "scale.jobs", "upwork", "toptal")
JOB_PORTALS_NOISE = ("naukri.com", "shine.com", "jobsalert", "glassdoor.com", "wellfound.com", "inpractise.com",
                     "thetrove.io", "fdetimes", "scaler.com", "wayup.com", "ubwise@", "messages-noreply@linkedin.com")
STAFFING_HINTS = re.compile(
    r"(staffing|talent solutions|recruit(ment|ing) (firm|agency|partner)|on behalf of (our|my|a) client|"
    r"my client|our client|one of our clients|implementation partner|right to represent|\bc2c\b|corp[- ]to[- ]corp|"
    r"\bw2\b|1099|contract to hire|resume to|share (your|an) updated resume|reply with (an )?updated resume|"
    r"tekpro|kaltech|momentousa|galent|sampoorna|bluepeak|harnham|pop-up talent|insight global|teksystems|"
    r"robert half|randstad|kforce|apex systems|cybercoders|dice\.com)", re.I)
CONSULTANCIES = re.compile(r"\b(deloitte|accenture|pwc|ey|ernst|kpmg|cognizant|infosys|capgemini|wipro|tcs|"
                           r"tata consultancy|slalom|huron|virtusa|genpact|hcl|ibm consulting|booz allen)\b", re.I)
SCAM_HINTS = re.compile(
    r"(social security|\bssn\b|bank (account|details)|routing number|pay (a|the) (fee|deposit)|"
    r"purchase (equipment|a laptop)|gift card|telegram|whatsapp|signal app|check (will be|to) deposit|"
    r"confirm your (profile|personal) details|verify your details|walk-in interview)", re.I)

APPLIED = re.compile(r"(thank(s| you) for (applying|your application|your interest)|application (received|"
                     r"submitted|was sent)|received your application|we have received|successfully received|"
                     r"your application (to|for|was)|keep track of your application)", re.I)
REJECTED = re.compile(r"(not (be )?moving forward|not to (proceed|move forward)|decided to (pursue|move forward with) "
                      r"other|unfortunately|not selected|will not be moving|position has been filled|filled the|"
                      r"not able to consider|do not see a match|regret to inform|not in a position|other candidates)", re.I)
INTERVIEW = re.compile(r"(schedule (an|a|your) (interview|call|chat)|interview (invitation|request|availability)|"
                       r"invit\w+ (you )?to (an? |your )?(\w+ )?interview|interview with|would (like|love) to (speak|chat|talk|meet)|"
                       r"schedule (a )?time|phone screen|technical (interview|screen)|next round|"
                       r"availability for (a|an) (call|interview)|calendly|book a time)", re.I)
ASSESSMENT = re.compile(r"(hackerrank|codesignal|coderpad|codility|take[- ]home|online assessment|coding challenge|"
                        r"complete (the|your|a) assessment|skills? assessment)", re.I)

REQ_ID = re.compile(r"\b(R-?\d{5,7}|JR-?\d{5,8}|P-\d{5,7}|\d{6,9})\b")
USER_EMAIL = next((json.loads(f.read_text()).get("email", "") for f in
                   (Path(__file__).resolve().parent.parent / "memory" / x for x in ("contact.json", "contact.example.json"))
                   if f.exists()), "")
# ordered from most to least specific; each returns (role, company) groups where available
SPECIFIC = [
    re.compile(r"your application to (?P<role>.+?) at (?P<co>[A-Z][\w&.' ü-]+)", re.I),
    re.compile(r"your application was sent to (?P<co>[A-Z][\w&.' ü-]+)", re.I),
    re.compile(r"application for (?P<role>.+?) at (?P<co>[A-Z][\w&.'! -]+?)(?:[!.,]|$)", re.I),
    re.compile(r"applying to (?P<role>.+?) at (?P<co>[A-Z][\w&.'! -]+?)(?:\.|!|,|\s+Your|$)", re.I),
    re.compile(r"(?:position of|role of)\s+(?:job title:\s*)?(?P<role>.+?)(?:\s+job id|,|\.|\s+-\s+\d| at | in [A-Z]|\(|$)", re.I),
    re.compile(r"for:\s*(?:R-?\d+\s+)?(?P<role>.+?)\s*\((?:open|closed)\)", re.I),
    re.compile(r"(?:for|to) the (?P<role>.+?) (?:role|position|opening|job|opportunity)(?: at (?P<co>[A-Z][\w&.' -]+?))?(?:[!.,]|$| here| and)", re.I),
    re.compile(r"(?:application|applying) for (?:the |our |a |an )?(?P<role>.+?)(?: role| position| opening| at | and |,|\.|!|$)", re.I),
    re.compile(r"interest in (?:the |our )?(?P<role>[A-Z].+?) (?:role|position|opening)", re.I),
]
CO_PATTERNS = [
    re.compile(r"application with (?P<co>[A-Z][\w&.'® -]+?) (?:has been|was)", re.I),
    re.compile(r"(?:applying to|applied to|apply to|joining|join|career with|career at|opportunity with|interest in) "
               r"(?:the )?(?P<co>[A-Z][\w&.'!® -]{1,35}?)(?:[!.,]| team| family| as | Inc|$)"),
    re.compile(r"^(?P<co>[A-Z][\w&.' -]{1,30}?)(?: \| | - | Job Application| Application)", re.M),
    re.compile(r"(?:Applying|Application) to (?P<co>[A-Z][\w&.'! -]{1,30}?)(?:[!.,]|$)"),
]
STOP_CO = re.compile(r"(?i)^(our|the|your|this|a|an|us|you|it|applying|application|thank you|update|job|career|"
                     r"position|role|team|opportunity|interest|careers|hello|dear|hi)$")

# ---------------------------------------------------------------- helpers


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def domain_of(sender):
    m = re.search(r"@([A-Za-z0-9.-]+)", sender or "")
    return m.group(1).lower() if m else ""


GENERIC_DOMAINS = ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "linkedin.com")
DOMAIN_NAMES = {"americanexpress": "American Express", "uhg": "UnitedHealth Group", "gehc": "GE HealthCare",
                "spgi": "Kensho (S&P Global)", "kiongroup": "Dematic", "sralab": "Shirley Ryan AbilityLab",
                "my7elevenhr": "7-Eleven", "bnycareerspeople": "BNY", "bny": "BNY", "amazon": "Amazon",
                "cvshealth": "CVS Health", "bigcommerce": "BigCommerce", "sonyglobal": "Sony", "huron": "Huron",
                "moog": "Moog", "amgen": "Amgen", "topgolf": "Topgolf", "northwind": "North Wind",
                "gaumardscientific": "Gaumard Scientific", "ibm": "IBM", "amd": "AMD", "deloitte": "Deloitte",
                "cast": "Cast AI", "stellarcyber": "Stellar Cyber", "jobs": "Amazon", "virtusa": "Virtusa",
                "galent": "Galent", "waymo": "Waymo", "figma": "Figma", "figure": "Figure AI", "scopely": "Scopely"}


def clean_role(r):
    r = re.sub(r"\s+", " ", r or "").strip(" -:\"'")
    r = re.split(r"\. |!| We | we | Your | your ", r)[0]
    r = re.sub(r"(?i)^(the|a|an|our|your)\s+", "", r)
    r = re.sub(r"(?i)^(position of|role of)\s+", "", r)
    r = re.sub(r"(?i)\s+(opportunity here|opportunity|position|role|opening|job)$", "", r)
    r = re.sub(r"(?i)\s+(to|at|with) [A-Z][\w&.' -]+$", "", r)
    r = re.sub(r"(?i)\s+in [A-Z][a-z]+( [A-Z][a-z]+)?(, [A-Z]{2})?$", "", r)
    r = re.sub(r"(?i)^(R-?\d{5,7}|JR-?\d+|\d{4}-\d{4,6}|\d{6,9})\s*-?\s*", "", r)
    bad = re.search(r"(?i)\b(interest|career with|join the team|we receive|our team|opportunity with)\b", r)
    return "" if bad or not (3 < len(r) < 100) or STOP_CO.match(r) else r.strip(" -")


def clean_co(c):
    c = re.sub(r"\s+", " ", c or "").strip(" -!.,®")
    c = re.split(r"(?i)\s+(was|has|is|shortly|for|and|as|we|our|will|have)\b", c)[0]
    c = re.sub(r"(?i)\s+(inc|llc|ltd|group|corp)\.?$", "", c).strip(" -!.,")
    bad = re.match(r"(?i)^(thank|your|update|application|applying|regarding|keep|sign|welcome|dear|hi|hello)", c)
    return "" if (not c or bad or STOP_CO.match(c) or len(c) > 40) else c


def company_from_sender(sender):
    d = domain_of(sender)
    local = (sender or "").split("@")[0].lower()
    if d.endswith("myworkday.com") or d.endswith("adp.com"):
        key = re.sub(r"(\.hr|hr)$", "", local).replace(".", "")
        return DOMAIN_NAMES.get(key) or DOMAIN_NAMES.get(local) or key.title()
    if not d or any(d.endswith(x) for x in ATS_DOMAINS) or d.endswith(GENERIC_DOMAINS) or "linkedin" in d:
        return ""
    sld = "amazon" if d.endswith("amazon.jobs") else (d.split(".")[-2] if d.count(".") >= 1 else d)
    for k in (local, sld):
        if k in DOMAIN_NAMES:
            return DOMAIN_NAMES[k]
    return sld.title()


def extract(sender, subject, snippet):
    role = ""
    company = company_from_sender(sender)
    for text in (subject or "", snippet or ""):
        for pat in SPECIFIC:
            m = pat.search(text)
            if m:
                gd = m.groupdict()
                role = role or clean_role(gd.get("role") or "")
                if not company:
                    company = clean_co(gd.get("co") or "")
            if role and company:
                break
    if not company:
        for text in (subject or "", snippet or ""):
            for pat in CO_PATTERNS:
                m = pat.search(text)
                if m and clean_co(m.group("co")):
                    company = clean_co(m.group("co"))
                    break
            if company:
                break
    if role and company and ckey(role) == ckey(company):
        role = ""
    return role, company


def ckey(s):
    """Compact company key so 'Stellar Cyber' and 'stellarcyber' match."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def classify(ev):
    sender, subject, snippet = ev.get("sender", ""), ev.get("subject", ""), ev.get("snippet", "")
    text = f"{subject} {snippet}"
    d = domain_of(sender)
    route = next((v for k, v in ATS_DOMAINS.items() if d.endswith(k)), "")
    if sender.lower() in LINKEDIN:
        route = "LinkedIn Easy Apply"
    flags = []
    if SCAM_HINTS.search(text):
        flags.append("possible scam / unsafe request")
    if any(x in sender.lower() for x in FREELANCE):
        kind, channel = "freelance_gig", "freelance platform"
    elif any(x in sender.lower() for x in JOB_PORTALS_NOISE):
        kind, channel = "newsletter_or_alert", "job portal / newsletter"
    elif REJECTED.search(text) and (route or APPLIED.search(text) or "application" in text.lower()):
        kind, channel = "rejection", route or "direct"
    elif INTERVIEW.search(text):
        kind, channel = "interview", route or "direct"
    elif ASSESSMENT.search(text):
        kind, channel = "assessment", route or "direct"
    elif APPLIED.search(text) and (route or "application" in text.lower() or "applying" in text.lower()):
        kind, channel = "applied", route or "direct"
    elif STAFFING_HINTS.search(text) or STAFFING_HINTS.search(sender):
        kind, channel = "recruiter_outreach", "staffing agency"
    else:
        kind, channel = "other", route or ""
    employer_type = ("job portal / newsletter" if kind == "newsletter_or_alert" else "staffing agency" if (STAFFING_HINTS.search(text) or STAFFING_HINTS.search(sender))
                     and kind in ("recruiter_outreach", "applied", "other") and not route
                     else "freelance platform" if kind == "freelance_gig"
                     else "consultancy" if CONSULTANCIES.search(text + " " + sender) else "direct employer")
    role, company = extract(sender, subject, snippet)
    if (sender or "").lower() == USER_EMAIL and ev.get("to"):
        company = company_from_sender(ev["to"]) or company
    if (sender or "").lower() == USER_EMAIL:
        kind, channel, employer_type = "submitted_to_recruiter", "staffing agency", "staffing agency"
    req = REQ_ID.search(text)
    return {**ev, "type": kind, "channel": channel, "route": route, "employer_type": employer_type,
            "company": company, "role": role, "req_id": req.group(1) if req else "", "flags": flags,
            "sender_domain": d}


def app_key(company, role):
    return f"{norm(company)}|{norm(role)}"

# ---------------------------------------------------------------- commands


def cmd_ingest(a):
    seen = set()
    if EVENTS.exists():
        for line in EVENTS.read_text().splitlines():
            try:
                seen.add(json.loads(line)["message_id"])
            except Exception:
                pass
    new = []
    for line in Path(a.file).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        ev = json.loads(line)
        if ev.get("message_id") in seen:
            continue
        seen.add(ev["message_id"])
        new.append(classify(ev))
    MEM.mkdir(parents=True, exist_ok=True)
    with EVENTS.open("a") as f:
        for ev in new:
            f.write(json.dumps({k: ev.get(k) for k in ("message_id", "thread_id", "date", "sender", "to", "sender_domain",
                                                        "subject", "type", "channel", "route", "employer_type",
                                                        "company", "role", "req_id", "flags")}) + "\n")
    rebuild()
    counts = {}
    for ev in new:
        counts[ev["type"]] = counts.get(ev["type"], 0) + 1
    print(f"ingested {len(new)} new events: {counts}")
    for ev in new:
        if ev["flags"]:
            print(f"  FLAG {ev['date'][:10]} {ev['sender']}: {', '.join(ev['flags'])} | {ev['subject'][:70]}")


def similar(a, b):
    a, b = set(norm(a).split()), set(norm(b).split())
    return len(a & b) / max(1, min(len(a), len(b))) if a and b else 0.0


def rebuild():
    events = [json.loads(l) for l in EVENTS.read_text().splitlines() if l.strip()] if EVENTS.exists() else []
    events.sort(key=lambda e: e.get("date") or "")
    apps, recs = {}, {}
    order = {"applied": 0, "assessment": 1, "interview": 2, "rejection": 3}
    for e in events:
        etype = "applied" if e["type"] == "submitted_to_recruiter" else e["type"]
        if etype in order:
            co = ckey(e["company"])
            day = (e.get("date") or "")[:10]
            key = None
            if etype != "applied":
                # an outcome belongs to an earlier application at the same company:
                # same requisition ID first, then the most similar role, then the latest one
                cands = [(k, r) for k, r in apps.items() if ckey(r["company"]) == co and (r["applied_on"] or "") <= day]
                by_req = [k for k, r in cands if e["req_id"] and r.get("req_id") == e["req_id"]]
                if by_req:
                    key = by_req[-1]
                elif cands:
                    scored = sorted(cands, key=lambda kr: (similar(kr[1]["role"], e["role"]), kr[1]["applied_on"] or ""))
                    best = scored[-1]
                    if not e["role"] or not best[1]["role"] or similar(best[1]["role"], e["role"]) >= 0.5:
                        key = best[0]
            if key is None:
                key = f"{co}|{e['req_id'] or norm(e['role']) or e['message_id']}"
            rec = apps.setdefault(key, {"company": e["company"], "role": e["role"], "req_id": e["req_id"],
                                        "route": e["route"], "employer_type": e["employer_type"],
                                        "applied_on": None, "status": "applied", "timeline": []})
            rec["role"] = rec["role"] or e["role"]
            rec["req_id"] = rec["req_id"] or e["req_id"]
            rec["route"] = rec["route"] or e["route"]
            rec["timeline"].append({"date": day, "event": e["type"], "message_id": e["message_id"]})
            if etype == "applied":
                rec["applied_on"] = rec["applied_on"] or day
            elif order[etype] >= order.get({"rejected": "rejection"}.get(rec["status"], rec["status"]), 0):
                rec["status"] = {"assessment": "assessment", "interview": "interview", "rejection": "rejected"}[etype]
            if not rec["applied_on"]:
                rec["applied_on"] = None
        if e["type"] in ("recruiter_outreach", "freelance_gig", "submitted_to_recruiter") \
                or e["employer_type"] == "staffing agency" or e.get("flags"):
            rkey = domain_of(e.get("to") or "") if (e.get("sender") or "").lower() == USER_EMAIL else (e["sender_domain"] or e["sender"])
            r = recs.setdefault(rkey, {"kind": e["employer_type"], "contacts": 0,
                                                                    "first": (e["date"] or "")[:10], "subjects": []})
            r["contacts"] += 1
            r["last"] = (e["date"] or "")[:10]
            r["subjects"] = (r["subjects"] + [e["subject"][:80]])[-5:]
            if e.get("flags"):
                r["flags"] = sorted(set(r.get("flags", []) + e["flags"]))
    # submission conflicts: the same role reached through more than one channel
    seen = {}
    for k, r in apps.items():
        sig = (ckey(r["company"]), norm(r["role"]))
        seen.setdefault(sig, []).append(k)
    for sig, ks in seen.items():
        if len(ks) > 1 and sig[1]:
            for k in ks:
                apps[k]["possible_duplicate_submission"] = True
    HISTORY.write_text(json.dumps(apps, indent=1))
    RECRUITERS.write_text(json.dumps(recs, indent=1))


def rate(n, d):
    if d < MIN_SAMPLE:
        return f"{n}/{d} (not enough data)"
    # Laplace smoothing so small groups do not look extreme
    return f"{n}/{d} = {100 * (n + 1) / (d + 2):.0f}% (smoothed)"


def cmd_report(_):
    apps = read_json(HISTORY, {})
    recs = read_json(RECRUITERS, {})
    events = [json.loads(l) for l in EVENTS.read_text().splitlines() if l.strip()] if EVENTS.exists() else []
    total = len(apps)
    by = lambda f: {}
    lines = [f"# Application outcomes ({dt.date.today()})", "",
             f"Applications tracked: {total}. Email events: {len(events)}."]
    status = {}
    for r in apps.values():
        status[r["status"]] = status.get(r["status"], 0) + 1
    lines.append("Status: " + ", ".join(f"{k} {v}" for k, v in sorted(status.items())))
    responded = sum(1 for r in apps.values() if r["status"] != "applied")
    positive = sum(1 for r in apps.values() if r["status"] in ("interview", "assessment"))
    lines += ["", f"Any response: {rate(responded, total)}", f"Interview or assessment: {rate(positive, total)}", ""]
    for field, label in (("route", "application route"), ("employer_type", "employer type")):
        groups = {}
        for r in apps.values():
            g = groups.setdefault(r.get(field) or "unknown", [0, 0, 0])
            g[0] += 1
            g[1] += r["status"] == "rejected"
            g[2] += r["status"] in ("interview", "assessment")
        lines.append(f"By {label}:")
        for k, (n, rej, pos) in sorted(groups.items(), key=lambda x: -x[1][0]):
            lines.append(f"  - {k}: {n} applied, rejected {rate(rej, n)}, interview/assessment {rate(pos, n)}")
        lines.append("")
    days = []
    for r in apps.values():
        if r["status"] == "rejected" and r["applied_on"]:
            rej = [t["date"] for t in r["timeline"] if t["event"] == "rejection"]
            if rej:
                days.append((dt.date.fromisoformat(rej[-1]) - dt.date.fromisoformat(r["applied_on"])).days)
    if days:
        days.sort()
        lines.append(f"Days from application to rejection: median {days[len(days) // 2]}, range {days[0]}-{days[-1]}.")
    waiting = [r for r in apps.values() if r["status"] == "applied" and r["applied_on"] and
               (dt.date.today() - dt.date.fromisoformat(r["applied_on"])).days >= 14]
    lines += ["", f"Follow-up candidates (applied 14+ days ago, no reply): {len(waiting)}"]
    lines += [f"  - {r['company']} | {r['role'] or '(role not parsed)'} | applied {r['applied_on']}" for r in waiting[:15]]
    lines += ["", "Recruiters, agencies and gig platforms seen:"]
    for d, r in sorted(recs.items(), key=lambda x: -x[1]["contacts"])[:20]:
        lines.append(f"  - {d}: {r['kind']}, {r['contacts']} contact(s), last {r.get('last')}"
                     + (f", FLAGS: {', '.join(r['flags'])}" if r.get("flags") else ""))
    noise = sum(1 for e in events if e["type"] in ("newsletter_or_alert", "freelance_gig"))
    lines += ["", f"Not counted as interview signals: {noise} newsletter, job-alert and freelance-gig emails."]
    print("\n".join(lines))


def cmd_check(a):
    apps = read_json(HISTORY, {})
    c, t = ckey(a.company), norm(a.title)
    hits = [r for k, r in apps.items() if ckey(r["company"]) == c and (not t or not r["role"] or
                                                                     t in norm(r["role"]) or norm(r["role"]) in t)]
    if hits:
        for r in hits:
            print(f"ALREADY APPLIED: {r['company']} | {r['role']} | applied {r['applied_on']} | status {r['status']}")
        sys.exit(2)
    company_any = [r for k, r in apps.items() if ckey(r["company"]) == c]
    if company_any:
        print(f"NOTE: applied to {len(company_any)} other role(s) at this company: "
              + "; ".join(f"{r['role']} ({r['status']})" for r in company_any[:5]))
    if LEDGER.exists() and re.search(rf"(?im)^[^,]*,{re.escape(a.company)},{re.escape(a.title)},", LEDGER.read_text()):
        print("NOTE: already reported in an earlier briefing")
    print("ok: no previous application found")


def route_status(url):
    """Check a job's application route through the ATS's public job API (free, no login)."""
    u = url or ""
    try:
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", u) or \
            re.search(r"job-boards\.greenhouse\.io/([\w-]+)/jobs/(\d+)", u)
        if m:
            api = f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}"
        elif (m := re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", u)):
            api = f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}"
        elif (m := re.search(r"jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})", u)):
            req = urllib.request.Request(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}",
                                         headers={"User-Agent": "Mozilla/5.0"})
            data = json.loads(urllib.request.urlopen(req, timeout=20).read())
            ids = {j.get("id") for j in data.get("jobs", [])}
            return ("active (Ashby)" if m.group(2) in ids else "closed (not on the Ashby board)")
        elif "linkedin.com" in u or "hiringcafe" in u or "welcometothejungle" in u or "himalayas" in u:
            return "aggregator link: open it and follow to the employer's own posting"
        else:
            return "unknown route: verify in a browser"
        req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0"})
        urllib.request.urlopen(req, timeout=20).read()
        return "active (ATS API)"
    except urllib.error.HTTPError as e:
        return "closed (ATS returned %d)" % e.code if e.code in (404, 410) else f"unverified (HTTP {e.code})"
    except Exception as e:
        return f"unverified ({type(e).__name__})"


def cmd_route(a):
    print(route_status(a.url))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest"); p.add_argument("file")
    sub.add_parser("report")
    p = sub.add_parser("check"); p.add_argument("--company", required=True); p.add_argument("--title", default="")
    p = sub.add_parser("route"); p.add_argument("url")
    a = ap.parse_args()
    {"ingest": cmd_ingest, "report": cmd_report, "check": cmd_check, "route": cmd_route}[a.cmd](a)


if __name__ == "__main__":
    main()
