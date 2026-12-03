#!/usr/bin/env python3
"""Build a resume or cover letter as matching DOCX (editable) and PDF (ATS, via LaTeX).

Both files are rendered from the same JSON, so the wording is identical. Usage:

    python scripts/build_application_docs.py <content.json> --out <folder>

Writes <basename>.docx, <basename>.tex and <basename>.pdf into <folder> and prints a JSON
report (page count, embedded fonts, link and em-dash checks). Exit code 1 if a check fails.

JSON for a resume:
{
  "type": "resume",
  "output_basename": "Your_Name_Resume_Company_Role",
  "sections": [
    {"heading": "Professional Summary", "text": "..."},
    {"heading": "Experience", "entries": [
        {"title": "...", "dates": "Jan 2018 - Sep 2022", "org": "...", "location": "...",
         "bullets": ["...", "..."]}]},
    {"heading": "Projects", "entries": [
        {"title": "...", "dates": "2025 - Present", "subtitle": "Tech | stack", "bullets": ["..."]}]},
    {"heading": "Education", "entries": [
        {"title": "...", "dates": "...", "org": "...", "location": "...", "details": "..."}]},
    {"heading": "Certifications", "items": ["..."]},
    {"heading": "Technical Skills", "lines": [{"label": "Languages", "text": "Python, SQL"}]}
  ]
}

JSON for a cover letter:
{
  "type": "cover_letter",
  "output_basename": "Your_Name_Cover_Letter_Company_Role",
  "date": "October 14, 2026",
  "recipient": ["Hiring Team", "Company", "City, State"],
  "salutation": "Dear Hiring Team,",
  "paragraphs": ["...", "..."],
  "closing": "Sincerely,",
  "signature": "Your Name"
}

The contact block is fixed (humanscope Section 8) and does not need to be in the JSON.
Requires python-docx (pip install python-docx) and pdflatex.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fact_guard  # noqa: E402

import user_profile  # noqa: E402

CONTACT = user_profile.contact()
FORMAT = user_profile.doc_format()

EM_DASH = "\u2014"


HIDDEN_CHARS = re.compile(
    "[­؜᠎​-‏  ‪-‮⁠-⁤⁦-⁩︀-️﻿"
    "\U000e0000-\U000e007f]")
SPACE_LIKE = re.compile("[  -   　]")


def clean_content(obj, counter):
    """Remove invisible Unicode (zero-width, bidi controls, soft hyphens, tag characters, BOMs)
    and turn odd space characters into normal spaces, everywhere in the content. This is the local
    replacement for the remove-ai-marks text step, so it always runs and needs no service."""
    if isinstance(obj, str):
        new, n1 = HIDDEN_CHARS.subn("", obj)
        new, n2 = SPACE_LIKE.subn(" ", new)
        counter["hidden_removed"] += n1
        counter["spaces_normalized"] += n2
        return new
    if isinstance(obj, list):
        return [clean_content(x, counter) for x in obj]
    if isinstance(obj, dict):
        return {k: clean_content(v, counter) for k, v in obj.items()}
    return obj


def find_pdflatex():
    for candidate in ("pdflatex", "/Library/TeX/texbin/pdflatex", "/usr/bin/pdflatex"):
        path = shutil.which(candidate) or (candidate if os.path.exists(candidate) else None)
        if path:
            return path
    return None


# ---------------------------------------------------------------- LaTeX

def tex_escape(text):
    repl = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
        "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
        "\u2013": "--", "\u2019": "'", "\u2018": "`", "\u201c": "``", "\u201d": "''",
    }
    return "".join(repl.get(ch, ch) for ch in text)


TEX_PREAMBLE = r"""\documentclass[10pt]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{helvet}
\renewcommand{\familydefault}{\sfdefault}
\usepackage[margin=0.6in]{geometry}
\usepackage[hidelinks]{hyperref}
\hypersetup{pdfauthor={NAME},pdfcreator={},pdfproducer={},pdfsubject={},pdfkeywords={}}
\pdfinfoomitdate=1
\pdftrailerid{}
\usepackage{enumitem}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0pt}
\pagestyle{empty}
\newcommand{\resumesection}[1]{\par\vspace{8pt}\noindent{\large\bfseries #1}\par\vspace{1pt}\noindent\rule{\linewidth}{0.4pt}\par\vspace{3pt}}
"""
TEX_PREAMBLE = TEX_PREAMBLE.replace("pdfauthor={NAME}", "pdfauthor={" + CONTACT["name"] + "}")


def tex_contact():
    c = CONTACT
    parts = [tex_escape(c["location"]), tex_escape(c["phone"]),
             r"\href{mailto:%s}{%s}" % (c["email"], tex_escape(c["email"]))]
    parts += [r"\href{%s}{%s}" % (url, label) for label, url in c["links"]]
    return ("\\begin{center}\n{\\LARGE\\bfseries %s}\\par\\vspace{3pt}\n%s\n\\end{center}\n"
            % (tex_escape(c["name"]), r" \textbar\ ".join(parts)))


def tex_bullets(bullets):
    if not bullets:
        return ""
    items = "\n".join(r"  \item " + tex_escape(b) for b in bullets)
    return ("\\begin{itemize}[leftmargin=14pt, itemsep=1pt, topsep=2pt, parsep=0pt]\n%s\n\\end{itemize}\n"
            % items)


def tex_resume(data):
    out = [TEX_PREAMBLE, "\\begin{document}\n", tex_contact()]
    for sec in data["sections"]:
        out.append("\\resumesection{%s}\n" % tex_escape(sec["heading"]))
        if "text" in sec:
            out.append(tex_escape(sec["text"]) + "\\par\n")
        for e in sec.get("entries", []):
            out.append("\\noindent\\textbf{%s}\\hfill\\textit{%s}\\par\n"
                       % (tex_escape(e["title"]), tex_escape(e.get("dates", ""))))
            org = e.get("org") or e.get("subtitle")
            if org or e.get("location"):
                out.append("\\noindent\\textit{%s}\\hfill %s\\par\n"
                           % (tex_escape(org or ""), tex_escape(e.get("location", ""))))
            if e.get("details"):
                out.append("\\noindent %s\\par\n" % tex_escape(e["details"]))
            out.append(tex_bullets(e.get("bullets", [])))
            out.append("\\vspace{4pt}\n")
        if sec.get("items"):
            out.append(tex_bullets(sec["items"]))
        for line in sec.get("lines", []):
            out.append("\\noindent\\textbf{%s:} %s\\par\\vspace{1pt}\n"
                       % (tex_escape(line["label"]), tex_escape(line["text"])))
    out.append("\\end{document}\n")
    return "".join(out)


def tex_cover(data):
    out = [TEX_PREAMBLE.replace("margin=0.6in", "margin=0.9in"), "\\setlength{\\parskip}{10pt}\n",
           "\\begin{document}\n", tex_contact().replace("\\begin{center}", "\\begin{center}\\vspace*{-6pt}")]
    if data.get("date"):
        out.append(tex_escape(data["date"]) + "\\par\n")
    if data.get("recipient"):
        out.append("\\\\\n".join(tex_escape(r) for r in data["recipient"]) + "\\par\n")
    if data.get("salutation", "Dear Hiring Team,"):
        out.append(tex_escape(data.get("salutation", "Dear Hiring Team,")) + "\\par\n")
    for p in data["paragraphs"]:
        out.append(tex_escape(p) + "\\par\n")
    sign = data.get("signature", CONTACT["name"])
    out.append(tex_escape(data.get("closing", "Sincerely,")) + ("\\\\\n" + tex_escape(sign) if sign else "") + "\\par\n")
    out.append("\\end{document}\n")
    return "".join(out)


def build_pdf(tex_source, out_dir, base):
    tex_path = out_dir / (base + ".tex")
    tex_path.write_text(tex_source, encoding="utf-8")
    pdflatex = find_pdflatex()
    if not pdflatex:
        return None, "pdflatex not found"
    for _ in range(2):
        proc = subprocess.run([pdflatex, "-interaction=nonstopmode", "-halt-on-error", tex_path.name],
                              cwd=out_dir, capture_output=True, text=True)
    for ext in (".aux", ".log", ".out"):
        (out_dir / (base + ext)).unlink(missing_ok=True)
    pdf = out_dir / (base + ".pdf")
    if proc.returncode != 0 or not pdf.exists():
        return None, "pdflatex failed: " + proc.stdout[-600:]
    return pdf, None


# ---------------------------------------------------------------- DOCX

def build_docx(data, out_dir, base):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    is_cover = data["type"] == "cover_letter"
    doc = Document()
    margin = Inches(0.9 if is_cover else 0.6)
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = margin
    text_width = doc.sections[0].page_width - 2 * margin

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
    normal.font.size = Pt(10 if not is_cover else 11)
    normal.font.color.rgb = RGBColor(0, 0, 0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.space_before = Pt(0)

    def para(space_after=0, align=None):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(space_after)
        if align:
            p.alignment = align
        return p

    def run(p, text, bold=False, italic=False, size=None):
        r = p.add_run(text)
        r.bold, r.italic = bold, italic
        r.font.color.rgb = RGBColor(0, 0, 0)
        if size:
            r.font.size = Pt(size)
        return r

    def hyperlink(p, url, text):
        rel = p.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                               is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), rel)
        r = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "000000")
        rpr.append(color)
        r.append(rpr)
        t = OxmlElement("w:t")
        t.text = text
        r.append(t)
        h.append(r)
        p._p.append(h)

    def right_tab(p):
        p.paragraph_format.tab_stops.add_tab_stop(text_width - Pt(1), WD_TAB_ALIGNMENT.RIGHT)

    def bottom_border(p):
        ppr = p._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "4"), ("w:space", "1"), ("w:color", "000000")):
            bottom.set(qn(k), v)
        bdr.append(bottom)
        ppr.append(bdr)

    # Contact block, in the body (not a header)
    c = CONTACT
    p = para(2, WD_ALIGN_PARAGRAPH.CENTER)
    run(p, c["name"], bold=True, size=16)
    p = para(6 if not is_cover else 14, WD_ALIGN_PARAGRAPH.CENTER)
    run(p, f'{c["location"]} | {c["phone"]} | ')
    hyperlink(p, "mailto:" + c["email"], c["email"])
    for label, url in c["links"]:
        run(p, " | ")
        hyperlink(p, url, label)

    if is_cover:
        if data.get("date"):
            run(para(10), data["date"])
        if data.get("recipient"):
            p = para(10)
            for i, r_ in enumerate(data["recipient"]):
                run(p, r_)
                if i < len(data["recipient"]) - 1:
                    p.add_run().add_break()
        if data.get("salutation", "Dear Hiring Team,"):   # the default format has none: it opens with "Hi,"
            run(para(10), data.get("salutation", "Dear Hiring Team,"))
        for text in data["paragraphs"]:
            run(para(10), text)
        p = para(0)
        run(p, data.get("closing", "Sincerely,"))
        if data.get("signature", c["name"]):
            p.add_run().add_break()
            run(p, data.get("signature", c["name"]))
    else:
        for sec in data["sections"]:
            p = para(3)
            p.paragraph_format.space_before = Pt(8)
            run(p, sec["heading"], bold=True, size=12)
            bottom_border(p)
            if "text" in sec:
                run(para(2), sec["text"])
            for e in sec.get("entries", []):
                p = para(0)
                right_tab(p)
                run(p, e["title"], bold=True)
                run(p, "\t" + e.get("dates", ""), italic=True)
                org = e.get("org") or e.get("subtitle")
                if org or e.get("location"):
                    p = para(1)
                    right_tab(p)
                    run(p, org or "", italic=True)
                    run(p, "\t" + e.get("location", ""))
                if e.get("details"):
                    run(para(1), e["details"])
                for b in e.get("bullets", []):
                    bp = doc.add_paragraph(style="List Bullet")
                    bp.paragraph_format.space_after = Pt(1)
                    run(bp, b)
                para(3)
            for item in sec.get("items", []):
                bp = doc.add_paragraph(style="List Bullet")
                run(bp, item)
            for line in sec.get("lines", []):
                p = para(1)
                run(p, line["label"] + ": ", bold=True)
                run(p, line["text"])

    path = out_dir / (base + ".docx")
    cp = doc.core_properties
    cp.author = cp.last_modified_by = CONTACT["name"]
    cp.title = "Resume" if not is_cover else "Cover Letter"
    cp.comments = cp.keywords = cp.subject = cp.category = ""
    cp.revision = 1
    doc.save(path)
    return path


# ---------------------------------------------------------------- checks

FUTURE_GRAD = re.compile(
    r"(i(?:'|\u2019)?ll (?:complete|finish|graduate|earn)|i will (?:complete|finish|graduate|earn)|"
    r"will be graduating|graduating (?:in|this|from)|expected (?:graduation|to graduate)|expected (?:may|dec)\w* 20\d\d|"
    r"currently pursuing|i(?:'|\u2019)?m pursuing|i am pursuing|pursuing (?:a|an|my) (?:ms|m\.s\.|master)|"
    r"(?:finishing|completing) my (?:ms|m\.s\.|master|degree)|degree in progress|anticipated graduation)", re.I)


def check_tense(data):
    """The degree is finished; refuse wording that makes it sound unfinished."""
    m = FUTURE_GRAD.search(all_text(data))
    if m:
        return [f"future/in-progress wording about the degree ('{m.group(0)}'): the degree is finished, "
                "so write it in the past tense"]
    return []


REVIEW_STEPS = str(Path(__file__).resolve().parent.parent / "memory" / "document_review_steps.md")
BUZZWORDS = re.compile(
    r"\b(thrilled|passionate|passion for|synergy|synergies|hit the ground running|testament to|dynamic|delve|"
    r"leverag(e|ed|es|ing)|cutting[- ]edge|seamless(ly)?|robust|game[- ]changer|go-getter|results[- ]driven|"
    r"highly motivated|proven track record|spearhead(ed|ing|s)?)\b", re.I)  # includes the writing sample's Avoid list
CLICHE_OPENING = re.compile(
    r"^\s*(i am|i'm)\s+(writing to express|excited to apply|writing to apply|writing in regard|"
    r"pleased to apply|eager to apply|interested in)", re.I)


def check_pipeline(data, out_dir):
    """The document must have come through doc_agent.py, every prompt in order, and the fact check must pass."""
    prog_path = Path(out_dir) / "doc_steps.json"
    if not prog_path.exists():
        return ["NOT THROUGH THE DOCUMENT AGENT: use scripts/doc_agent.py so every prompt runs in order"]
    prog = json.loads(prog_path.read_text(encoding="utf-8"))
    order = ["R1", "R2", "R3", "R4"] if data["type"] == "resume" else ["C1", "C2", "C3", "C4"]
    saved = [s for s in prog["steps"] if s in order]
    if saved != order:
        return [f"prompts are not complete and in order: have {saved}, need {order}"]
    jd = Path(out_dir) / "job_description.txt"
    posting = jd.read_text(encoding="utf-8") if jd.exists() else ""
    return fact_guard.check(data, posting, prog.get("company", ""), prog.get("role", ""))


def check_review(data):
    """the candidate's six review prompts (memory/document_review_steps.md) must have been run."""
    problems = []
    rv = data.get("review")
    if data["type"] == "resume":
        need = {"match_score_before": (int, float), "missing_keywords": list, "red_flags": list,
                "match_score_after": (int, float)}
    else:
        need = {"company_problems": list, "proof_achievements": list, "buzzword_scan_done": bool}
    if not isinstance(rv, dict):
        return [f"missing the 'review' block: run the review steps in {REVIEW_STEPS} first"]
    for k, typ in need.items():
        if not isinstance(rv.get(k), typ):
            problems.append(f"review block is missing '{k}' (see {REVIEW_STEPS})")
    if data["type"] == "resume":
        if isinstance(rv.get("missing_keywords"), list) and len(rv["missing_keywords"]) < 5:
            problems.append("review: list the top five missing keywords (step R1)")
        if isinstance(rv.get("red_flags"), list) and len(rv["red_flags"]) < 3:
            problems.append("review: list the three red flags (step R1)")
    else:
        if isinstance(rv.get("company_problems"), list) and len(rv["company_problems"]) < 2:
            problems.append("review: name the top 2 company problems (step C1)")
        if isinstance(rv.get("proof_achievements"), list) and len(rv["proof_achievements"]) < 2:
            problems.append("review: name the 2 proof achievements (step C1)")
        paras = data.get("paragraphs", [])
        words = sum(len(x.split()) for x in paras)
        if len(paras) != 3:
            problems.append(f"cover letter has {len(paras)} paragraphs; step C2 needs exactly 3")
        if words > FORMAT["cover_letter"]["max_words"]:
            problems.append(f"cover letter body is {words} words; step C2 needs under {FORMAT['cover_letter']['max_words']}")
        if paras and CLICHE_OPENING.search(paras[0]):
            problems.append("cover letter opens with a cliche; step C2 needs a direct hook")
    content = json.dumps({k: v for k, v in data.items() if k != "review"}, ensure_ascii=False)
    hits = sorted({m.group(0).lower() for m in BUZZWORDS.finditer(content)})
    if hits:
        problems.append(f"buzzwords found ({', '.join(hits)}): run step C3 and rewrite")
    return problems


def required_roles():
    """Every role in the master resume's Experience section: role -> words that identify it in a title or organisation."""
    return {f"{t} ({o})" if o else t: tuple(x.lower() for x in (t, o) if x) for t, o in user_profile.master_roles()}


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def start_key(dates):
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", dates or "")
    return (int(m.group(2)), MONTHS.get(m.group(1).lower(), 0)) if m else (0, 0)


def validate_resume(data):
    """Every role from the master resume, with at least the configured number of bullets, newest first."""
    problems = []
    exp = next((s for s in data.get("sections", []) if s.get("heading", "").lower().startswith(
        ("experience", "work experience", "professional experience"))), None)
    if not exp:
        return ["resume has no Experience section"]
    entries = exp.get("entries", [])
    least = FORMAT["resume"]["bullets_min"]
    for role, keys in required_roles().items():
        match = [e for e in entries if any(k in (e.get("title", "") + " " + e.get("org", "")).lower() for k in keys)]
        if not match:
            problems.append(f"role missing from Experience: {role}")
        elif len(match[0].get("bullets", [])) < least:
            problems.append(f"{role} has {len(match[0].get('bullets', []))} bullets; at least {least} required")
    starts = [start_key(e.get("dates")) for e in entries]
    if starts != sorted(starts, reverse=True):
        problems.append("Experience is not in reverse-chronological order (newest first)")
    return problems



def all_text(data):
    return json.dumps(data, ensure_ascii=False)


def tool(name):
    """A PDF tool, also where Homebrew puts it, which scheduled jobs do not search by default."""
    for folder in ("", "/opt/homebrew/bin/", "/usr/local/bin/", "/Library/TeX/texbin/"):
        path = shutil.which(name) if not folder else (folder + name if os.path.exists(folder + name) else None)
        if path:
            return path
    return name


def pdf_checks(pdf):
    report = {}
    try:
        info = subprocess.run([tool("pdfinfo"), str(pdf)], capture_output=True, text=True).stdout
        m = re.search(r"Pages:\s+(\d+)", info)
        report["pages"] = int(m.group(1)) if m else None
    except FileNotFoundError:
        report["pages"] = None
    try:
        fonts = subprocess.run([tool("pdffonts"), str(pdf)], capture_output=True, text=True).stdout.splitlines()[2:]
        report["fonts_all_embedded"] = all(" yes " in f for f in fonts) if fonts else None
    except FileNotFoundError:
        report["fonts_all_embedded"] = None
    try:
        text = subprocess.run([tool("pdftotext"), str(pdf), "-"], capture_output=True, text=True).stdout
        report["text_extracts"] = len(text) > 200
    except FileNotFoundError:
        report["text_extracts"] = None
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("content_json")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    data = json.loads(Path(args.content_json).read_text(encoding="utf-8"))
    cleanup = {"hidden_removed": 0, "spaces_normalized": 0}
    data = clean_content(data, cleanup)
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^A-Za-z0-9_]+", "_", data["output_basename"]).strip("_")

    report = {"basename": base, "type": data["type"], "problems": [], "cleanup": cleanup}
    t = time.time()
    timings = report["timings"] = {}
    report["problems"] += check_tense(data)
    report["problems"] += check_review(data)
    timings["checks_s"] = round(time.time() - t, 2); t = time.time()
    report["problems"] += check_pipeline(data, out_dir)
    timings["fact_check_s"] = round(time.time() - t, 2); t = time.time()
    if isinstance(data.get("review"), dict):
        report["review"] = data["review"]
    if data["type"] == "cover_letter" and report["problems"]:
        report["problems"].append("NOT BUILT: fix the wording and rerun")
        print(json.dumps(report, indent=2))
        sys.exit(1)
    if data["type"] == "resume":
        report["problems"] += validate_resume(data)
        if report["problems"]:
            report["problems"].append("NOT BUILT: fix the content JSON (use memory/master_resume.md) and rerun")
            print(json.dumps(report, indent=2))
            sys.exit(1)
    if EM_DASH in all_text(data):
        report["problems"].append("em dash found in content; replace it before submitting")

    try:
        report["docx"] = str(build_docx(data, out_dir, base))
    except ImportError:
        report["problems"].append("python-docx missing: run `pip install python-docx` and rebuild")

    timings["docx_s"] = round(time.time() - t, 2); t = time.time()
    tex = tex_resume(data) if data["type"] == "resume" else tex_cover(data)
    pdf, err = build_pdf(tex, out_dir, base)
    timings["pdflatex_s"] = round(time.time() - t, 2); t = time.time()
    if err:
        report["problems"].append(err)
    else:
        report["pdf"] = str(pdf)
        report["tex"] = str(out_dir / (base + ".tex"))
        report.update(pdf_checks(pdf))
        if report.get("fonts_all_embedded") is False:
            report["problems"].append("a font is not embedded in the PDF")
        if report.get("text_extracts") is False:
            report["problems"].append("PDF text does not extract")
        if report.get("pages") is None:
            report["problems"].append("TOOL: pdfinfo was not found, so pages could not be counted (a setup problem, "
                                      "not a problem with the document)")
        if data["type"] == "resume" and (report.get("pages") or 0) > 3:
            report["problems"].append("resume is over 3 pages; shorten it")
        if data["type"] == "resume" and report.get("pages") is not None and report["pages"] < 2:
            report["problems"].append("resume is under 2 pages; section 11 asks for a full 2 pages")
        if data["type"] == "cover_letter" and (report.get("pages") or 0) > 1:
            report["problems"].append("cover letter is longer than 1 page")

    timings["pdf_checks_s"] = round(time.time() - t, 2)
    print(json.dumps(report, indent=2))
    sys.exit(1 if report["problems"] else 0)


if __name__ == "__main__":
    main()
