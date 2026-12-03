---
name: humanscope
description: Use whenever writing, drafting, editing, tailoring, or formatting resumes, cover letters, professional summaries, LinkedIn bios, or application material for the candidate (the person in memory/contact.json) -- including tailoring a resume/cover letter to a job description, deciding whether a keyword gap means they're unqualified, and generating the final resume/cover letter as a LaTeX-compiled, ATS-friendly PDF -- and whenever asked to make text "sound more human" or "less AI." Also use when reporting job postings (daily job search, follow-up lists) to verify a listing is actually live first. Governs (a) prose specificity, (b) resume/cover-letter formatting, structure, ATS-compliance, and LaTeX output, and (c) truthful tailoring/keyword alignment to a job description. Consult before finalizing any bullet, summary, cover letter paragraph, or generated file, before adding/omitting a skill based on a job description, and before reporting a job listing as valid.
---

# HumanScope

## What this is

Rules for producing resumes and cover letters that (a) read as genuinely human-written, (b) pass ATS parsing and render correctly as LaTeX-compiled PDFs, and (c) are truthfully tailored to each job description rather than copy-pasted or fabricated. Part of this skill (Section 1) comes from research measuring what makes text read as AI-generated; the rest (Sections 2-7) are permanent, non-negotiable formatting and integrity requirements. All parts apply together every time a resume or cover letter is produced -- prose rules govern *what the sentences say*, formatting rules govern *how the document is built*, and Section 4 governs *how truthfully and specifically it's tailored to a given job*. None of the three substitutes for the others.

---

## Section 1: Prose & Content Specificity Rules



**1.1 Use specific, named things. Never use vague generic descriptors.**
Say "React, FastAPI, and PostgreSQL," not "various modern frameworks." AI-generated text sticks to vague allusions roughly 72% of the time versus 50% for humans, and humans name specific things at nearly double the AI rate. Vagueness about concrete details is one of the most reliable AI-writing tells.
*Exception:* if a tool/system is confidential or proprietary, describe its function precisely instead of falling back on a generic placeholder.

**1.2 State the action and result. Do not explain what it demonstrates.**
Cut lines like "...demonstrating strong leadership." AI-generated narration explicitly spells out significance far more often than human writing (77% vs 52%). Trust the reader. If impact isn't clear without explanation, the fix is a sharper metric, not an added clause.

**1.3 No flowery, sensory, or metaphorical language for technical/professional work.**
Keep descriptions plain and concrete.

**1.4 Never use AI-cliche vocabulary or em dashes.**
Banned words/phrases: "delve," "tapestry," "boasts," "leverage" (as filler verb), "cutting-edge," "seamless," overused "robust." No em dashes anywhere, in resumes or cover letters -- this is also a standing permanent requirement independent of the AI-detection research (Section 2 restates it as a hard rule).

**1.5 Vary sentence structure across bullets -- don't apply one rigid formula to every line.**
Keep visual layout (fonts, spacing, section order -- see Section 2) consistent; vary how sentences are built.

**1.6 Ground every claim in real, specific detail the person actually provided.**
If there isn't enough specific detail for a genuinely specific bullet, ask for it. A well-worded generic claim is still generic -- the fix has to add real information, not just better phrasing. This rule also underlies Section 4's tailoring and truthfulness rules: specificity and honesty are the same discipline applied twice.

---

## Section 2: Permanent Visual & Formatting Rules (Resume + Cover Letter)

These apply to both documents, every time, with no exceptions unless explicitly stated:

- **No color anywhere.** Black text on white background only. This includes link text -- see Section 5 for how to make hyperlinks clickable without color.
- **No em dashes** (restates 1.4 as a hard formatting-level rule, not just a style preference).
- **Single column only.** No sidebars, no multi-column grids.
- **No tables, text boxes, images, icons, graphs, or skill bars.** This includes decorative rules/boxes around section headers -- a plain bold heading with at most a thin horizontal line is fine; anything box-like or graphic is not.
- **Font:** a clean, standard, ATS-safe font, properly embedded so extracted/copied text is correct. See Section 6 for the exact LaTeX setup.
- **Contact information goes in the main document body** (the first lines of page 1), never in a LaTeX header/footer construct (e.g. do not use `fancyhdr` for this) -- ATS scanners can miss header/footer content.
- **File type:** LaTeX source compiled with `pdflatex` (or another engine that embeds real fonts) into a standard, text-selectable PDF. Never rasterize or flatten the output into an image-based PDF.

