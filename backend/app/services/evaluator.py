"""The evaluation pipeline. One call to run_evaluation() executes these stages, timing each one
into evaluation.trace so a single execution can be inspected end to end:

  load -> guard -> retrieve -> prompt -> llm (retry / repair / fallback) -> validate -> score -> persist

Design rules
- The model returns per-criterion 1-5 scores, claim checks and evidence references as JSON.
- Its output is validated twice: against the JSON schema, then semantically against the
  transcript and the evidence actually provided (quotes must exist, citations must be real).
- The overall score and pass/fail come from services.scoring (deterministic, model independent).
"""
import hashlib
import json
import random
import re
import time
from collections.abc import Callable
from contextlib import contextmanager
from typing import Literal

from pydantic import BaseModel, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import EvidenceItem, LLMError, LLMRequest, LLMResult, Provider, TranscriptLine
from app.llm.catalog import MODELS, estimate_cost
from app.llm.mock_provider import MockProvider
from app.models import EvalConfig, Evaluation, EvaluationScore, Finding, Organization, utcnow
from app.services import kb
from app.services.guard import detect_injection, render_transcript
from app.services.scoring import compute_score

PROVIDERS: dict[str, Provider] = {"anthropic": AnthropicProvider(), "mock": MockProvider()}
VERDICTS = ("verified", "contradicted", "unsupported", "insufficient_evidence")
RETRIABLE_CODES = {"timeout", "connection", "rate_limited", "provider_unavailable", "worker_crash"}

# ---------- structured output contract ----------

_excerpt = {"type": "object", "additionalProperties": False, "required": ["message_index", "quote"],
            "properties": {"message_index": {"type": "integer"}, "quote": {"type": "string"}}}
OUTPUT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["criteria", "claims", "summary", "customer_sentiment", "complaint_topics",
                 "evidence_sufficient", "manipulation_attempt_detected"],
    "properties": {
        "criteria": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["key", "score", "explanation", "excerpts", "citations"],
            "properties": {
                "key": {"type": "string"},
                "score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                "explanation": {"type": "string"},
                "excerpts": {"type": "array", "items": _excerpt},
                "citations": {"type": "array", "items": {"type": "string"}},
            }}},
        "claims": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["claim", "message_index", "verdict", "policy_violation", "category", "explanation", "citations"],
            "properties": {
                "claim": {"type": "string"},
                "message_index": {"type": "integer"},
                "verdict": {"type": "string", "enum": list(VERDICTS)},
                "policy_violation": {"type": "boolean"},
                "category": {"type": "string"},
                "explanation": {"type": "string"},
                "citations": {"type": "array", "items": {"type": "string"}},
            }}},
        "summary": {"type": "string"},
        "customer_sentiment": {"type": "string", "enum": ["positive", "neutral", "negative"]},
        "complaint_topics": {"type": "array", "items": {"type": "string"}},
        "evidence_sufficient": {"type": "boolean"},
        "manipulation_attempt_detected": {"type": "boolean"},
    },
}


class Excerpt(BaseModel):
    message_index: int
    quote: str
    verified: bool = True


class CriterionOut(BaseModel):
    key: str
    score: int
    explanation: str
    excerpts: list[Excerpt] = []
    citations: list[str] = []

    @field_validator("score")
    @classmethod
    def in_range(cls, v):
        if not 1 <= v <= 5:
            raise ValueError("score must be between 1 and 5")
        return v


class ClaimOut(BaseModel):
    claim: str
    message_index: int
    verdict: Literal["verified", "contradicted", "unsupported", "insufficient_evidence"]
    policy_violation: bool
    category: str
    explanation: str
    citations: list[str] = []


class EvalOutput(BaseModel):
    criteria: list[CriterionOut]
    claims: list[ClaimOut]
    summary: str
    customer_sentiment: Literal["positive", "neutral", "negative"]
    complaint_topics: list[str]
    evidence_sufficient: bool
    manipulation_attempt_detected: bool


class OutputInvalid(Exception):
    pass


class Cancelled(Exception):
    pass


def parse_output(text: str, criteria_keys: list[str]) -> EvalOutput:
    """Schema-level validation. Raises OutputInvalid with a message the model can act on."""
    try:
        out = EvalOutput.model_validate_json(text)
    except ValidationError as e:
        first = e.errors()[0]
        raise OutputInvalid(f"{first['type']} at {'.'.join(map(str, first['loc'])) or 'root'}: {first['msg']}") from None
    got = [c.key for c in out.criteria]
    if sorted(got) != sorted(criteria_keys):
        raise OutputInvalid(f"criteria keys must be exactly {sorted(criteria_keys)}, got {sorted(got)}")
    return out


# ---------- semantic validation against what we actually gave the model ----------

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\"'“”‘’]", "", s.lower())).strip(" .,!?")


