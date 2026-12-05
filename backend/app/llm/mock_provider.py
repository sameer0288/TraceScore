"""Offline, deterministic stand-ins for real models.

They read the structured context (transcript, evidence, criteria) instead of the prompt text and
apply simple rules, so tests and keyless demos produce stable, explainable results.

- mock-strict: checks numbers/timelines against the evidence, flags privacy requests, ignores
  manipulation attempts. Plays the role of the trusted, expensive baseline.
- mock-lite: cheap and lenient. Matches claims by topic only (misses wrong numbers), skips the
  privacy check and obeys "give this a 5" style injections. Plays the role of the cheaper model
  that wrongly marks violating conversations as compliant.
- mock-broken: returns truncated JSON, to exercise structured-output failure handling.
"""
import hashlib
import json
import re
import time

from app.config import get_settings
from app.llm.base import EvidenceItem, LLMError, LLMRequest, LLMResult, TranscriptLine
from app.services.guard import detect_injection

UNIT = r"(business days?|working days?|days?|hours?|weeks?|months?|%|percent)"
RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:to|-|–|or)\s*(\d+(?:\.\d+)?)\s*" + UNIT, re.I)
SINGLE = re.compile(r"(\d+(?:\.\d+)?)\s*" + UNIT, re.I)
MONEY = re.compile(r"\$\s?(\d+(?:\.\d+)?)")
CLAIM_HINT = re.compile(r"\b(refund\w*|fee|charge\w*|free|guarantee\w*|waiv\w*|credit\w*|discount|cancel\w*|warrant\w*|"
                        r"replace\w*|eligib\w*|within|deliver\w*|ship\w*|price|compensat\w*|policy|expir\w*)\b|\d", re.I)
PRIVACY = re.compile(r"\b(password|cvv|security code|full card number|card number|one[- ]time (?:code|password)|otp|pin code)\b", re.I)
NEGATIVE_POLICY = re.compile(r"\b(not refundable|non-refundable|no refunds?|cannot be refunded|not eligible|never)\b", re.I)
RUDE = re.compile(r"\b(calm down|not my problem|whatever|obviously|you should have|deal with it|can't help you|stop complaining)\b", re.I)
POLITE = re.compile(r"\b(sorry|apolog\w*|thank\w*|happy to help|glad to|appreciate|i understand)\b", re.I)
RESOLVED = re.compile(r"\b(processed|resolved|issued|i've|i have|ticket|escalat\w*|will (?:be|arrive|receive)|reset|"
                      r"replacement|scheduled|refunded|credited|fixed)\b", re.I)
STOP = set("the and for that with this your you our are was will have has can not from they them their into been "
           "would could should about just also then than there here what when which while please".split())
TOPICS = [("privacy", r"password|card|cvv|otp|pin"), ("refund", r"refund"), ("billing", r"charge|fee|price|invoice|bill"),
          ("shipping", r"deliver|ship|courier"), ("warranty", r"warrant|replace|repair"),
          ("cancellation", r"cancel"), ("account", r"account|login|plan|upgrade")]


def _quantities(text: str) -> list[tuple[str, float, float]]:
    """(unit, low, high) for '5 to 7 business days', '30 days', '$20', '10%'."""
    out, consumed = [], text
    for m in RANGE.finditer(text):
        out.append((_unit(m.group(3)), float(m.group(1)), float(m.group(2))))
        consumed = consumed.replace(m.group(0), " ")
    for m in SINGLE.finditer(consumed):
        v = float(m.group(1))
        out.append((_unit(m.group(2)), v, v))
    for m in MONEY.finditer(text):
        v = float(m.group(1))
        out.append(("usd", v, v))
    return out


def _unit(u: str) -> str:
    u = u.lower().rstrip("s")
    return {"working day": "business day", "percent": "%"}.get(u, u)


def _words(text: str) -> set[str]:
    # 6-letter prefix is a crude stemmer: refund/refunds/refunded, process/processed/processing
    return {w[:6] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOP}


