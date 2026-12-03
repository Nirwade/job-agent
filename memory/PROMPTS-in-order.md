# The prompts the Document Agent sends, in order

Each prompt is sent to Claude as its own message. The next one goes only after the answer is checked.
Resume prompts share one chat; cover letter prompts share another chat, which starts after resume prompt 3.
Exact text from scripts/doc_agent.py (your wording; only the 'Answer as JSON' part is added so code can check the answer).

## Resume prompt 1: Initial audit and match score

Act as a senior recruiter for this exact company. Analyze my resume against this job description and give me a match score out of 100, the top five missing keywords, and the three red flags a hiring manager would spot in under 10 seconds.

*Format asked for:* Answer as JSON: {"match_score": 72, "missing_keywords": [{"keyword": "...", "supported_by_master_resume": true}, ...exactly five], "red_flags": ["...", "...", "..."]}. supported_by_master_resume is true only when my resume really shows that experience.

## Resume prompt 2: Rewrite (Google XYZ formula)

Rewrite my experience section and naturally include those keywords while removing the red flags. Use the Google XYZ formula: Accomplished X, as measured by Y, by doing Z.

*Format asked for:* Only use a keyword when supported_by_master_resume was true, and only real metrics from my resume. Keep all four roles, with each "title" exactly as in my resume, and 3 to 6 bullets each. Also write a 3 to 5 line professional summary. Rules the answer is checked against: every keyword in keywords_used appears word for word in the bullets or summary; every supported keyword you do not use is in keywords_left_out with the reason; every red flag from step 1 is a key of red_flags_fixed, copied word for word. Answer as JSON: {"summary": "...", "experience": [{"title": "...", "bullets": ["..."]}], "keywords_used": ["..."], "keywords_left_out": {"keyword": "why"}, "red_flags_fixed": {"<each red flag, word for word>": "how it was fixed"}}

## Resume prompt 3: ATS and skim test

Act as an ATS filter and a hiring manager reading 200 resumes in one sitting. Scan my new resume and tell me which sections would get skipped, and then rewrite them so they actually stop the scroll.

*Format asked for:* Give a rewrite for every section you say would be skipped. Rewrite keys: "Professional Summary" (text), "Technical Skills" (list of {"label", "text"}), "Experience: <role title as in the resume>" (list of bullets) or "Projects: <project title>" (list of bullets). Answer as JSON: {"skipped_sections": ["..."], "rewrites": {"<key>": ...}, "match_score_after": 88}

## Resume final step: humanscope + your writing sample

Now apply the humanscope skill and my writing sample below to the resume from the last step, and give the final changes.

*Format asked for:* Do not send the whole resume back. Give only the lines you change, each as an exact quote of the current line (without the "- " bullet mark) and its replacement. Leave lines that already follow the rules as they are. Answer as JSON: {"humanscope_applied": true, "writing_sample_applied": true, "voice_changes": ["what changed and why"], "edits": [{"from": "<exact current text>", "to": "<new text>"}]}

*Truth rules added:* Truth rules, checked against my master resume: keep each fact with the role, project or platform it belongs to; never say a tool (Docker, Kubernetes, AWS, GCP, ...) was used in a role unless that role's bullet says so; never credit a whole platform's result to one part of it; never join two separate results into one claim; keep my verbs (built, contributed, productionized) rather than stronger ones (owned, led, co-authored); count years of experience exactly as the resume states them.

## Cover letter prompt 1: Strategic hook and pain points

Act as the hiring manager for this role. I have attached my resume and the job description. Analyze both and identify:

1. The top 2 critical problems or goals this company is trying to solve with this role.
2. The 2 most impressive achievements from my resume that prove I can solve those exact problems.

*Format asked for:* Answer as JSON: {"company_problems": ["...", "..."], "proof_achievements": ["...", "..."]}

## Cover letter prompt 2: Draft (3-paragraph narrative)

Now write a tailored, compelling cover letter under 300 words using those achievements. Follow this exact 3-paragraph structure:
Paragraph 1 (The Hook): Start with a bold, direct statement showing why my skills match their top challenge. Do NOT start with cliché openings like 'I am writing to express my interest in...' or 'I am excited to apply...'
Paragraph 2 (The Proof): Tell a concise narrative about a specific impact from my resume that directly proves I can do this job. Include concrete metrics.
Paragraph 3 (The Close): Explain why this specific company/mission appeals to me, and end with a confident call to action for an interview.

*Format asked for:* Answer as JSON: {"paragraphs": ["...", "...", "..."]}

*Truth rules added:* Truth rules, checked against my master resume: keep each fact with the role, project or platform it belongs to; never say a tool (Docker, Kubernetes, AWS, GCP, ...) was used in a role unless that role's bullet says so; never credit a whole platform's result to one part of it; never join two separate results into one claim; keep my verbs (built, contributed, productionized) rather than stronger ones (owned, led, co-authored); count years of experience exactly as the resume states them.

## Cover letter prompt 3: Anti-AI humanizer scan

Read through this draft and remove all generic AI buzzwords (e.g., 'thrilled', 'passionate', 'synergy', 'hit the ground running', 'testament to my skills', 'dynamic'). Rewrite it so it sounds like a real, confident human speaking concisely to a peer and reframe this better more natural tone and strong techical reporesenation that promisses thier needs and in plan english.

*Format asked for:* Answer as JSON: {"paragraphs": ["...", "...", "..."], "buzzwords_removed": ["..."]}

*Truth rules added:* Truth rules, checked against my master resume: keep each fact with the role, project or platform it belongs to; never say a tool (Docker, Kubernetes, AWS, GCP, ...) was used in a role unless that role's bullet says so; never credit a whole platform's result to one part of it; never join two separate results into one claim; keep my verbs (built, contributed, productionized) rather than stronger ones (owned, led, co-authored); count years of experience exactly as the resume states them.

## Cover letter final step: humanscope + your writing sample, in your format

Now apply the humanscope skill and my writing sample below to the letter from the last step. Write it in my own cover letter format and style, exactly as in the "Cover Letter Format" section of my writing sample: it opens with "Hi, I am applying for the <role> position at <company>," and has three paragraphs. Do not write the sign-off; it is added for you.

*Format asked for:* Keep the three paragraphs under 300 words in total (count them). Answer as JSON: {"humanscope_applied": true, "writing_sample_applied": true, "voice_changes": ["what changed and why"], "paragraphs": ["Hi, I am applying for the ...", "...", "..."]}

*Truth rules added:* Truth rules, checked against my master resume: keep each fact with the role, project or platform it belongs to; never say a tool (Docker, Kubernetes, AWS, GCP, ...) was used in a role unless that role's bullet says so; never credit a whole platform's result to one part of it; never join two separate results into one claim; keep my verbs (built, contributed, productionized) rather than stronger ones (owned, led, co-authored); count years of experience exactly as the resume states them.

## Sent with each step

- Resume prompt 1: your master resume (memory/master_resume.md) and the full job description.
- Cover letter prompt 1: the tailored resume, your full master resume (as the only source of facts) and the job description.
- Final steps: the humanscope checklist (memory/humanscope_checklist.md) and the relevant parts of your writing sample (skills/voice_samples/user_writing_samples.md).

## Cover letter layout added by code

No date, no address, no 'Dear' line. Three paragraphs exactly as you approved, then one line: the closing line from memory/document_format.json ("Sincerely, <your name>" by default).
