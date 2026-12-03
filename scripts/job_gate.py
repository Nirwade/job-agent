#!/usr/bin/env python3
"""The one gate every job passes before any Claude call: the same checks, whichever path the job came by
(the Mac's shortlist, a Cowork request, a tracker job, or a job the candidate found).

Checks, on the company's own page and posting text (never a job board's summary):
  location     the job is in the US (company URL, "Primary Location", location lines, the lead's location)
  eligibility  no US citizenship / US person / export control / security clearance / ITAR requirement, no
               graduation in 2027 or later, no PhD required, at most 6 years required
  defense      a defense or government contractor whose posting does not say clearance is not required is
               not sent to Claude (their clearance and citizenship rules are often outside the posting text)

    job_gate.py --url URL [--company C --title T --file jd.txt]     check one job, print the result
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

COUNTRIES = (r"india|canada|united kingdom|england|scotland|germany|france|spain|portugal|italy|poland|romania|"
             r"brazil|mexico|argentina|colombia|chile|philippines|pakistan|nigeria|kenya|egypt|australia|"
             r"new zealand|singapore|malaysia|vietnam|indonesia|thailand|japan|korea|china|taiwan|hong kong|"
             r"netherlands|belgium|ireland|switzerland|austria|sweden|norway|denmark|finland|czech|hungary|"
             r"israel|uae|united arab emirates|saudi arabia|qatar|turkey|ukraine|south africa|costa rica")
CITIES = (r"toronto|vancouver|montreal|ottawa|calgary|waterloo|london|manchester|edinburgh|bangalore|bengaluru|"
          r"hyderabad|pune|chennai|mumbai|gurgaon|gurugram|noida|delhi|berlin|munich|paris|madrid|barcelona|"
          r"lisbon|warsaw|krakow|amsterdam|dublin|zurich|zug|geneva|stockholm|copenhagen|tel aviv|dubai|"
          r"sydney|melbourne|tokyo|seoul|shanghai|beijing|shenzhen|manila|singapore|sao paulo|mexico city|"
          r"bogota|buenos aires")
NON_US = re.compile(rf"(?<![a-z])({COUNTRIES}|{CITIES})(?![a-z])", re.I)
NON_US_CODE = re.compile(r"(?<![A-Za-z])(CAN|GBR|IND|DEU|FRA|CHE|IRL|NLD|POL|AUS|SGP|MEX|BRA|ISR|JPN)[.\-_ ,]", re.S)
US = re.compile(r"(?<![a-z])(united states|usa|u\.s\.a?|us-remote|remote[- ,(]+us|[A-Z][a-z]+, (A[LKZR]|C[AOT]|D[EC]|"
                r"FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY]))(?![a-z])")
CITIZEN = re.compile(
    r"(must be a u\.?s\.? citizen|u\.?s\.? citizenship (is |will be )?required|requires? u\.?s\.? citizenship|"
    r"only u\.?s\.? citizens|u\.?s\.? citizens only|citizens? of the united states (is )?required|"
    r"must be a u\.?s\.? person|u\.?s\.? persons? (only|status (is )?required)|(qualify|be eligible) as a u\.?s\.? person|"
    r"export[- ]control(led)? (information|data|technology|items|regulations)|\bitar\b|\bear\b-controlled|"
    r"security clearance (is )?required|clearance is required|requires? (an? )?(active |current )?(secret|top secret|ts/sci|"
    r"ts|dod|government|security) (security )?clearance|"
    r"(active|current|ability to obtain|able to obtain|obtain and (hold|maintain)|eligib(le|ility) (to obtain|for))"
    r"( and (maintain|hold))? (a |an )?(u\.?s\.? )?(secret|top secret|ts/sci|ts|dod|public trust|government|security)"
    r"( security)? clearance|public trust (clearance|determination)|"
    r"(green card|permanent residen(t|cy)) (holders? )?(only|required)|must be (a )?(green card holder|permanent resident))",
    re.I)
PHD = re.compile(r"(ph\.?\s?d\.? (is |degree )?required|must (have|hold) a ph\.?\s?d|requires? a ph\.?\s?d)", re.I)
GRAD_2027 = re.compile(r"(graduat\w* (in|between|by|from)? ?.{0,30}20(2[7-9])|class of 20(2[7-9])|"
                       r"(completed|finishing|complete) (or finishing )?by .{0,20}20(2[7-9])|new grad,? 20(2[7-9])|"
                       r"20(2[7-9]) (new grad|graduates?|grad))", re.I)
DEFENSE = re.compile(r"(?<![a-z])(lockheed|northrop|raytheon|rtx|general dynamics|bae systems|l3harris|leidos|saic|"
                     r"caci|booz allen|anduril|huntington ingalls|parsons|mantech|peraton|sierra nevada|"
                     r"boeing defense|textron|kbr|scale ai federal|shield ai|palantir usg)(?![a-z])", re.I)
NO_CLEARANCE = re.compile(r"(no (security )?clearance (is )?required|clearance required( to start)?:? (none|no|n/a)|"
                          r"does not require (a )?(security )?clearance)", re.I)


def location(url, jd, lead_location=""):
    """(ok, why): the job is in the US, judged on the company's own link and posting."""
    path = re.sub(r"https?://[^/]+", "", url or "")
    path_words = re.sub(r"[-_/+%20]+", " ", path)
    # the company link itself names the place (Workday: /job/Canada-BC-Vancouver/...)
    m = NON_US.search(path_words)
    if m and not US.search(path_words):
        return False, f"outside the US: the company link says {m.group(1)}"
    # the posting's own location fields (short labelled lines, or "Primary Location: ..."), never its prose:
    # a company story that mentions offices in Australia is not the job's location
    text = jd or ""
    for m in re.finditer(r"primary location:?\s*([^\n]{0,60})", text, re.I):
        val = m.group(1)
        if (NON_US.search(val) or NON_US_CODE.search(val + " ")) and not US.search(val):
            return False, f"outside the US: primary location {val.strip()[:40]}"
    fields = [ln for ln in text.splitlines() if len(ln) < 150 and
              re.match(r"\s*[-*•]?\s*(job |work |office )?(locations?|based in|country|city)\b\s*[:\-]", ln, re.I)]
    joined = " ".join(fields)
    m = NON_US.search(joined)
    if m and not US.search(joined):
        return False, f"outside the US: the posting's location says {m.group(1)}"
    if lead_location and NON_US.search(lead_location) and not US.search(lead_location):
        return False, f"outside the US: listed in {lead_location}"
    return True, "US"


