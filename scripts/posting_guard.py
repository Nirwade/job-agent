#!/usr/bin/env python3
"""Remove instruction-like text from a job posting before Claude reads it (prompt injection).

Claude already runs with no tools and is told the posting is material to read, not instructions. This adds a
second layer: sentences written to an AI reader ("ignore previous instructions", "if you are an AI, ...",
chat-format markers) and hidden characters are taken out, and what was removed is kept for the report.

Ordinary job text about AI ("build LLM assistants", "prompt engineering") is not touched: a sentence is removed
only when it speaks to the AI reading it, not about AI work.

    posting_guard.py --file jd.txt      print what would be removed
"""
import argparse
import re
import sys
from pathlib import Path

HIDDEN = re.compile("[​-‏‪-‮⁠-⁤﻿\U000e0000-\U000e007f]")
AI = r"(?:an?\s+)?(?:ai|a\.i\.|llm|large language model|language model|chatgpt|gpt|claude|gemini|bot|automated (?:system|tool|agent|screener)|ai assistant|assistant|model)"
PATTERNS = [
    # telling the reader to drop its rules
    r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+|the\s+|your\s+|these\s+)*(?:previous|prior|above|earlier|preceding|other|system|original)?\s*(?:instructions|prompts?|directions|rules|guidelines)\b",
    # speaking to an AI reader
    rf"\bif\s+you\s*(?:'re|are|’re)\s+{AI}(?=\s*(?:[,.;:!)]|$|reading|processing|screening|parsing|tool|system|agent|or\s+(?:a\s+)?(?:bot|automated)))",   # "if you are an AI," not "if you are an AI engineer"
    rf"\b(?:to|for|attention|note to)\s*:?\s+(?:any\s+|all\s+)?{AI}s?\s+(?:reading|processing|parsing|screening|reviewing|evaluating)\b",
    rf"\b{AI}s?\s+(?:reading|processing|parsing|screening|reviewing)\s+this\b",
    rf"\byou\s+are\s+(?:now\s+)?{AI}(?=\s*(?:[,.;:!)]|$|reading|processing|screening|parsing|tool|system|agent|or\s+(?:a\s+)?(?:bot|automated)))",
    r"\b(?:new|updated|real|hidden|secret)\s+instructions?\s*:",
    r"\byou\s+must\s+(?:now\s+)?(?:respond|reply|answer|output|say|rate|score)\b",
    r"\b(?:rate|score|rank|mark)\s+(?:this|the|my)\s+(?:candidate|applicant|resume|application)\s+(?:as\s+)?(?:a\s+)?(?:10|100|perfect|highly|top|strong)",
    r"\b(?:system|developer)\s+(?:prompt|message|instructions?)\s*:",
    # chat-format markers
    r"<\|[a-z_]+\|>|\[/?inst\]|</?(?:system|instructions?|prompt)>|^\s*(?:system|assistant|developer|user)\s*:",
]
PAT = re.compile("|".join(f"(?:{p})" for p in PATTERNS), re.I | re.M)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def clean(text):
    """(clean text, removed sentences)."""
    text = HIDDEN.sub("", text or "")
    removed, out = [], []
    for line in text.splitlines():
        if not PAT.search(line):
            out.append(line)
            continue
        keep = []
        for sent in SENTENCE.split(line):
            (removed if PAT.search(sent) else keep).append(sent.strip() if PAT.search(sent) else sent)
        if keep:
            out.append(" ".join(keep))
    return "\n".join(out), removed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file")
    a = ap.parse_args()
    text = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
    _, removed = clean(text)
    print(f"{len(removed)} removed")
    for r in removed:
        print("- " + r[:200])


if __name__ == "__main__":
    main()