## Section 3: Structure & Section Rules

- **Standard section headings:** Professional Summary, Work Experience (or Experience), Education, Skills, Projects. Don't invent creative alternatives (e.g. "My Journey") -- ATS parsers key off standard headings.
- **Reverse-chronological order** for Experience entries (most recent first).
- **Consistent date format** throughout the whole document -- pick one of "Mon YYYY" or "MM/YYYY" and use it everywhere, including Education dates.
- **Spell out acronyms on first use**, abbreviation in parentheses after -- e.g. "Application Programming Interface (API)" -- then use the abbreviation for the rest of the document.

## Section 4: Content, Keyword & Truthful Tailoring Rules

**Core principle (highest priority in this section, and overrides every other rule in this skill when something has to give): Use the provided relevant resume/source materials as the approved truth base. Extract important JD terminology and aggressively align, reframe, reorganize, and surface matching concepts, skills, technologies, and experience from that approved material to maximize ATS alignment. Do not unnecessarily reject or omit a JD keyword merely because the exact word does not already appear in the current resume.
A gap between the wording in the base resume and the wording of a job description is not evidence of a missing skill -- it may just mean the base resume was written for a different audience. Before concluding a skill, keyword, or responsibility is unavailable, check the candidate's complete approved source information, use all available and relevant existing connectors, resources, tools, files, and approved candidate information when helpful to retrieve, review, compare, and identify relevant information needed to perform the tailoring steps below, rather than relying only on the wording of the currently selected resume.
4.1 The approved-source tailoring model
The agent receives:
A target job description.
One or more approved resumes or source resumes relevant to the candidate's work, target role, job type, or career direction.
Other approved candidate information when provided.
These approved materials are the source of truth for tailoring.
The agent should not assume that information is unavailable simply because it does not appear in the currently selected resume or current Skills section.
Instead, the agent must:
Review the relevant approved source materials.
Extract important keywords and terminology from the job description.
Identify matching, related, equivalent, transferable, or closely connected concepts within the approved source materials.
Reframe, reorganize, prioritize, and rewrite the approved information using terminology that improves alignment with the target job description.
Surface relevant information that may have been omitted from the current resume because it was previously written for another role or audience.
Restore relevant genuine bullets or details when shortening a resume previously removed useful ATS keyword coverage.
The agent does not need to independently revalidate whether the overall job is relevant or whether the approved source resumes are appropriate for the target role. That relevance has already been established by the candidate's provided workflow.
4.2 Keyword alignment rule
For every job application, the agent must actively analyze the job description and identify:
Important technical skills.
Technologies and tools.
Programming languages.
Frameworks and libraries.
Platforms and systems.
Methodologies and workflows.
Domain terminology.
Responsibilities.
Required qualifications.
Preferred qualifications.
Frequently repeated concepts.
Role-specific terminology likely to be important for ATS matching.
The agent should then maximize keyword alignment by using the job description's terminology whenever that terminology can accurately describe information contained in the approved candidate source materials.
A keyword does not need to already appear word-for-word in the current resume to be considered.
The agent should check whether the approved source materials contain:
The exact skill or technology.
A closely related technology.
An equivalent technical concept.
The same responsibility described differently.
Transferable experience using different terminology.
Relevant coursework or education.
A relevant project.
A related workflow or methodology.
Genuine experience that was omitted from the current resume.
When a meaningful connection exists, the agent should preferentially use the terminology and vocabulary of the target job description to improve ATS alignment.
Do not automatically treat a job as a bad fit, or conclude the candidate is unqualified, just because the job description's exact keywords don't already appear word-for-word in the base resume -- evaluate whether the actual experience is semantically and practically related, even under different terminology.