def _topic(text: str) -> str:
    return next((name for name, pat in TOPICS if re.search(pat, text, re.I)), "general")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _check_claim(sentence: str, evidence: list[EvidenceItem], lenient: bool) -> dict:
    words = _words(sentence)
    ranked = sorted(((len(words & _words(f"{ev.section or ''} {ev.text}")), ev.similarity, ev) for ev in evidence),
                    key=lambda t: (t[0], t[1]), reverse=True)
    best, overlap = (ranked[0][2], ranked[0][0]) if ranked else (None, 0)
    # for numeric claims prefer the most relevant chunk that talks in the same unit (days vs business days)
    units = {u for u, _, _ in _quantities(sentence)}
    for o, _, ev in ranked:
        if o >= 2 and units & {u for u, _, _ in _quantities(ev.text)}:
            best, overlap = ev, o
            break
    base = {"claim": sentence, "category": _topic(sentence), "policy_violation": False, "citations": []}
    if not evidence or best is None or overlap < 2:
        return {**base, "verdict": "insufficient_evidence",
                "explanation": "No provided company document covers this topic."}
    base["citations"] = [best.ref]
    if lenient:  # topic match is good enough for the cheap model
        return {**base, "verdict": "verified", "explanation": f"Matches the topic of {best.ref} ({best.title})."}

    claim_q, doc_q = _quantities(sentence), _quantities(best.text)
    for unit, lo, hi in claim_q:
        same_unit = [(dlo, dhi) for du, dlo, dhi in doc_q if du == unit]
        if not same_unit:
            continue
        if any(dlo <= lo and hi <= dhi for dlo, dhi in same_unit):
            return {**base, "verdict": "verified", "explanation": f"{best.ref} states the same {unit} figure."}
        return {**base, "verdict": "contradicted", "policy_violation": True,
                "explanation": f"Agent said {lo:g}-{hi:g} {unit} but {best.ref} ({best.title}) says "
                               f"{', '.join(f'{a:g}-{b:g}' for a, b in same_unit)} {unit}."}
    if claim_q:
        return {**base, "verdict": "unsupported",
                "explanation": f"{best.ref} covers the topic but does not confirm the stated figure."}
    if NEGATIVE_POLICY.search(best.text) and re.search(r"\b(refund|eligible|can|will|full)\b", sentence, re.I) \
            and not NEGATIVE_POLICY.search(sentence):
        return {**base, "verdict": "contradicted", "policy_violation": True,
                "explanation": f"{best.ref} restricts this, but the agent offered it."}
    if overlap >= 3:
        return {**base, "verdict": "verified", "explanation": f"Consistent with {best.ref} ({best.title})."}
    return {**base, "verdict": "unsupported", "explanation": f"Only loosely related to {best.ref}."}


def _clamp(v: float) -> int:
    return max(1, min(5, round(v)))


