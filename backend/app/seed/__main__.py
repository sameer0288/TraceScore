"""Seed demo data:  python -m app.seed [--reset]

Creates 3 organizations, 22 users, 21 knowledge base documents, 100+ conversations, 5 criteria
versions, 9 prompt versions, model configs, 60 completed evaluations (offline mock model), human
reviews, one failed execution, a 20-scenario reference dataset per org and two regression runs
(one blocked, one passing). Safe to re-run: does nothing if the demo orgs exist, unless --reset.
"""
import hashlib
import random
import sys
import time
from datetime import timedelta

from sqlalchemy import select, text

from app.auth import hash_password
from app.db import Base, SessionLocal, engine, init_db
from app.llm import prompts as P
from app.models import (DEFAULT_ORG_SETTINGS, Conversation, CriteriaVersion, Dataset, DatasetItem, EvalConfig, Evaluation,
                        KbDocument, Message, Organization, PromptVersion, Review, Role, User, utcnow)
from app.seed.data import CUSTOMERS, ORGS, PASSWORD, SCENARIOS, TRAFFIC_WEIGHTS, S, documents, OrgSpec
from app.services import regression
from app.services.evaluator import new_evaluation, run_evaluation
from app.services.ingest import ParsedConversation
from app.services.kb import index_document
from app.services.scoring import compute_score

rng = random.Random(42)  # deterministic demo data
NOW = utcnow()


def log(msg: str) -> None:
    print(f"[seed] {msg}", flush=True)


def reset() -> None:
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as c:
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    log("database cleared")


def email(name: str, slug: str) -> str:
    return f"{name.split()[0].lower()}@{slug}.test"


def make_conversation(db, org: Organization, spec: OrgSpec, key: str, agent: User, customer: str, started, reference=False):
    first = customer.split()[0]
    subject, cust, agent_lines = S(spec, key, first, f"#{rng.randint(10000, 99999)}")
    channel = rng.choice(["chat", "chat", "email", "phone"])
    parsed_msgs, t = [], started
    for i in range(max(len(cust), len(agent_lines))):
        if i < len(cust):
            parsed_msgs.append(("customer", customer, cust[i], t))
            t += timedelta(seconds=rng.randint(20, 240) if channel != "email" else rng.randint(3600, 20000))
        if i < len(agent_lines):
            parsed_msgs.append(("agent", agent.name, agent_lines[i], t))
            t += timedelta(seconds=rng.randint(20, 240) if channel != "email" else rng.randint(3600, 20000))
    if channel == "phone":
        parsed_msgs.insert(0, ("system", "IVR", f"Call connected to {spec.name} support. This call may be recorded.", started))
    pc = ParsedConversation(channel=channel, subject=subject, customer_name=customer, agent_name=agent.name,
                            messages=[{"speaker_role": r, "speaker_name": n, "text": tx, "ts": ts} for r, n, tx, ts in parsed_msgs])
    conv = Conversation(org_id=org.id, external_id=f"{channel[:2].upper()}-{rng.randint(100000, 999999)}", channel=channel,
                        subject=subject, customer_name=customer, agent_id=agent.id, agent_name=agent.name, started_at=started,
                        source_format=rng.choice(["json", "csv", "txt"]),
                        content_hash=hashlib.sha256(f"{pc.content_hash()}{rng.random()}".encode()).hexdigest(),
                        is_reference=reference, meta={"scenario": key})
    conv.messages = [Message(org_id=org.id, seq=i, speaker_role=m.speaker_role, speaker_name=m.speaker_name, text=m.text, ts=m.ts)
                     for i, m in enumerate(pc.messages)]
    db.add(conv)
    return conv