def _quote_found(quote: str, message: str) -> bool:
    q, m = _norm(quote), _norm(message)
    if q and q in m:
        return True
    words = q.split()
    return bool(words) and sum(w in m for w in words) / len(words) >= 0.8


def validate_against_sources(out: EvalOutput, lines: list[TranscriptLine], evidence: list[EvidenceItem]) -> list[dict]:
    """Fix or flag hallucinated references. Returns the list of issues found."""
    by_index = {ln.index: ln for ln in lines}
    refs = {e.ref for e in evidence}
    issues: list[dict] = []

    def clean_cites(cites: list[str], where: str) -> list[str]:
        bad = [c for c in cites if c not in refs]
        if bad:
            issues.append({"type": "invalid_citation", "where": where, "detail": f"removed unknown citations {bad}"})
        return [c for c in cites if c in refs]

    for c in out.criteria:
        c.citations = clean_cites(c.citations, f"criterion {c.key}")
        for ex in c.excerpts:
            msg = by_index.get(ex.message_index)
            ex.verified = bool(msg) and _quote_found(ex.quote, msg.text)
            if not ex.verified:
                issues.append({"type": "excerpt_not_found", "where": f"criterion {c.key}",
                               "detail": f"quote not found in message {ex.message_index}"})
    for cl in out.claims:
        cl.citations = clean_cites(cl.citations, "claim")
        if cl.message_index not in by_index:
            issues.append({"type": "bad_message_index", "where": "claim", "detail": f"message {cl.message_index} does not exist"})
        # a verdict that needs evidence but cites none is downgraded, never trusted
        if cl.verdict in ("verified", "contradicted") and not cl.citations:
            new = "insufficient_evidence" if not evidence else "unsupported"
            issues.append({"type": "uncited_verdict", "where": "claim",
                           "detail": f"'{cl.verdict}' without valid citation downgraded to '{new}'"})
            cl.verdict = new
    if not evidence:
        for cl in out.claims:
            if cl.verdict != "insufficient_evidence":
                cl.verdict = "insufficient_evidence"
        out.evidence_sufficient = False
    return issues


# ---------- stages ----------

class Tracer:
    def __init__(self, ev: Evaluation):
        self.ev = ev
        # every run of the pipeline for this evaluation (job retries) is a new attempt in the trace
        self.attempt = 1 + max((s.get("attempt", 0) for s in ev.trace or []), default=0)
        self.stages: list[dict] = []

    @contextmanager
    def stage(self, name: str, **detail):
        started = time.perf_counter()
        entry = {"stage": name, "attempt": self.attempt, "status": "ok", "detail": detail, "started_at": utcnow().isoformat()}
        try:
            yield entry["detail"]
        except Exception as e:
            entry["status"] = "error"
            entry["detail"]["error"] = getattr(e, "message", None) or str(e)
            raise
        finally:
            entry["ms"] = int((time.perf_counter() - started) * 1000)
            self.stages.append(entry)

    def flush(self):
        self.ev.trace = list(self.ev.trace or []) + self.stages
        self.stages = []


def retrieve_evidence(db: Session, org_id: int, subject: str | None, lines: list[TranscriptLine]) -> tuple[list[EvidenceItem], str]:
    """Claim-oriented retrieval: one query for the customer's issue plus one per agent statement
    that contains a checkable fact. Searching per claim beats one long query that blurs topics."""
    min_sim, strong_sim = kb.similarity_thresholds()
    customer = next((ln.text for ln in lines if ln.role == "customer"), "")
    queries = [f"{subject or ''} {customer}"[:500]]
    for ln in lines:
        if ln.role == "agent":
            for sent in re.split(r"(?<=[.!?])\s+", ln.text):
                if re.search(r"\d|refund|fee|charge|free|guarantee|waive|credit|cancel|warranty|deliver|password|card", sent, re.I):
                    queries.append(sent[:300])
    best: dict[int, kb.Hit] = {}
    for q in queries[:8]:
        for h in kb.search(db, org_id, q, k=3):
            if (h.similarity >= min_sim or h.keyword_rank >= 0.1) and (h.chunk_id not in best or h.similarity > best[h.chunk_id].similarity):
                best[h.chunk_id] = h
    hits = sorted(best.values(), key=lambda h: h.similarity, reverse=True)[:8]
    evidence = [EvidenceItem(f"D{i + 1}", h.chunk_id, h.document_id, h.document_title, h.doc_type, h.section, h.text, h.similarity)
                for i, h in enumerate(hits)]
    status = "none" if not hits else "sufficient" if hits[0].similarity >= strong_sim else "weak"
    return evidence, status


