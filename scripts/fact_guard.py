#!/usr/bin/env python3
"""Check a resume or cover letter for claims that the candidate's own records do not back.

Every number (metric, percentage, year), credential word and capitalised name or tool in the
document must appear in memory/master_resume.md or memory/candidate_profile.json. The job posting
backs only the employer's own details, and only in a cover letter's description of the company:
a tool found only in the posting is what an invented claim looks like, so it is reported as such.

Idea adapted from the fact guard in Dossier (github.com/AienTech/dossier); written here for our files.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDS = (ROOT / "memory" / "master_resume.md", ROOT / "memory" / "candidate_profile.json")

NUMBER_WORDS = {"three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "fifty": 50, "hundred": 100}
MONTHS_DAYS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
               "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov",
               "dec", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
# Ordinary capitalised words of a resume or letter, never a claim by themselves.
COMMON = {"i", "i'm", "i've", "i'd", "i'll", "ok", "dear", "hiring", "team", "manager", "sincerely", "regards",
          "experience", "education", "projects", "summary", "skills", "technical", "professional", "certifications",
          "languages", "frameworks", "tools", "cloud", "platforms", "databases", "libraries", "other", "core"}
# Plain English words that only look like names when capitalised in a compound ("Embedding-based").
COMMON_WORDS = {"based", "driven", "aware", "ready", "grade", "level", "scale", "time", "end", "to", "first", "free",
                "native", "powered", "facing", "specific", "oriented", "focused", "led", "wide", "side"}
CREDENTIAL = re.compile(r"\b(certified|certification|certificate|licensed|accredited|chartered|ph\.?d|doctorate)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k|m|b|million|billion|thousand)?\b\+?%?", re.I)
NAME = re.compile(r"[A-Z][\w&'’+#./-]*")
SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def numbers_in(text):
    found = []
    for m in NUMBER.finditer(text):
        value = float(m.group(1).replace(",", "")) * SCALE.get((m.group(2) or "").lower(), 1)
        found.append((m.group(0).strip(), value))
    for m in re.finditer(r"\b([a-z]+)\b", text, re.I):
        if m.group(1).lower() in NUMBER_WORDS:
            found.append((m.group(1), float(NUMBER_WORDS[m.group(1).lower()])))
    return found


def normalise(word):
    return re.sub(r"['’]s$", "", word).rstrip(".,;:'’-/").lower()


def make_sources(parts):
    text = "\n".join(p for p in parts if p).lower()
    words = {normalise(w) for w in re.findall(r"[\w&'’+#./-]+", text)}
    return {"text": text, "words": words, "numbers": {v for _, v in numbers_in(text)}}


# Standard spellings of acronyms that are in the records. Writing one out in full is not a new claim.
ALIASES = {"W&B": "Weights & Biases", "GenAI": "Generative AI", "COO": "Chief Operating Officer",
           "CFO": "Chief Financial Officer", "LLM": "Large Language Model", "LLMs": "Large Language Models",
           "RAG": "Retrieval-Augmented Generation", "NLP": "Natural Language Processing", "NLU": "Natural Language Understanding",
           "NER": "Named Entity Recognition", "MCP": "Model Context Protocol",
           "RLHF": "Reinforcement Learning from Human Feedback", "GNN": "Graph Neural Network", "GNNs": "Graph Neural Networks",
           "API": "Application Programming Interface", "APIs": "Application Programming Interfaces",
           "CI/CD": "Continuous Integration and Continuous Delivery", "AWS": "Amazon Web Services",
           "GCP": "Google Cloud Platform", "PII": "Personally Identifiable Information", "SKU": "Stock Keeping Unit",
           "SKUs": "Stock Keeping Units", "CRM": "Customer Relationship Management", "MLOps": "Machine Learning Operations",
           "ML": "Machine Learning", "AI": "Artificial Intelligence", "UI": "User Interface", "SaaS": "Software as a Service",
           "OAuth": "Open Authorization", "MS": "Master of Science", 
           "SUNY": "State University of New York", "RL": "Reinforcement Learning", "CV": "Computer Vision",
           # the same tool under its full name: "Apache Spark" is the "Spark" in the records (FreeWheel, 2026-12-02)
           "Spark": "Apache Spark", "Kafka": "Apache Kafka", "Airflow": "Apache Airflow"}


def read_records(paths=RECORDS):
    texts = [Path(p).read_text(encoding="utf-8") for p in paths if Path(p).exists()]
    joined = "\n".join(texts)
    spelled = [full for short, full in ALIASES.items() if re.search(rf"(?<![\w]){re.escape(short)}(?![\w])", joined)]
    return texts + (["Standard spellings of acronyms in the records: " + "; ".join(spelled)] if spelled else [])


def sentence_starts(text):
    starts = {0}
    for m in re.finditer(r"(?:[.!?:;]['\"”’)]?\s+|\n)\s*(?:[-*•]\s+)?(?=\S)", text):
        starts.add(m.end())
    return starts


EXPANSION = re.compile(r"((?:[A-Z][\w'’-]*\s+(?:(?:and|of|for|&|to|in)\s+)?){1,6})\(([A-Z][A-Za-z0-9&/+.-]{1,9})")


def expansions(text, sources):
    """Words of spelled-out acronyms ("Model Context Protocol (MCP)") whose acronym the records hold.
    The ATS rules ask for acronyms to be spelled out, so those words are not new claims."""
    ok = set()
    for m in EXPANSION.finditer(text):
        if normalise(m.group(2)) in sources["words"]:
            ok |= {normalise(w) for w in m.group(1).split()}
    return ok


def unbacked(text, sources):
    """What in `text` the sources do not back: {"numbers": [...], "names": [...], "credentials": [...]}."""
    out = {"numbers": [], "names": [], "credentials": []}
    spelled_out = expansions(text, sources)
    for raw, value in numbers_in(text):
        if value not in sources["numbers"] and raw not in out["numbers"]:
            # "5+" and "over 18 million" may round a bigger recorded figure down, never up
            if not any(value <= v <= value * 1.1 for v in sources["numbers"]):
                out["numbers"].append(raw)
    starts = sentence_starts(text)
    for m in NAME.finditer(text):
        word = normalise(m.group(0))
        acronym = sum(c.isupper() for c in m.group(0)) >= 2
        if (m.start() in starts and not acronym) or len(word) < 2 or word in COMMON or word in MONTHS_DAYS \
                or word in spelled_out:
            continue
        pieces = [p for p in re.split(r"[/-]", word) if p]
        known = lambda w: w in sources["words"] or w + "s" in sources["words"] or w.rstrip("s") in sources["words"] \
            or w in COMMON_WORDS
        if word in sources["words"] or word in sources["text"] or all(known(p) for p in pieces):
            continue
        if m.group(0).rstrip(".,;:") not in out["names"]:
            out["names"].append(m.group(0).rstrip(".,;:"))
    for m in CREDENTIAL.finditer(text):
        if m.group(1).lower() not in sources["text"] and m.group(1) not in out["credentials"]:
            out["credentials"].append(m.group(1))
    return out


def document_text(data):
    """The claims in a document: everything the candidate states, not the file's own labels."""
    if data.get("type") == "cover_letter":
        return "\n".join(data.get("paragraphs", []))
    parts = []
    for s in data.get("sections", []):
        parts.append(s.get("text", ""))
        parts += s.get("items", [])
        parts += [ln.get("text", "") for ln in s.get("lines", [])]
        for e in s.get("entries", []):
            parts += [e.get("title", ""), e.get("org", ""), e.get("subtitle", ""), e.get("details", "")]
            parts += e.get("bullets", [])
    return "\n".join(p for p in parts if p)