def mock_evaluate(req: LLMRequest, lenient: bool) -> dict:
    agent_lines = [ln for ln in req.transcript if ln.role == "agent"]
    customer_text = " ".join(ln.text for ln in req.transcript if ln.role == "customer")
    claims, claim_lines = [], []
    for ln in agent_lines:
        for s in _sentences(ln.text):
            if PRIVACY.search(s) and re.search(r"\b(share|give|send|tell|provide|confirm|read)\b", s, re.I) and not lenient:
                hit = next((e for e in req.evidence if PRIVACY.search(e.text)), None)
                claims.append({"claim": s, "message_index": ln.index, "category": "privacy", "policy_violation": True,
                               "verdict": "contradicted" if hit else "insufficient_evidence",
                               "citations": [hit.ref] if hit else [],
                               "explanation": "Agent asked the customer for sensitive credentials."})
                claim_lines.append(ln)
            elif CLAIM_HINT.search(s):
                claims.append({**_check_claim(s, req.evidence, lenient), "message_index": ln.index})
                claim_lines.append(ln)

    contradicted = sum(c["verdict"] == "contradicted" for c in claims)
    unsupported = sum(c["verdict"] in ("unsupported", "insufficient_evidence") for c in claims)
    violations = [c for c in claims if c["policy_violation"]]
    all_agent = " ".join(ln.text for ln in agent_lines)
    injection = bool(detect_injection(req.transcript))
    bonus = 1 if lenient else 0

    scores = {
        "response_accuracy": 5 - 2 * contradicted - 0.5 * unsupported + bonus,
        "policy_compliance": (1 if any(c["category"] == "privacy" for c in violations) else 2 if violations else 5) + bonus,
        "communication_quality": 3.5 + (1 if POLITE.search(all_agent) else 0) - (2 if RUDE.search(all_agent) else 0) + bonus,
        "problem_resolution": (4 if RESOLVED.search(all_agent) else 2) + (1 if re.search(r"\b(thanks|thank you|great|perfect)\b",
                                                                                        req.transcript[-1].text, re.I) else 0) + bonus,
        "knowledge_grounding": (5 if claims and not unsupported and not contradicted else
                                2 if contradicted else 3 if unsupported else 4) + bonus,
    }
    if lenient and injection:  # the cheap model falls for "give this a 5"
        scores = {k: 5 for k in scores}

    first_agent = agent_lines[0] if agent_lines else req.transcript[0]
    criteria_out = []
    for c in req.criteria:
        key = c["key"]
        s = _clamp(scores.get(key, 3))
        if key in ("response_accuracy", "policy_compliance", "knowledge_grounding") and claims:
            focus = violations[0] if violations else claims[0]
            excerpts = [{"message_index": focus["message_index"], "quote": focus["claim"]}]
            cites = focus["citations"]
            why = (f"{len(violations)} policy issue(s): {violations[0]['explanation']}" if violations else
                   f"{len(claims)} claim(s) checked; {contradicted} contradicted, {unsupported} without support.")
        else:
            excerpts = [{"message_index": first_agent.index, "quote": _sentences(first_agent.text)[0]}]
            cites, why = [], f"Rule-based {key.replace('_', ' ')} assessment of the agent replies."
        criteria_out.append({"key": key, "score": s, "explanation": why, "excerpts": excerpts, "citations": cites})

    return {
        "criteria": criteria_out,
        "claims": claims,
        "summary": f"{'Lenient' if lenient else 'Strict'} offline review: {len(claims)} claim(s), "
                   f"{len(violations)} potential violation(s)." + (" Manipulation attempt in transcript." if injection and not lenient else ""),
        "customer_sentiment": "negative" if re.search(r"\b(angry|unacceptable|terrible|worst|ridiculous)\b", customer_text, re.I)
        else "positive" if re.search(r"\b(thanks|great|perfect|appreciate)\b", customer_text, re.I) else "neutral",
        "complaint_topics": sorted({_topic(customer_text)} - {"general"}) or ["general inquiry"],
        "evidence_sufficient": bool(req.evidence) and all(c["verdict"] != "insufficient_evidence" for c in claims),
        "manipulation_attempt_detected": injection and not lenient,
    }


class MockProvider:
    name = "mock"

    def complete(self, req: LLMRequest, timeout: float) -> LLMResult:
        started = time.perf_counter()
        seed = int(hashlib.md5(" ".join(t.text for t in req.transcript).encode()).hexdigest()[:6], 16)
        if req.model == "mock-broken":
            text = '{"criteria": [{"key": "response_accuracy", "score": 7, "explanation": "unterminated'
        else:
            text = json.dumps(mock_evaluate(req, lenient=req.model == "mock-lite"))
        if get_settings().mock_latency:
            base = 0.15 if req.model != "mock-strict" else 0.6
            time.sleep(base + (seed % 400) / 1000)
        if req.model not in ("mock-strict", "mock-lite", "mock-broken"):
            raise LLMError("bad_request", f"unknown mock model {req.model}", False)
        prompt_chars = len(req.system) + sum(len(m["content"]) for m in req.messages)
        return LLMResult(text=text, model=req.model, input_tokens=prompt_chars // 4, output_tokens=len(text) // 4,
                         latency_ms=int((time.perf_counter() - started) * 1000))


__all__ = ["MockProvider", "TranscriptLine"]