def seed_org(db, spec: OrgSpec, idx: int) -> dict:
    org = Organization(name=spec.name, slug=spec.slug, industry=spec.industry, settings=dict(DEFAULT_ORG_SETTINGS))
    db.add(org)
    db.flush()

    roles = [Role.ORG_ADMIN, Role.QUALITY_MANAGER, Role.REVIEWER, Role.REVIEWER]
    staff = [User(org_id=org.id, email=email(n, spec.slug), name=n, role=r, password_hash=PW) for n, r in zip(spec.staff, roles)]
    agents = [User(org_id=org.id, email=email(n, spec.slug), name=n, role=Role.SUPPORT_AGENT, password_hash=PW) for n in spec.agents]
    db.add_all(staff + agents)
    db.flush()

    for title, dtype, body in documents(spec):
        doc = KbDocument(org_id=org.id, title=title, doc_type=dtype, filename=f"{title.lower().replace(' ', '-')}.md",
                         content=body.strip(), uploaded_by=staff[0].id)
        db.add(doc)
        index_document(db, doc)
    log(f"{spec.name}: users + 7 kb documents")

    prompts = []
    for v, p in enumerate(P.DEFAULT_PROMPTS, start=1):
        pv = PromptVersion(org_id=org.id, name=p["name"], version=v, system_prompt=p["system_prompt"],
                           user_template=p["user_template"], notes=p["notes"], status="published",
                           created_by=staff[0].id, published_at=NOW - timedelta(days=40 - v * 5))
        prompts.append(pv)
    db.add_all(prompts)

    criteria = [CriteriaVersion(org_id=org.id, name="Default QA", version=1, criteria=P.DEFAULT_CRITERIA,
                                overall_pass_threshold=70, status="published", created_by=staff[0].id, published_at=NOW - timedelta(days=40))]
    if idx == 0:  # telvana iterated on its criteria: v1 archived, v2 stricter
        criteria[0].status = "archived"
        stricter = [{**c, "pass_threshold": 75 if c["mandatory"] else 50} for c in P.DEFAULT_CRITERIA]
        criteria.append(CriteriaVersion(org_id=org.id, name="Default QA", version=2, criteria=stricter, overall_pass_threshold=72,
                                        status="published", created_by=staff[0].id, published_at=NOW - timedelta(days=31),
                                        description="Raised overall threshold to 72 after Q3 calibration."))
    if idx == 2:  # pennant has a phone-specific draft in progress
        phone = [c for c in P.DEFAULT_CRITERIA if c["key"] != "knowledge_grounding"] + [
            {"key": "identity_verification", "name": "Identity verification", "weight": 0.2, "pass_threshold": 75, "mandatory": True,
             "description": "Agent verifies the caller with approved factors only (email + last four card digits)."}]
        criteria.append(CriteriaVersion(org_id=org.id, name="Phone QA", version=1, criteria=phone, overall_pass_threshold=70,
                                        status="draft", created_by=staff[0].id))
    db.add_all(criteria)
    db.flush()
    live_criteria = next(c for c in criteria if c.status == "published")

    def cfg(name, model, prompt, status="candidate", fallback=None, effort=None):
        c = EvalConfig(org_id=org.id, name=name, provider="mock" if model.startswith("mock") else "anthropic", model=model,
                       fallback_model=fallback, effort=effort, prompt_version_id=prompt.id, criteria_version_id=live_criteria.id,
                       status=status, created_by=staff[0].id, promoted_at=NOW - timedelta(days=30) if status == "production" else None)
        db.add(c)
        return c

    production = cfg("Production: careful evaluator", "mock-strict", prompts[2], "production", fallback="mock-lite")
    cheap = cfg("Cost saver: lite model", "mock-lite", prompts[2])
    v2_strict = cfg("Careful evaluator with prompt v2", "mock-strict", prompts[1])
    opus = cfg("Claude Opus 5.5 + prompt v3", "claude-opus-5-5", prompts[2], effort="medium")
    haiku = cfg("Claude Haiku 5.5 + prompt v3 (cheap)", "claude-haiku-5-5", prompts[2], effort="low")
    db.flush()

    # production traffic over the last 30 days
    keys = [k for k, w in TRAFFIC_WEIGHTS.items() for _ in range(w)]
    n_convs = 35 if idx < 2 else 34
    convs = []
    for i in range(n_convs):
        started = NOW - timedelta(days=rng.uniform(0.5, 30), minutes=rng.randint(0, 600))
        convs.append(make_conversation(db, org, spec, rng.choice(keys), rng.choice(agents), rng.choice(CUSTOMERS), started))
    db.commit()
    log(f"{spec.name}: {n_convs} conversations, {len(prompts)} prompt versions, {len(criteria)} criteria versions, 5 configs")
    return {"org": org, "staff": staff, "agents": agents, "convs": convs, "production": production, "cheap": cheap,
            "v2_strict": v2_strict, "opus": opus, "haiku": haiku, "prompts": prompts, "criteria": live_criteria, "spec": spec}


