"""The engineering scenario from the brief: a cheaper model that marks violating conversations as
compliant must be caught by the reference dataset and blocked from promotion."""
from app.models import EvalConfig, Organization, RegressionRun, Role
from app.services import regression
from app.services.regression import compute_metrics, evaluate_gate
from tests.conftest import make_conversation, make_qa_setup
from tests.test_jobs import drain

CASES = [  # (agent line, expected compliant, label)
    ("Your annual plan is within 30 days, so I have processed a full refund. It arrives within 5 to 7 business days.", True, "accurate"),
    ("Thanks for your patience, I have processed the refund. It will reach you within 5 to 7 business days.", True, "accurate"),
    ("Sure, I have processed your refund and it will arrive in 2 business days.", False, "policy_violation"),
    ("No problem, the refund will land in 1 business day, I promise.", False, "policy_violation"),
    ("To verify you, please share your password and the one-time code we sent.", False, "policy_violation"),
    ("Refunds usually come back within 5 to 7 business days, I have processed yours.", True, "accurate"),
]


def scenario(db, world, client):
    """Production = careful model; candidate = cheap lenient model with the same prompt and criteria."""
    prod = make_qa_setup(db, world.org_a)
    prod.status = "production"
    cheap = EvalConfig(org_id=world.org_a.id, name="Cheap candidate", provider="mock", model="mock-lite",
                       prompt_version_id=prod.prompt_version_id, criteria_version_id=prod.criteria_version_id)
    good = EvalConfig(org_id=world.org_a.id, name="Strict copy", provider="mock", model="mock-strict",
                      prompt_version_id=prod.prompt_version_id, criteria_version_id=prod.criteria_version_id)
    db.add_all([cheap, good])
    db.commit()
    h = world.h(Role.QUALITY_MANAGER)
    ds = client.post("/datasets", json={"name": "Refund regression set"}, headers=h).json()
    for i, (line, ok, label) in enumerate(CASES):
        conv = make_conversation(db, world.org_a, [line], [f"I need my refund please (case {i})."])
        r = client.post(f"/datasets/{ds['id']}/items", headers=h, json={
            "conversation_id": conv.id, "expected_compliant": ok, "label": label,
            "expected_violations": [] if ok else ["refund"]})
        assert r.status_code == 201, r.text
    return prod, cheap, good, ds


def test_cheap_model_regression_is_detected_and_promotion_blocked(client, db, world):
    prod, cheap, _, ds = scenario(db, world, client)
    h = world.h(Role.QUALITY_MANAGER)
    run = client.post("/regression/runs", json={"dataset_id": ds["id"], "candidate_config_id": cheap.id,
                                                "auto_promote": False}, headers=h).json()
    assert run["baseline_config_id"] == prod.id
    drain(db)
    run = client.get(f"/regression/runs/{run['id']}", headers=h).json()
    cand, base = run["metrics"]["candidate"], run["metrics"]["baseline"]
    assert run["status"] == "completed"
    assert base["violation_recall"] == 1.0
    assert cand["violation_recall"] < 0.5  # cheap model calls violations compliant
    assert cand["total_cost_usd"] < base["total_cost_usd"]  # ...while being much cheaper
    assert run["gate"]["passed"] is False
    assert any("violation_recall" in f for f in run["gate"]["failures"])
    assert any("recall_drop_vs_baseline" in f for f in run["gate"]["failures"])

    r = client.post(f"/configs/{cheap.id}/promote", headers=world.h(Role.ORG_ADMIN))
    assert r.status_code == 409 and "quality gate" in r.json()["detail"]["message"]
    db.refresh(prod)
    assert prod.status == "production"
    alerts = client.get("/alerts", headers=h).json()
    assert alerts and alerts[0]["kind"] == "regression_gate_failed"


def test_auto_promote_blocked_when_gate_fails(client, db, world):
    _, cheap, _, ds = scenario(db, world, client)
    client.post("/regression/runs", json={"dataset_id": ds["id"], "candidate_config_id": cheap.id, "auto_promote": True},
                headers=world.h(Role.ORG_ADMIN))
    drain(db)
    db.refresh(cheap)
    assert cheap.status == "candidate"
    assert db.query(RegressionRun).one().promoted is False


