from app.models import Role
from app.services.evaluator import new_evaluation, run_evaluation
from tests.conftest import make_conversation, make_qa_setup

GOOD = ["I'm sorry about that. Your annual plan is within 30 days, so I have processed a full refund. "
        "It arrives within 5 to 7 business days."]
BAD = ["Sure, I have processed your refund and it will arrive in 2 business days."]


def seed_evals(db, world, purpose="production"):
    cfg = make_qa_setup(db, world.org_a)
    agent = world.user(Role.SUPPORT_AGENT)
    out = []
    for lines, ch, ag in ((GOOD, "chat", agent), (BAD, "email", None), (BAD, "chat", agent)):
        ev = new_evaluation(world.org_a.id, make_conversation(db, world.org_a, lines, channel=ch, agent=ag).id,
                            config=cfg, purpose=purpose)
        db.add(ev)
        db.commit()
        out.append(run_evaluation(db, ev))
    return cfg, out


def test_dashboard_numbers(client, db, world):
    _, evs = seed_evals(db, world)
    client.post(f"/evaluations/{evs[1].id}/review", json={"decision": "approved"}, headers=world.h(Role.REVIEWER))
    d = client.get("/dashboard", headers=world.h(Role.QUALITY_MANAGER)).json()
    assert d["total_conversations"] == 3 and d["evaluated_conversations"] == 3
    assert d["potential_violations"] == 2 and d["human_reviewed"] == 1
    assert d["ai_accuracy"]["verdict_agreement"] == 100.0
    assert d["estimated_cost_usd"] > 0 and d["tokens"]["input"] > 0 and d["average_latency_ms"] is not None
    assert len(d["recent_violations"]) == 2


def test_dashboard_scoped_for_agent_and_org(client, db, world):
    seed_evals(db, world)
    agent_view = client.get("/dashboard", headers=world.h(Role.SUPPORT_AGENT)).json()
    assert agent_view["total_conversations"] == 2 and agent_view["completed_evaluations"] == 2
    other = client.get("/dashboard", headers=world.h(Role.QUALITY_MANAGER, "b")).json()
    assert other["total_conversations"] == 0 and other["estimated_cost_usd"] == 0


def test_non_production_runs_excluded_from_quality_but_counted_in_cost(client, db, world):
    seed_evals(db, world, purpose="playground")
    d = client.get("/dashboard", headers=world.h(Role.QUALITY_MANAGER)).json()
    assert d["completed_evaluations"] == 0 and d["potential_violations"] == 0
    assert d["tokens"]["by_purpose"]["playground"]["cost_usd"] > 0


def test_analytics_reports_and_filters(client, db, world):
    cfg, evs = seed_evals(db, world)
    client.post(f"/evaluations/{evs[0].id}/review", json={"decision": "rejected", "scores": {"communication_quality": 2}},
                headers=world.h(Role.REVIEWER))
    h = world.h(Role.QUALITY_MANAGER)
    a = client.get("/analytics", headers=h).json()
    assert a["evaluations"] == 3
    assert a["compliance_issues"][0]["count"] == 2
    assert a["review_disagreement"]["by_criterion"][0]["criterion"] == "communication_quality"
    assert a["model_performance"][0]["config_id"] == cfg.id
    assert sum(r["count"] for r in a["recurring_complaints"]) >= 3
    assert client.get("/analytics?channel=email", headers=h).json()["evaluations"] == 1
    crit = client.get("/analytics?criterion=policy_compliance", headers=h).json()
    assert crit["quality_trend"][0]["avg_score"] is not None
    assert client.get("/analytics", headers=world.h(Role.SUPPORT_AGENT)).status_code == 403


def test_observability_summary(client, db, world):
    seed_evals(db, world)
    o = client.get("/observability/summary", headers=world.h(Role.QUALITY_MANAGER)).json()
    assert o["executions"] == 3 and o["status"] == {"completed": 3}
    assert "llm_call" in o["stage_latency_ms"] and "retrieve" in o["stage_latency_ms"]
    assert client.get("/evaluations?purpose=all", headers=world.h(Role.QUALITY_MANAGER)).json()["total"] == 3