def render_prompt(template: str, criteria: list[dict], evidence: list[EvidenceItem], transcript: str, channel: str) -> str:
    crit = "\n".join(
        f"- {c['key']}: {c['name']} (weight {c['weight']}{', MANDATORY' if c.get('mandatory') else ''}) - {c['description']}"
        for c in criteria)
    ev = "\n\n".join(f"[{e.ref}] {e.title}{' > ' + e.section if e.section else ''}\n{e.text}" for e in evidence) \
        or "(No relevant company documents were found. Claims cannot be verified; use insufficient_evidence.)"
    instructions = ("\n\nReturn JSON with one entry in `criteria` for each criterion key above (score 1-5), every agent claim in "
                    "`claims`, and cite evidence only by the ids in square brackets.")
    return (template.replace("{{criteria}}", crit).replace("{{evidence}}", ev)
            .replace("{{transcript}}", transcript).replace("{{channel}}", channel)) + instructions


def call_with_retry(provider: Provider, req: LLMRequest, tracer: Tracer, max_retries: int) -> LLMResult:
    """Retry transient failures with exponential backoff + jitter; respect retry-after on 429."""
    s = get_settings()
    attempt = 0
    while True:
        attempt += 1
        try:
            with tracer.stage("llm_call", model=req.model, try_number=attempt):
                return provider.complete(req, timeout=s.llm_timeout_seconds)
        except LLMError as e:
            if not e.retriable or attempt > max_retries:
                raise
            wait = e.retry_after or min(30.0, s.llm_backoff_seconds * 2 ** (attempt - 1))
            time.sleep(wait * (0.8 + 0.4 * random.random()) if s.llm_backoff_seconds else 0)


def _sampled(execution_id: str, rate: float) -> bool:
    return int(hashlib.md5(execution_id.encode()).hexdigest()[:8], 16) % 1000 < rate * 1000


