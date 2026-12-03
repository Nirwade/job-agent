#!/usr/bin/env python3
"""How well a posting's actual work matches the candidate's background, from code only (no Claude call).

Titles are not judged: a Senior AI Engineer or Research Engineer job can be a strong match, and a plain
"Data Scientist" job can be a poor one. What counts is the posting's responsibilities and requirements:
  - strengths: how much of the core work is what the master resume really shows (LLM/RAG/agents, NLP and
    conversational AI, forecasting, recommendation/GNN, MLOps and deployment, Python ML);
  - gaps: fields that are the core of the job but nowhere in the master resume (computer vision, robotics,
    quant trading, experimentation/causal statistics, analytics engineering, IT operations, front-end web,
    GPU/distributed-training infrastructure, credit risk, ...); one passing mention is not a gap;
  - level: years required (more than 6 rules a job out elsewhere), and an entry-level posting for 6+ years.
The score estimates the R1 audit's match score (out of 100); R1 still runs and stops anything below 60.

    job_match.py --file jd.txt [--title "..."]     score one posting, with the reasons
    job_match.py --calibrate labelled.json          compare with past R1 scores
"""
import argparse
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_CODE_MATCH = 30    # below this the posting's work clearly is not the candidate's (past R1 scores: no strong job was lower)

# Each strength: phrases that show the work. Counted only when the master resume shows the same strength.
STRENGTHS = {
    "LLM, RAG and agents": r"\bllms?\b|large language model|\brag\b|retrieval[- ]augmented|\bagents?\b|agentic|"
                           r"langchain|langgraph|llamaindex|prompt engineering|generative ai|\bgen ?ai\b|"
                           r"vector (database|store|search)|embeddings?|fine[- ]tun",
    "NLP and conversational AI": r"\bnlp\b|natural language|conversational|chatbots?|dialog(ue)? systems?|"
                                 r"text classification|virtual assistant",
    "forecasting and time series": r"forecast|time[- ]series|demand planning|inventory",
    "recommendation and ranking": r"recommend|personali[sz]|ranking|graph neural|\bgnns?\b|retrieval",
    "MLOps and model deployment": r"mlops|model deployment|deploy(ing|ed)? (ml|machine learning|models?)|"
                                  r"model monitoring|ml pipelines?|mlflow|sagemaker|feature store|"
                                  r"production (ml|machine learning|models?)|model serving|drift",
    "applied machine learning": r"machine learning|\bml\b|deep learning|pytorch|scikit|tensorflow|xgboost|"
                                r"lightgbm|predictive model|model(ing)? development|train(ing)? models?",
    "Python and data": r"\bpython\b|\bsql\b|pandas|data pipelines?|\betl\b",
    "data analysis and predictive modeling": r"data analysis|predictive (analytics|model)|statistical model|"
                                             r"actionable insights|data[- ]driven|metrics|large datasets|"
                                             r"exploratory|feature engineering",
    "cloud and APIs": r"\baws\b|\bazure\b|\bgcp\b|docker|kubernetes|fastapi|rest(ful)? apis?|microservices",
}
# Each gap: a field that, when it is the core of the job, the master resume cannot support.
GAPS = {
    "computer vision / perception": r"computer vision|perception|object detection|segmentation|image (models?|"
                                    r"processing|recognition)|video (models?|understanding)|lidar|point clouds?|"
                                    r"\bslam\b|sensor fusion|multispectral|\bocr\b",
    "robotics / embedded": r"robot|\bros2?\b|motion planning|manipulation|embedded|firmware|\bfpga\b|"
                           r"autonomous (vehicles?|driving)|controls? engineer|hardware[- ]in[- ]the[- ]loop",
    "quant / trading": r"\bquant|trading|backtest|alpha (research|signals?)|portfolio|equities|hedge fund|"
                       r"market data|securities",
    "experimentation and causal statistics": r"a/b test|experimentation|experiment design|causal inference|"
                                             r"hypothesis test|bayesian|econometric|uplift|quasi[- ]experiment|"
                                             r"statistical inference",
    "analytics engineering / BI": r"\bdbt\b|snowflake|looker|tableau|power bi|analytics engineering|"
                                  r"data warehouse|go[- ]to[- ]market|\bgtm\b|marketing analytics|dashboards",
    "IT operations / sysadmin": r"\bmsp\b|sysadmin|system administrat|powershell|intune|active directory|"
                                r"\brmm\b|help ?desk|\bitil\b|endpoint management|ninjaone|connectwise",
    "front-end / full-stack web": r"\breact\b|typescript|front[- ]end|frontend|full[- ]stack|\bcss\b|"
                                  r"next\.js|vue|angular|ui components?",
    "GPU and distributed-training infrastructure": r"\bcuda\b|distributed training|\bfsdp\b|deepspeed|"
                                                   r"gpu clusters?|kernels?|triton|\bnccl\b|\bhpc\b|"
                                                   r"training infrastructure|inference optimi|ml infrastructure|"
                                                   r"machine learning infrastructure",
    "credit risk / lending": r"credit risk|underwriting|lending|loan|fraud models?|risk models?",
    "security research": r"red team|penetration test|adversarial attacks?|vulnerabilit|exploit|threat model",
    "product management": r"product management|product managers?\b|as a pm\b|\bpms?\b|product roadmaps?|"
                          r"roadmap ownership|product strategy|product discovery",
    "healthcare / bio": r"clinical|genomic|bioinformatic|biolog|drug discovery|ehr\b|medical imaging",
}
REQ_HEAD = re.compile(r"^\s*(?:#+\s*)?(what you('|’)ll (bring|need)|requirements?|qualifications?|minimum|basic|required|"
                      r"must[- ]haves?|who you are|about you|you have|what we('|’)re looking for|skills|experience)\b",
                      re.I)
