from app.models import Evaluation, Role
from app.services.evaluator import new_evaluation, run_evaluation
from tests.conftest import make_conversation, make_qa_setup

WRONG_TIMELINE = ["Sure, I have processed your refund and it will arrive in 2 business days."]


def evaluated(db, world, lines=WRONG_TIMELINE, purpose="production"):
    cfg = make_qa_setup(db, world.org_a)
    ev = new_evaluation(world.org_a.id, make_conversation(db, world.org_a, lines).id, config=cfg, purpose=purpose)
    db.add(ev)
    db.commit()
    return run_evaluation(db, ev)


def test_review_queue_contains_flagged_evaluation(client, db, world):
    ev = evaluated(db, world)
    q = client.get("/reviews/queue", headers=world.h(Role.REVIEWER)).json()
    assert [e["id"] for e in q["items"]] == [ev.id]


def test_review_preserves_ai_result_and_recomputes_human_score(client, db, world):
    ev = evaluated(db, world)
    ai_overall, ai_scores = ev.overall_score, {s.criterion_key: s.ai_score for s in ev.scores}
    violation = next(f for f in ev.findings if f.policy_violation)
    body = {"decision": "rejected", "feedback": "Ticket shows an expedited refund was approved by finance.",
            "scores": {"policy_compliance": 5, "response_accuracy": 5},
            "findings": [{"id": violation.id, "decision": "rejected", "note": "exception approved"}]}
    r = client.post(f"/evaluations/{ev.id}/review", json=body, headers=world.h(Role.REVIEWER))
    assert r.status_code == 201, r.text
    review = r.json()
    assert review["score_changes"]["policy_compliance"] == [ai_scores["policy_compliance"], 5]
    assert review["human_passed"] is True and review["human_overall_score"] > ai_overall

    db.expire_all()
    ev = db.get(Evaluation, ev.id)
    assert ev.overall_score == ai_overall and ev.passed is False  # AI result untouched
    assert {s.criterion_key: s.ai_score for s in ev.scores} == ai_scores
    assert ev.human_passed is True and ev.review_status == "rejected" and not ev.needs_review
    assert next(f for f in ev.findings if f.id == violation.id).human_decision == "rejected"
    assert client.get("/reviews/queue", headers=world.h(Role.REVIEWER)).json()["total"] == 0
    hist = client.get(f"/evaluations/{ev.id}/reviews", headers=world.h(Role.QUALITY_MANAGER)).json()
    assert hist[0]["reviewer_name"] == "reviewer a"


def test_approving_keeps_violation(client, db, world):
    ev = evaluated(db, world)
    r = client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved"}, headers=world.h(Role.QUALITY_MANAGER)).json()
    assert r["human_passed"] is False and r["human_overall_score"] == ev.overall_score


def test_review_validation(client, db, world):
    ev = evaluated(db, world)
    h = world.h(Role.REVIEWER)
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved", "scores": {"nope": 3}}, headers=h).status_code == 422
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved", "scores": {"policy_compliance": 9}}, headers=h).status_code == 422
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved", "findings": [{"id": 999, "decision": "approved"}]}, headers=h).status_code == 422


def test_only_reviewers_and_managers_can_review(client, db, world):
    ev = evaluated(db, world)
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved"}, headers=world.h(Role.SUPPORT_AGENT)).status_code == 403
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved"}, headers=world.h(Role.REVIEWER, "b")).status_code == 404


def test_playground_evaluations_cannot_be_reviewed(client, db, world):
    ev = evaluated(db, world, purpose="playground")
    assert client.post(f"/evaluations/{ev.id}/review", json={"decision": "approved"}, headers=world.h(Role.REVIEWER)).status_code == 409