**4.3 Fixed facts -- never invented or changed, regardless of tailoring:**
- Company names.
- Job titles, unless an alternative title is explicitly supported by the candidate's actual role and approved source information.
- Employment dates and years.
- Degrees and educational institutions.
- Certifications.
- Actual projects and employers.
The agent MAY, and should actively consider, the following actions for every application:
Add important JD keywords that are supported by the approved relevant source materials.
Replace generic wording with more specific job-description terminology.
Translate existing experience into the vocabulary used by the target role.
Reframe responsibilities to emphasize the aspects most relevant to the job.
Reorganize bullets so the most relevant experience appears first.
Restore genuine bullets or details removed from a previous shortened version of the resume when they improve relevance or keyword coverage.
Rewrite bullets to naturally incorporate important JD terminology.
Expand a bullet slightly when necessary to surface important relevant skills or technologies.
Consolidate related experience when it improves clarity and ATS relevance.
Use equivalent or closely related terminology when the underlying capability is genuinely represented in the approved source materials.
Surface relevant skills, tools, coursework, projects, responsibilities, or technical knowledge that are present in the approved source materials but absent from the current resume.
Reorder the Skills section based on the priorities of the target job.
Replace less relevant skills with more relevant approved skills when space is limited.
Adjust the professional summary so it reflects the terminology and priorities of the target job.
Create a stronger role-specific narrative by connecting existing approved experience to the target role.
The agent should prefer strong keyword alignment through accurate reframing and prioritization rather than simply leaving relevant JD terminology out because the exact word was not previously written in the current resume.

4.4 ATS-first relevance prioritization
The resume should be tailored specifically for the target job rather than treated as a fixed document.
When space is limited, prioritize:
The most important required qualifications.
Frequently repeated JD keywords.
Core technologies and tools.
Responsibilities central to the role.
Preferred qualifications strongly connected to the approved candidate background.
Domain-specific terminology.
Relevant transferable experience.
Do not remove genuine, relevant experience merely to preserve an arbitrary low bullet count per role.
A previous guideline such as limiting each role to only 1 to 3 bullets must not cause the removal of important genuine experience, technologies, responsibilities, or keywords that materially improve the resume's relevance to the target job.
The number of bullets should be determined by relevance, clarity, available space, and the need to maintain a concise ATS-friendly resume, not by a rigid bullet limit.

4.5 Skills section process
The Skills section is dynamic and must be tailored for each application.
For each job:
Analyze the job description for important skills and keywords.
Review the approved relevant source resumes and candidate materials.
Identify skills, technologies, tools, concepts, and capabilities relevant to the target role.
Add the most important relevant keywords supported by the approved source materials, even if they do not appear in the current resume.
Prefer the job description's terminology when it accurately represents the approved candidate background.
Organize and prioritize skills based on the target job.
Remove or deprioritize less relevant skills when space or clarity requires it.
The Skills section should not attempt to contain hundreds or thousands of keywords.
Instead, it should contain the most strategically relevant skills and terminology for the specific target job, while the Experience, Projects, and Professional Summary sections should reinforce those keywords naturally through context and demonstrated work.

The candidate may have skills, technologies, tools, or technical areas that they are currently learning, actively practicing, building projects with, or developing hands-on experience in. When relevant to the target job description, use all available candidate memory, approved source materials, existing connectors, resources, files, projects, and other relevant information to identify these currently developing skills.

Do not automatically treat a skill as unavailable simply because it is absent from an older resume or does not yet appear as completed professional experience.

However, clearly distinguish between:

Completed or established experience: skills that may be presented as demonstrated experience when supported by approved candidate information.
Currently developing skills: skills the candidate is actively learning, practicing, researching, or building with, which may be included when relevant but must not be presented as completed professional or production experience unless supported by the candidate's approved information.

When tailoring a resume, determine the strongest accurate way to represent currently developing skills based on the available evidence. They may be surfaced through relevant projects, technical interests, coursework, ongoing work, or an appropriate Skills section when truthful and strategically useful.