DUTY_HEAD = re.compile(r"^\s*(?:#+\s*)?(responsibilities|what you('|’)ll do|(about )?the (role|position|opportunity|team)|"
                       r"in this role|your impact|you will|day to day|key duties|what you will do|job duties|"
                       r"role overview|position summary|job description|overview)\b", re.I)
NICE_HEAD = re.compile(r"^\s*(?:#+\s*)?(nice[- ]to[- ]haves?|preferred|bonus|plus|desired|it('|’)s a plus)\b", re.I)
OTHER_HEAD = re.compile(r"^\s*(?:#+\s*)?(benefits|perks|about (us|the company|[a-z0-9.&' -]{2,30}$)|compensation|salary|"
                        r"equal opportunity|why join|our (values|mission)|who we are|life at)\b", re.I)


@lru_cache(maxsize=1)
def master_text():
    return (ROOT / "memory" / "master_resume.md").read_text(encoding="utf-8").lower()


def sections(jd):
    """The posting split into the core (duties + requirements) and the rest (nice-to-haves, company text)."""
    core, rest, mode = [], [], "core"
    for line in jd.splitlines():
        short = len(line.strip()) < 70
        if short and (REQ_HEAD.search(line) or DUTY_HEAD.search(line)):
            mode = "core"
        elif short and (NICE_HEAD.search(line) or OTHER_HEAD.search(line)):
            mode = "rest"
        (core if mode == "core" else rest).append(line)
    core_text = "\n".join(core)
    # no headings found (one block of text): treat it all as core
    return (core_text if len(core_text.split()) > 60 else jd).lower(), "\n".join(rest).lower()


def years_asked(jd):
    yrs = [int(m.group(1)) for m in re.finditer(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?years?", jd.lower())]
    yrs = [y for y in yrs if 0 < y < 20]
    return min(yrs) if yrs else None


def score(jd, title=""):
    """(estimated R1 match score 0-100, reasons)."""
    core, _ = sections(jd)
    words = max(len(core.split()), 1)
    mine = master_text()
    reasons = []
    strong = []
    for name, pat in STRENGTHS.items():
        hits = len(re.findall(pat, core))
        if hits and re.search(pat, mine):
            strong.append((name, hits))
    # strength depth: distinct strengths, plus how much of the core text they fill
    density = sum(h for _, h in strong) / words * 100
    s = 30 + 5 * len(strong) + min(20, 4 * density)
    gaps, gap_pen = [], 0.0
    strength_lines = sum(1 for ln in core.splitlines() if any(re.search(p, ln) for p in STRENGTHS.values()))
    lines = core.splitlines()
    for name, pat in GAPS.items():
        # only words the master resume does not show; a gap must run through the work (2+ lines), not one mention
        found = {m.group(0) for m in re.finditer(pat, core)}
        found = {w for w in found if not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", mine)}
        if not found:
            continue
        glines = sum(1 for ln in lines if any(w in ln for w in found))
        in_title = any(w in title.lower() for w in found) or bool(re.search(pat, title.lower()))
        if glines >= 2 or in_title:
            share = glines / (glines + strength_lines + 1)
            gap_pen += 45 * share + (8 if in_title else 0)
            gaps.append((name, sorted(found)[:4]))
    s -= min(gap_pen, 45)
    # required years: in a field the master resume shows, or in one it does not
    for m in re.finditer(r"[^.\n]*\b\d{1,2}\s*\+?\s*(?:-\s*\d+\s*)?years?[^.\n]*", core):
        line = m.group(0)
        missing = [g for g, pat in GAPS.items() if re.search(pat, line)
                   and not all(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", mine) for w in {x.group(0) for x in re.finditer(pat, line)})]
        if missing:
            s -= 12
            reasons.append(f"required years in {', '.join(missing)}: {line.strip()[:90]}")
        elif re.search(r"machine learning|\bml\b|\bai\b|llms?|software engineering|data science|nlp", line):
            s += 3
    y = years_asked(jd)
    if y is not None and y <= 2 and re.search(r"entry[- ]level|new grad|junior|0-2 years", jd.lower()):
        s -= 4
        reasons.append("entry-level posting for 6+ years of experience")
    if strong:
        reasons.append("strengths: " + ", ".join(f"{n} ({h})" for n, h in sorted(strong, key=lambda x: -x[1])))
    for g, f in gaps:
        reasons.append(f"gap: {g} ({', '.join(f)})")
    return max(0, min(100, round(s))), reasons


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file")
    ap.add_argument("--title", default="")
    ap.add_argument("--calibrate")
    a = ap.parse_args()
    if a.calibrate:
        rows = json.loads(Path(a.calibrate).read_text())
        out = []
        for k, v in rows.items():
            sc, why = score(v["jd"], v["title"])
            out.append((v["r1"], sc, k, why))
        hit = sum((r >= 60) == (sc >= 60) for r, sc, _, _ in out)
        for r, sc, k, why in sorted(out):
            print(f"R1 {r:5.1f}  code {sc:3}  {'ok ' if (r >= 60) == (sc >= 60) else 'MISS'}  {k[:55]}")
            for w in why:
                print("        " + w[:150])
        print(f"\n{hit}/{len(out)} on the right side of 60")
        return
    jd = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
    sc, why = score(jd, a.title)
    print(sc)
    print("\n".join(why))


if __name__ == "__main__":
    main()