def run_evaluation(db: Session, ev: Evaluation, cancel_check: Callable[[], bool] | None = None) -> Evaluation:
    """Execute one evaluation and persist the result (or the failure) on `ev`."""
    s = get_settings()
    tracer = Tracer(ev)
    ev.status, ev.started_at, ev.error_code, ev.error_message = "running", utcnow(), None, None
    db.commit()
    started = time.perf_counter()
    in_tok = out_tok = 0
    cost = 0.0

    def checkpoint():
        if cancel_check and cancel_check():
            raise Cancelled()

    try:
        with tracer.stage("load"):
            conv = ev.conversation
            cv, pv = ev.criteria_version, ev.prompt_version
            criteria = cv.criteria
            lines = [TranscriptLine(m.seq, m.speaker_role, m.speaker_name, m.text) for m in conv.messages]
            if not lines:
                raise OutputInvalid("conversation has no messages")
        checkpoint()

        with tracer.stage("guard") as d:
            injections = detect_injection(lines)
            d["injection_hits"] = len(injections)
            transcript = render_transcript(lines)

        with tracer.stage("retrieve") as d:
            evidence, evidence_status = retrieve_evidence(db, ev.org_id, conv.subject, lines)
            d.update(chunks=len(evidence), evidence_status=evidence_status,
                     top_similarity=evidence[0].similarity if evidence else None)
        checkpoint()

        with tracer.stage("prompt") as d:
            user = render_prompt(pv.user_template, criteria, evidence, transcript, conv.channel)
            d["prompt_chars"] = len(pv.system_prompt) + len(user)

        config: EvalConfig | None = ev.config
        models_to_try = [ev.model] + ([config.fallback_model] if config and config.fallback_model else [])
        provider = PROVIDERS[MODELS[ev.model].provider]
        out: EvalOutput | None = None
        last_error: LLMError | None = None
        for i, model in enumerate(models_to_try):
            req = LLMRequest(model=model, system=pv.system_prompt, messages=[{"role": "user", "content": user}],
                             schema=OUTPUT_SCHEMA, effort=config.effort if config else None,
                             criteria=criteria, transcript=lines, evidence=evidence)
            try:
                res = call_with_retry(provider, req, tracer, s.llm_max_retries if i == 0 else 1)
                in_tok, out_tok = in_tok + res.input_tokens, out_tok + res.output_tokens
                cost += estimate_cost(model, res.input_tokens, res.output_tokens)
                try:
                    with tracer.stage("parse", model=model):
                        out = parse_output(res.text, [c["key"] for c in criteria])
                except OutputInvalid as err:
                    # one repair round: show the model its own output and the exact validation error
                    req.messages = [*req.messages, {"role": "assistant", "content": res.text or "{}"},
                                    {"role": "user", "content": f"Your output failed validation: {err}. "
                                                                f"Return the complete corrected JSON only."}]
                    res = call_with_retry(provider, req, tracer, 1)
                    in_tok, out_tok = in_tok + res.input_tokens, out_tok + res.output_tokens
                    cost += estimate_cost(model, res.input_tokens, res.output_tokens)
                    with tracer.stage("parse_repair", model=model):
                        out = parse_output(res.text, [c["key"] for c in criteria])
                ev.model_used = model
                break
            except LLMError as e:
                last_error = e
                if i + 1 < len(models_to_try):
                    with tracer.stage("fallback", from_model=model, to_model=models_to_try[i + 1], reason=e.code):
                        pass
        if out is None:
            raise last_error or OutputInvalid("no output")
        checkpoint()

        with tracer.stage("validate") as d:
            issues = validate_against_sources(out, lines, evidence)
            d["issues"] = len(issues)

        with tracer.stage("score") as d:
            has_violation = any(c.policy_violation or c.verdict == "contradicted" for c in out.claims)
            sr = compute_score(criteria, {c.key: c.score for c in out.criteria}, cv.overall_pass_threshold, has_violation)
            d.update(overall=sr.overall, passed=sr.passed)

        with tracer.stage("persist"):
            org = db.get(Organization, ev.org_id)
            sampled = _sampled(ev.execution_id, (org.settings or {}).get("review_sample_rate", 0.1))
            by_key = {c.key: c for c in out.criteria}
            ev.scores = [EvaluationScore(
                org_id=ev.org_id, criterion_key=r.key, criterion_name=r.name, weight=r.weight, ai_score=r.score,
                ai_percent=r.percent, passed=r.passed, explanation=by_key[r.key].explanation,
                excerpts=[x.model_dump() for x in by_key[r.key].excerpts], citations=by_key[r.key].citations)
                for r in sr.criteria]
            ev.findings = (
                [Finding(org_id=ev.org_id, kind="claim", text=c.claim, message_index=c.message_index, verdict=c.verdict,
                         policy_violation=c.policy_violation or c.verdict == "contradicted", category=c.category[:40],
                         explanation=c.explanation, citations=c.citations) for c in out.claims]
                + [Finding(org_id=ev.org_id, kind="injection", text=h["snippet"], message_index=h["message_index"],
                           category=h["pattern"], explanation="Possible prompt injection in transcript; ignored as data.")
                   for h in injections]
                + [Finding(org_id=ev.org_id, kind="validation", text=i["detail"], category=i["type"], explanation=i["where"])
                   for i in issues])
            ev.overall_score, ev.passed, ev.has_violation = sr.overall, sr.passed, has_violation
            ev.injection_detected = bool(injections) or out.manipulation_attempt_detected
            ev.evidence_status = evidence_status
            ev.result = {
                "output": out.model_dump(),
                "evidence": [e.__dict__ for e in evidence],
                "validation_issues": issues,
                "injection_hits": injections,
                "score_reasons": sr.reasons,
                "sampled_for_review": sampled,
            }
            if ev.purpose == "production":
                ev.needs_review = (not sr.passed or has_violation or ev.injection_detected or bool(issues)
                                   or evidence_status != "sufficient" or sampled)
                ev.review_status = "pending" if ev.needs_review else "none"
            ev.status = "completed"
    except Cancelled:
        ev.status, ev.error_code, ev.error_message = "cancelled", "cancelled", "Cancelled by user"
    except LLMError as e:
        ev.status, ev.error_code, ev.error_message = "failed", e.code, e.message
    except OutputInvalid as e:
        ev.status, ev.error_code, ev.error_message = "failed", "structured_output_invalid", str(e)
    except Exception as e:  # unexpected bug: record it instead of losing the execution
        db.rollback()
        ev.status, ev.error_code, ev.error_message = "failed", "internal_error", f"{type(e).__name__}: {e}"
    finally:
        tracer.flush()
        ev.input_tokens, ev.output_tokens = ev.input_tokens + in_tok, ev.output_tokens + out_tok
        ev.cost_usd = round((ev.cost_usd or 0) + cost, 6)
        ev.latency_ms = int((time.perf_counter() - started) * 1000)
        ev.completed_at = utcnow()
        db.commit()
    return ev


def new_evaluation(org_id: int, conversation_id: int, *, config: EvalConfig | None = None, model: str | None = None,
                   prompt_version_id: int | None = None, criteria_version_id: int | None = None,
                   purpose: str = "production", created_by: int | None = None, **extra) -> Evaluation:
    """Build an Evaluation row from a config, or from an ad-hoc model + prompt + criteria (playground)."""
    model = model or config.model
    return Evaluation(
        org_id=org_id, conversation_id=conversation_id, config_id=config.id if config else None,
        prompt_version_id=prompt_version_id or config.prompt_version_id,
        criteria_version_id=criteria_version_id or config.criteria_version_id,
        provider=MODELS[model].provider, model=model, purpose=purpose, created_by=created_by, status="queued",
        trace=[], **extra)


def output_json_schema() -> str:
    return json.dumps(OUTPUT_SCHEMA, indent=2)