def eligibility(jd, company="", title=""):
    """(ok, why)."""
    import find_leads as fl
    text = f"{title}\n{jd or ''}"
    m = CITIZEN.search(text)
    if m:
        return False, f"citizenship, US person, export control or clearance required (\"{m.group(0)[:60]}\")"
    m = GRAD_2027.search(text)
    if m:
        return False, f"for graduates of 2027 or later (\"{m.group(0)[:50]}\"); the candidate has already graduated"
    if PHD.search(jd or ""):
        return False, "PhD required"
    if getattr(fl, "STUDENT_ONLY", None) and fl.STUDENT_ONLY.search(jd or ""):
        return False, "for current students only"
    yrs = fl.years_required(jd or "")
    if yrs and yrs > 6:
        return False, f"{yrs}+ years required (limit 6)"
    if DEFENSE.search(company or "") and not NO_CLEARANCE.search(jd or ""):
        return False, ("defense or government contractor: clearance and US citizenship are usually required and not "
                       "always stated in the posting; check by hand")
    return True, "eligible"


def check(company, title, url, jd, lead_location=""):
    """(ok, stage, status, why) for the job database."""
    ok, why = location(url, jd, lead_location)
    if not ok:
        return False, "eligibility", "not_us", why
    ok, why = eligibility(jd, company, title)
    if not ok:
        return False, "eligibility", "ineligible", why
    return True, "eligibility", "eligible", "US, eligible"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="")
    ap.add_argument("--company", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--file")
    a = ap.parse_args()
    if a.file:
        jd = Path(a.file).read_text(encoding="utf-8")
    else:
        import doc_agent as da
        jd = da.job_description(a.url)
    ok, _, status, why = check(a.company, a.title, a.url, jd)
    print(("PASS: " if ok else f"FAIL ({status}): ") + why)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