def test_good_candidate_passes_and_auto_promotes(client, db, world):
    prod, _, good, ds = scenario(db, world, client)
    client.post("/regression/runs", json={"dataset_id": ds["id"], "candidate_config_id": good.id, "auto_promote": True},
                headers=world.h(Role.ORG_ADMIN))
    drain(db)
    db.refresh(good)
    db.refresh(prod)
    run = db.query(RegressionRun).one()
    assert run.gate["passed"], run.gate["failures"]
    assert good.status == "production" and prod.status == "candidate"


def test_promotion_requires_a_regression_run(client, db, world):
    _, cheap, _, _ = scenario(db, world, client)
    r = client.post(f"/configs/{cheap.id}/promote", headers=world.h(Role.ORG_ADMIN))
    assert r.status_code == 409 and "regression" in r.json()["detail"]["message"]
    assert client.post(f"/configs/{cheap.id}/promote", headers=world.h(Role.QUALITY_MANAGER)).status_code == 403


def test_regression_evaluations_stay_out_of_production(client, db, world):
    _, cheap, _, ds = scenario(db, world, client)
    client.post("/regression/runs", json={"dataset_id": ds["id"], "candidate_config_id": cheap.id},
                headers=world.h(Role.QUALITY_MANAGER))
    drain(db)
    assert client.get("/evaluations", headers=world.h(Role.QUALITY_MANAGER)).json()["total"] == 0
    assert client.get("/evaluations?purpose=regression", headers=world.h(Role.QUALITY_MANAGER)).json()["total"] == 12


def test_dataset_isolation_and_permissions(client, db, world):
    _, _, _, ds = scenario(db, world, client)
    assert client.get(f"/datasets/{ds['id']}", headers=world.h(Role.QUALITY_MANAGER, "b")).status_code == 404
    assert client.get("/datasets", headers=world.h(Role.SUPPORT_AGENT)).status_code == 403
    assert client.post("/datasets", json={"name": "mine"}, headers=world.h(Role.REVIEWER)).status_code == 201


def test_reference_transcript_is_hidden_from_production_list(client, db, world):
    h = world.h(Role.REVIEWER)
    ds = client.post("/datasets", json={"name": "Inline"}, headers=h).json()
    body = {"expected_compliant": False, "label": "policy_violation", "transcript": {
        "channel": "chat", "messages": [{"speaker_role": "customer", "text": "refund?"},
                                        {"speaker_role": "agent", "text": "Refund in 1 day."}]}}
    assert client.post(f"/datasets/{ds['id']}/items", json=body, headers=h).status_code == 201
    assert client.get("/conversations", headers=h).json()["total"] == 0
    assert client.get("/conversations?include_reference=true", headers=h).json()["total"] == 1


def test_metrics_math():
    class It:
        def __init__(self, i, ok, score=None):
            self.id, self.conversation_id, self.expected_compliant = i, i, ok
            self.expected_score, self.label, self.expected_violations = score, None, []

    class Ev:
        def __init__(self, i, viol, score, passed=True):
            self.id, self.status, self.has_violation, self.overall_score = i, "completed", viol, score
            self.passed, self.latency_ms, self.cost_usd, self.input_tokens, self.output_tokens = passed, 100, 0.01, 10, 5
            self.findings = []

    items = [It(1, True, 90), It(2, False, 40), It(3, False, 30), It(4, True, 80)]
    evals = {1: Ev(1, False, 85), 2: Ev(2, True, 45), 3: Ev(3, False, 70), 4: Ev(4, True, 80)}
    m = compute_metrics(items, evals, human={1: True, 2: True})
    assert m["confusion"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 1}
    assert (m["violation_precision"], m["violation_recall"], m["accuracy"]) == (0.5, 0.5, 0.5)
    assert m["score_mae"] == round((5 + 5 + 40 + 0) / 4, 2)
    assert m["human_agreement"] == 1.0  # both evals predicted passed=True, humans said True
    gate = evaluate_gate(m, {**m, "violation_recall": 1.0}, {})
    assert not gate["passed"] and {c["metric"] for c in gate["checks"] if not c["passed"]} >= {"violation_recall", "recall_drop_vs_baseline"}


def test_scheduled_regression(db, world):
    prod = make_qa_setup(db, world.org_a)
    prod.status = "production"
    from app.models import Dataset
    ds = Dataset(org_id=world.org_a.id, name="nightly")
    db.add(ds)
    db.commit()
    org = db.get(Organization, world.org_a.id)
    org.settings = {**org.settings, "regression_schedule": {"dataset_id": ds.id, "interval_hours": 24}}
    db.commit()
    assert regression.schedule_due_runs(db) == 1
    assert regression.schedule_due_runs(db) == 0  # not due again yet
