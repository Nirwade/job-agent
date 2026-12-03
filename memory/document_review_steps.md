> **Now enforced.** The order and exact prompts live in `scripts/doc_agent.py`, and the agent's rules are in `memory/document_agent.md`. This file is kept for reference. Use `doc_agent.py`; the builder refuses anything else.

# Review steps for every resume and cover letter

Do these steps, in order, for every job, after drafting and before building the files with
build_application_docs.py. They are the candidate's own prompts. The builder refuses to build a file whose
content JSON does not contain the "review" block described at the end, and it checks the cover letter
for the rules in steps C2 and C3.

Truth comes first in every step: use only facts from ~/job-agent/memory/master_resume.md
(humanscope Section 4). A "missing keyword" is only added when the candidate's real experience supports it;
otherwise it stays listed as a gap. Never invent a metric, tool, title or date to satisfy a step.
Dates follow today's date (a finished degree is in the past tense).

## Resume

R1. Initial audit and match score
Act as a senior recruiter for this exact company. Analyse the draft resume against the job
description and give: a match score out of 100, the top five missing keywords, and the three red
flags a hiring manager would spot in under 10 seconds.

R2. Rewrite the experience section
Based on R1, rewrite the Experience section so it naturally includes those keywords (only where the
master resume supports them) and removes the red flags. Use the Google XYZ formula for bullets:
"Accomplished X, as measured by Y, by doing Z", using real metrics from the master resume.
Keep every role from the master resume, with the bullet range from memory/document_format.json.

R3. Skim test
Act as an ATS filter and as a hiring manager reading 200 resumes in one sitting. Scan the new resume,
say which sections would get skipped, and rewrite those sections so they stop the scroll.
Then give the match score again (after the changes).

## Cover letter

C1. Strategic hook and pain-point match
Act as the hiring manager for this role. Using the final resume and the job description, identify:
the top 2 critical problems or goals the company is trying to solve with this role, and the 2 most
impressive achievements from the resume that prove the candidate can solve those exact problems.

C2. Draft (narrative structure, under 300 words)
Write a tailored cover letter under 300 words (body paragraphs only) using those achievements, in
exactly 3 paragraphs:
- Paragraph 1 (the hook): a bold, direct statement showing why the candidate's skills match their top
  challenge. Never open with "I am writing to express my interest in...", "I am excited to
  apply...", or similar.
- Paragraph 2 (the proof): a concise story about one specific impact from the resume that proves
  the candidate can do this job, with concrete metrics.
- Paragraph 3 (the close): why this specific company or mission appeals, ending with a confident
  request for an interview.

C3. Anti-AI humanizer scan
Remove generic AI buzzwords (for example: thrilled, passionate, synergy, hit the ground running,
testament to my skills, dynamic, delve, leverage, cutting-edge, seamless, robust) and rewrite so it
sounds like a real, confident person speaking concisely to a peer. Apply the same scan to the resume.

## The "review" block the builder requires

Add this to the content JSON before building.

Resume JSON:
"review": {
  "match_score_before": 72,
  "missing_keywords": ["...", "...", "...", "...", "..."],
  "red_flags": ["...", "...", "..."],
  "skipped_sections_fixed": ["..."],
  "match_score_after": 88,
  "keywords_not_added": ["keywords left out because the master resume does not support them"]
}

Cover letter JSON:
"review": {
  "company_problems": ["...", "..."],
  "proof_achievements": ["...", "..."],
  "buzzword_scan_done": true
}

Report the before/after match score, the red flags fixed and the keywords left out for every job.