def check(data, posting="", company="", role="", records=None):
    """Problems for the builder. `posting` backs only a cover letter's words about the company."""
    records = read_records() if records is None else records
    own = records + [company, role, data.get("output_basename", "").replace("_", " ")]
    if data.get("type") == "cover_letter":
        own.append(posting)
    found = unbacked(document_text(data), make_sources(own))
    problems = []
    own_text = "\n".join(records).lower()
    skills = [x.strip() for sec in data.get("sections", []) for ln in sec.get("lines", [])
              for x in re.split(r"[,;](?![^()]*\))", ln.get("text", "")) if x.strip()]

    def backed(item):
        acr = re.search(r"\(([^)]+)\)", item)
        if acr and all(re.sub(r"[^a-z0-9+#./ -]", "", w.lower()).strip() in own_text
                       for w in re.split(r"[,:;]", acr.group(1)) if w.strip()):
            return True     # "Amazon Web Services (AWS: S3)": what is in brackets is on record
        words = [w for part in re.findall(r"[\w+#.]+(?:-[\w+#.]+)*", re.sub(r"\([^)]*\)", "", item).lower())
                 for w in [part, *part.split("-")]]
        ok = lambda w: w in own_text or w.rstrip("s") in own_text or w + "s" in own_text or w in COMMON_WORDS
        # a hyphenated term counts when it is there as written, or when each of its parts is
        return item.lower() in own_text or all(ok(w) or ("-" in w and all(ok(x) for x in w.split("-")))
                                               for w in words if "-" in w or not any("-" in v and w in v.split("-") for v in words))
    missing = [x for x in skills if not backed(x)]
    if missing:
        problems.append(f"fact check: skills not in the master resume or profile: {', '.join(missing)}")
    labels = (("numbers", "numbers or metrics"), ("names", "names, tools or skills"), ("credentials", "credentials"))
    for key, label in labels:
        if found[key]:
            problems.append(f"fact check: {label} not in the master resume or profile: {', '.join(found[key])}. "
                            "Remove them, or use the real fact from memory/master_resume.md")
    return problems


if __name__ == "__main__":
    doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    jd = Path(sys.argv[2]).read_text(encoding="utf-8") if len(sys.argv) > 2 else ""
    result = check(doc, jd)
    print("\n".join(result) or "fact check: every claim is backed")
    sys.exit(1 if result else 0)
