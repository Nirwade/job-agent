"""Who the documents are for, and the format they follow. Nothing personal is written in the code.

    memory/contact.json          name, location, phone, email, links          (private; example: contact.example.json)
    memory/document_format.json  resume and cover-letter format rules          (public; edit to use your own format)
    memory/master_resume.md      the roles every resume must keep              (private; example: master_resume.example.md)
    memory/search.json           where to look: home area, nearby, region, remote preference  (public; edit it)
"""
import json
import re
from pathlib import Path

MEM = Path(__file__).resolve().parent.parent / "memory"

FORMAT_DEFAULTS = {
    "resume": {"bullets_min": 3, "bullets_max": 6, "pages_min": 2, "pages_max": 3, "summary_lines": "3 to 5"},
    "cover_letter": {"max_words": 300, "opening": "Hi, I am applying for the ",
                     "closing": "Sincerely, {name}"},
}


def contact():
    """memory/contact.json (private), else the public example file."""
    for f in (MEM / "contact.json", MEM / "contact.example.json"):
        if f.exists():
            c = json.loads(f.read_text(encoding="utf-8"))
            c["links"] = [tuple(x) for x in c.get("links", [])]
            return c
    return {"name": "Your Name", "location": "", "phone": "", "email": "", "links": []}


def name():
    return contact().get("name") or "Your Name"


def file_name():
    """The name as it starts every output file: "Jane Doe" -> "Jane_Doe"."""
    return re.sub(r"[^A-Za-z0-9]+", "_", name()).strip("_") or "Candidate"


def doc_format():
    """memory/document_format.json over the defaults, one level deep."""
    out = {k: dict(v) for k, v in FORMAT_DEFAULTS.items()}
    f = MEM / "document_format.json"
    if f.exists():
        for k, v in json.loads(f.read_text(encoding="utf-8")).items():
            if isinstance(v, dict) and k in out:
                out[k].update(v)
    return out


def master_roles(path=None):
    """The roles in the master resume's Experience section: [(title, organisation)], in the order written."""
    f = path or MEM / "master_resume.md"
    if not f.exists():
        return []
    roles, in_exp, title = [], False, None
    for line in f.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_exp = line[3:].strip().lower().startswith("experience")
        elif in_exp and line.startswith("### "):
            title = line[4:].partition("|")[0].strip()
            roles.append([title, ""])
        elif in_exp and title and line.strip() and not line.startswith("- ") and not roles[-1][1]:
            roles[-1][1] = line.split("|")[0].strip()
    return [tuple(r) for r in roles]


SEARCH_DEFAULTS = {
    "country": "United States",
    "home": {"label": "", "linkedin_location": "", "radius_miles": 50, "places": [], "keep_all_levels": True},
    "nearby": {"label": "", "places": []},
    "region": {"label": "", "linkedin_location": "", "places": []},
    "major_markets": [],
    "remote": {"include": True, "remote_only": False},
    "university_board": {"name": "", "search_url": ""},
}


def search_config():
    """memory/search.json over the defaults. Places in [brackets] are unfilled placeholders and are ignored."""
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in SEARCH_DEFAULTS.items()}
    f = MEM / "search.json"
    if f.exists():
        for k, v in json.loads(f.read_text(encoding="utf-8")).items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update(v)
            else:
                out[k] = v
    for k, v in out.items():
        if isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, str) and vv.startswith("["):
                    v[kk] = ""
                if isinstance(vv, list):
                    v[kk] = [x for x in vv if not str(x).startswith("[")]
    out["major_markets"] = [x for x in out.get("major_markets", []) if not str(x).startswith("[")]
    import os
    where = os.environ.get("JOB_SEARCH_LOCATION", "").strip()      # one-off override, e.g. for the demo
    if where:
        city = where.split(",")[0].strip()
        out["home"].update(label=where, linkedin_location=where, places=[city])
    if os.environ.get("JOB_SEARCH_REMOTE_ONLY") == "1":
        out["remote"]["remote_only"] = True
    return out


def places_regex(places):
    """A pattern matching any of the places, or one that never matches when there are none."""
    places = [p.strip() for p in places if p.strip()]
    if not places:
        return re.compile(r"(?!x)x")
    return re.compile(r"\b(" + "|".join(re.escape(p) for p in places) + r")\b", re.I)