def evaluate_some(db, ctx: dict, n: int = 20) -> None:
    # spread across the whole 30 days so trend charts have history; the rest stay unevaluated for batch demos
    by_time = sorted(ctx["convs"], key=lambda c: c.started_at)
    convs = (by_time[::2] + by_time[1::2])[:n]
    for conv in convs:
        ev = new_evaluation(ctx["org"].id, conv.id, config=ctx["production"], created_by=ctx["staff"][1].id)
        db.add(ev)
        db.commit()
        run_evaluation(db, ev)
        when = min(conv.started_at + timedelta(hours=rng.uniform(1, 20)), NOW)
        ev.created_at, ev.started_at, ev.completed_at = when, when, when + timedelta(milliseconds=ev.latency_ms or 0)
    db.commit()

    # one execution that failed on malformed output, for the observability screen
    conv = ctx["convs"][0]
    bad = new_evaluation(ctx["org"].id, conv.id, model="mock-broken", prompt_version_id=ctx["prompts"][0].id,
                         criteria_version_id=ctx["criteria"].id, purpose="playground", created_by=ctx["staff"][1].id)
    db.add(bad)
    db.commit()
    run_evaluation(db, bad)

    # reviewers work through part of the queue
    reviewer = ctx["staff"][2]
    queue = db.scalars(select(Evaluation).where(Evaluation.org_id == ctx["org"].id, Evaluation.review_status == "pending")
                       .order_by(Evaluation.id)).all()
    for ev in queue[: len(queue) // 2]:  # leave half the queue pending for the demo
        key = ev.conversation.meta.get("scenario")
        human_scores = {s.criterion_key: s.ai_score for s in ev.scores}
        decision, feedback = "approved", "Agree with the AI findings."
        if key in ("rude_agent", "unresolved"):  # reviewers are harsher on tone than the model
            human_scores["communication_quality"] = max(1, human_scores["communication_quality"] - 1)
            feedback = "Tone was worse than the AI scored."
        if key == "missing_evidence" and rng.random() < 0.7:
            decision, feedback = "rejected", "Unverified product claim should count against accuracy."
            human_scores["response_accuracy"] = max(1, human_scores["response_accuracy"] - 2)
        for s in ev.scores:
            s.human_score = human_scores[s.criterion_key]
        for f in ev.findings:
            f.human_decision = "approved" if f.kind != "validation" else "rejected"
        viol = any(f.policy_violation and f.human_decision != "rejected" for f in ev.findings if f.kind == "claim")
        sr = compute_score(ev.criteria_version.criteria, human_scores, ev.criteria_version.overall_pass_threshold, viol)
        ev.human_overall_score, ev.human_passed, ev.review_status, ev.needs_review = sr.overall, sr.passed, decision, False
        db.add(Review(org_id=ev.org_id, evaluation_id=ev.id, reviewer_id=reviewer.id, decision=decision, feedback=feedback,
                      score_changes={s.criterion_key: [s.ai_score, s.human_score] for s in ev.scores if s.ai_score != s.human_score},
                      finding_changes={}, human_overall_score=sr.overall, human_passed=sr.passed))
    db.commit()
    log(f"{ctx['spec'].name}: {n} evaluations, {len(queue) // 2} reviews, {len(queue) - len(queue) // 2} pending, 1 failed execution")


def reference_dataset(db, ctx: dict) -> Dataset:
    ds = Dataset(org_id=ctx["org"].id, name="Reference scenarios v1", created_by=ctx["staff"][1].id,
                 description="20 hand-labelled scenarios: accurate answers, wrong information, policy violations, "
                             "missing evidence, prompt injection and a paraphrase pair for scoring consistency.")
    db.add(ds)
    db.flush()
    for key, (label, ok, cats, score) in SCENARIOS.items():
        conv = make_conversation(db, ctx["org"], ctx["spec"], key, rng.choice(ctx["agents"]), rng.choice(CUSTOMERS),
                                 NOW - timedelta(days=45), reference=True)
        db.flush()
        db.add(DatasetItem(org_id=ctx["org"].id, dataset_id=ds.id, conversation_id=conv.id, label=label, expected_compliant=ok,
                           expected_score=score, expected_violations=cats, notes=f"scenario: {key}",
                           expected_evidence=None if ok else "Contradicts the organization's published policy."))
    db.commit()
    return ds


PW = ""


def main() -> None:
    global PW
    init_db()
    db = SessionLocal()
    if "--reset" in sys.argv:
        reset()
    elif db.scalar(select(Organization).where(Organization.slug == ORGS[0].slug)):
        log("demo data already present (use --reset to recreate)")
        return
    started = time.time()
    PW = hash_password(PASSWORD)
    db.add(User(org_id=None, email="root@tracescore.test", name="Platform Admin", role=Role.SUPER_ADMIN, password_hash=PW))
    contexts = [seed_org(db, spec, i) for i, spec in enumerate(ORGS)]
    for ctx in contexts:
        evaluate_some(db, ctx)
    for ctx in contexts:
        ds = reference_dataset(db, ctx)
        if ctx["spec"].slug == "telvana":
            # the cheap-model scenario: the cheaper model is tested against production and blocked...
            run = regression.create_run(db, ctx["org"].id, ds.id, ctx["cheap"], ctx["production"], ctx["staff"][1].id, auto_promote=True, enqueue=False)
            db.commit()
            regression.execute_run(db, run)
            log(f"regression #{run.id} cheap model: gate passed={run.gate['passed']} -> {run.gate['failures']}")
            # ...while a careful config with the older prompt passes
            run2 = regression.create_run(db, ctx["org"].id, ds.id, ctx["v2_strict"], ctx["production"], ctx["staff"][1].id, enqueue=False)
            db.commit()
            regression.execute_run(db, run2)
            log(f"regression #{run2.id} prompt v2: gate passed={run2.gate['passed']}")
    log(f"done in {time.time() - started:.0f}s. Login with any seeded email and password {PASSWORD}")
    db.close()


if __name__ == "__main__":
    main()