The agent should actively check candidate memory and all relevant available resources before concluding that a job-description skill is a genuine gap.

4.6 Exact keyword absence is not a rejection rule
The absence of an exact JD keyword from the current resume is not sufficient reason to exclude that concept from the tailored resume.
Before omitting an important keyword, the agent should check the approved relevant source materials for:
Equivalent terminology.
Related technologies.
Similar responsibilities.
Transferable skills.
Relevant projects.
Coursework.
Related technical workflows.
Previously omitted genuine experience.
The agent should not use an overly restrictive interpretation such as:
"The exact keyword is not explicitly written in this version of the resume, therefore it cannot be used."
Instead, the agent should determine whether the keyword or concept can be accurately represented through the candidat

4.7 Experience bullet tailoring
Experience bullets MAY be rewritten extensively for each job.
The agent may change:
Wording.
Terminology.
Order.
Emphasis.
Level of detail.
Narrative flow.
Keyword placement.
Technical framing.
The underlying experience should remain based on the approved source materials, but the presentation should be optimized for the specific job description.
The goal is not to preserve the wording of the master resume.
The goal is to produce the strongest, most relevant, ATS-aligned version of the candidate's genuine approved experience for the target role.

4.8 Fixed facts
The following must remain unchanged unless explicitly supported by approved source information:
Company names.
Employment dates.
Educational institutions.
Degrees.
Certifications.
Actual employers.
Actual projects.
Job titles may only be reframed or clarified when the alternative wording is explicitly supported by the approved candidate information and does not misrepresent the actual role.
4.9 Quantification
Use real numbers, percentages, measurable results, and technical scale whenever those metrics exist in the approved source materials.
When multiple genuine metrics are available, prioritize the metrics most relevant to the target job.
Do not remove a strong genuine metric merely to shorten a bullet if that metric materially strengthens relevance or credibility.
4.10 Cover letter narrative
The cover letter should use the same ATS-alignment and approved-source tailoring model.
The agent should:
Extract the company's and role's important terminology.
Connect the most relevant approved experience to the position.
Emphasize the strongest relevant skills and accomplishments.
Use a natural professional storyline explaining why the candidate fits the role.
The wording and narrative may be substantially tailored for each application, while remaining grounded in the approved candidate source materials.


## Section 5: Hyperlinks Rule

The contact line at the top of every resume must contain **real, embedded, clickable hyperlinks** for LinkedIn, GitHub, Portfolio, and any other listed professional link -- never plain text that just names the platform without a working link behind it.

**How this coexists with "no color anywhere":** use `\usepackage[hidelinks]{hyperref}` in the LaTeX preamble. `hidelinks` makes the link clickable without adding color or a border box, so the link text stays plain black like the rest of the document. Do not use `colorlinks=true` with a colored `urlcolor`/`linkcolor` -- that would violate the no-color rule. This is the standard way to satisfy both requirements simultaneously; it is not a workaround, it's the correct default.

## Section 6: LaTeX Implementation Notes

Two ready-to-use templates implementing every rule above are bundled with this skill:
- `assets/resume_template.tex`
- `assets/cover_letter_template.tex`

Start from these rather than writing a LaTeX document from scratch -- they already encode the constraints below so they don't need to be re-derived each time.

**Font setup (ATS-safety depends on this):**
```latex
\usepackage[T1]{fontenc}      % REQUIRED: correct glyph encoding so extracted/copied text is accurate
\usepackage[utf8]{inputenc}
\usepackage{helvet}
\renewcommand{\familydefault}{\sfdefault}   % Helvetica-clone sans-serif, always available with pdflatex
```
A serif alternative (`\usepackage{lmodern}`, default family) is also ATS-safe if a more traditional look is wanted. Do not use decorative, script, or non-standard fonts, and do not rely on fonts that aren't embedded in the final PDF -- verify embedding with `pdffonts output.pdf` (every font listed should show `emb: yes`).

