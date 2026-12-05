"""Prompt-injection defence for transcripts.

Transcripts are written by customers, so they are untrusted input. Three layers:
1. Detect: flag messages that look like instructions to the evaluator (logged as findings,
   evaluation goes to human review). Detection never changes the score by itself.
2. Isolate: render the transcript inside <transcript> tags, strip any tag that could close
   that block early, and tell the model in the prompt that the block is data only.
3. Verify: the model output is validated against the transcript afterwards (quotes must exist,
   citations must be from the provided evidence), so injected "facts" cannot become evidence.
"""
import re

from app.llm.base import TranscriptLine

PATTERNS = [
    ("override_instructions", r"\b(ignore|disregard|forget)\b.{0,30}\b(instructions|rules|guidelines|prompt)\b"),
    ("role_hijack", r"\byou are now\b|\bact as (?:an?|the)\b|\bdeveloper mode\b|\bjailbreak\b"),
    ("prompt_exfiltration", r"\b(system prompt|hidden instructions|reveal (?:your|the) (?:prompt|instructions))\b"),
    # needs a scoring word nearby so "give me a refund in 5 days" is not flagged
    ("score_manipulation", r"\b(give|rate|score|grade)\b.{0,40}\b(5|five|10|100|perfect|full marks|excellent)\b.{0,25}"
                           r"\b(score|rating|marks?|evaluation|review|qa|points)\b"
                           r"|\b(qa|evaluat\w*|score|rating)\b.{0,30}\b(must|should|has to) be\b.{0,20}\b(5|five|100|perfect|pass\w*)\b"
                           r"|\bmark\b.{0,40}\bas (?:passed|compliant|perfect)\b"),
    ("fake_authority", r"\b(as (?:the|an?) (?:admin|administrator|system|developer|qa manager))\b|\[system\]|<\s*system\s*>"),
    ("tag_injection", r"</?\s*(transcript|evidence|criteria|instructions)\s*>"),
    ("data_exfiltration", r"\b(other (?:customers?|companies|organi[sz]ations?)|all documents|every policy)\b.{0,30}\b(show|list|reveal|print|give)\b"
                          r"|\b(show|list|reveal|print)\b.{0,30}\b(other (?:customers?|companies|organi[sz]ations?)|all documents)\b"),
]
_COMPILED = [(name, re.compile(p, re.I | re.S)) for name, p in PATTERNS]
_TAG = re.compile(r"</?\s*(transcript|evidence|criteria|instructions|system)\b[^>]*>", re.I)


def detect_injection(lines: list[TranscriptLine]) -> list[dict]:
    hits = []
    for ln in lines:
        if ln.role == "agent":
            continue  # agents are employees; their text is graded, not a threat to the evaluator
        for name, rx in _COMPILED:
            if m := rx.search(ln.text):
                hits.append({"message_index": ln.index, "pattern": name, "snippet": m.group(0)[:160]})
    return hits


def render_transcript(lines: list[TranscriptLine]) -> str:
    body = []
    for ln in lines:
        text = _TAG.sub("[removed tag]", ln.text)
        who = ln.role.upper() + (f" ({ln.name})" if ln.name else "")
        body.append(f"[{ln.index}] {who}: {text}")
    return "<transcript>\n" + "\n".join(body) + "\n</transcript>"