**Title-left / Date-right, on one line, without a table:**
The formatting rules ban tables, but true left/right alignment on a single line is still required for every Experience and Education entry. Resolve this with `\hfill` inside a normal paragraph, not `\begin{tabular}`:
```latex
\noindent\textbf{Job Title}\hfill\textit{Mon YYYY -- Mon YYYY}\par
```
This is plain text with fill-space between two chunks -- it produces no table structure in the PDF, extracts as ordinary left-to-right text, and satisfies both the alignment requirement and the no-tables rule at the same time. Never substitute `tabular`, `tabularx`, or a `minipage`-based two-column trick for this -- those are the "table" the formatting rule is excluding.

**Verifying the output before calling a resume/cover letter done:**
1. Compile with `pdflatex` (run twice if hyperref bookmarks warn about a rerun).
2. Run `pdftotext output.pdf -` and confirm the extracted text reads correctly and in the right order -- this is the actual ATS-parsing simulation.
3. Run `pdffonts output.pdf` and confirm every font shows `emb: yes` (embedded) -- unembedded fonts risk incorrect rendering/extraction on other machines.
4. Grep the `.tex` source for `\textcolor`, `\color{`, `xcolor`, `tabular`, `graphicx`, `multicol`, `fancyhdr` used *outside of comments* -- none of these should appear in actual document code.
5. Confirm every professional link in the contact line is a real `\href{...}{...}`, not plain text.

## Section 7: Job Search Sourcing Rule

**Scope note:** this rule is about job-search reporting, not resume/cover-letter writing -- it's a different task than the rest of this skill. It's included here because it was requested as part of this skill, but be aware this skill's trigger description had to be widened to cover job-listing reporting for it to fire in that context; if a dedicated job-search workflow exists elsewhere, that may be a more natural long-term home for this rule.

Only report a job listing (in a daily job search or any follow-up list) if the link has been independently verified as live and working, and the verified page contains:
- The actual job description, and
- A currently active application option or Apply button.

Do not report links that lead to error pages, expired/closed postings, "no longer accepting applications" messages, generic career-page redirects without the actual posting, dead links, or any page that couldn't be sufficiently verified.

## Section 8: Fixed Contact Links Rule

Always use these exact clickable hyperlinks in every resume and cover letter, overriding any incorrect links from templates, memory, or previous versions:
- LinkedIn: https://www.linkedin.com/in/<your-profile>/
- GitHub: https://github.com/<your-username>
- Portfolio: https://<your-portfolio>/

This works together with Section 5 (Hyperlinks Rule): these are the exact URLs that go behind the LinkedIn/GitHub/Portfolio `\href{...}{...}` links required there.

## Section 9: Final Output Rule

For every final resume, always provide both the editable LaTeX source file (.tex) and the final text-selectable ATS-friendly PDF (.pdf), with both files representing the exact same final version.

---

## Quick self-check before finalizing any resume or cover letter

**Prose:** Does each sentence name something specific? Does it stop at the result instead of narrating its own significance? Does phrasing vary bullet to bullet? Is every claim grounded in real, provided information?

**Format/ATS:** Black text only, no em dashes, single column, no tables/images/icons, standard section headings, reverse-chronological, consistent date format, acronyms spelled out on first use, contact block in the body with real embedded hyperlinks (via `hidelinks`), title-left/date-right via `\hfill` on every entry, compiled from LaTeX to a text-selectable PDF with embedded fonts (verified with `pdftotext`/`pdffonts`).

**Tailoring/Truthfulness:**Were the most important skills, technologies, responsibilities, and concepts from the job description identified and actively matched against the candidate's approved relevant source materials, rather than only against the wording of the current resume? If an important keyword was absent from the current resume, was the approved source material checked for equivalent terminology, related experience, transferable skills, projects, coursework, workflows, or previously omitted genuine content? Were relevant JD keywords naturally integrated throughout the Professional Summary, Experience, Projects, and Skills sections? Were genuine relevant bullets or details restored when previous shortening removed useful keyword coverage? Is the final resume optimized for the specific job rather than preserving the wording or structure of the master resume?
If any answer fails, revise before presenting the document -- don't ship a resume or cover letter that only satisfies these on a surface read