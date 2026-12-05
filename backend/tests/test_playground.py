from app.models import Role
from tests.conftest import make_conversation, make_qa_setup
from tests.test_jobs import drain

WRONG_TIMELINE = ["Sure, I have processed your refund and it will arrive in 2 business days."]


def test_side_by_side_comparison(client, db, world):
    strict = make_qa_setup(db, world.org_a)
    conv = make_conversation(db, world.org_a, WRONG_TIMELINE)
    h = world.h(Role.REVIEWER)
    body = {"conversation_id": conv.id, "configs": [
        {"config_id": strict.id},
        {"model": "mock-lite", "prompt_version_id": strict.prompt_version_id, "criteria_version_id": strict.criteria_version_id},
    ]}
    r = client.post("/playground/run", json=body, headers=h).json()
    assert len(r["evaluation_ids"]) == 2
    assert client.get(f"/playground/{r['comparison_id']}", headers=h).json()["summary"]["done"] is False
    drain(db)
    cmp = client.get(f"/playground/{r['comparison_id']}", headers=h).json()
    a, b = cmp["runs"]
    assert cmp["summary"]["done"] and cmp["summary"]["violations_agree"] is False
    assert a["has_violation"] and not b["has_violation"]
    assert b["cost_usd"] < a["cost_usd"] and cmp["summary"]["cheapest_id"] == b["id"]
    assert len(cmp["criteria_table"]) == 5 and len(cmp["criteria_table"][0]["scores"]) == 2
    # playground runs never reach production lists or the review queue
    assert client.get("/evaluations", headers=world.h(Role.QUALITY_MANAGER)).json()["total"] == 0
    assert client.get("/reviews/queue", headers=h).json()["total"] == 0


def test_draft_prompt_can_be_tested(client, db, world):
    cfg = make_qa_setup(db, world.org_a)
    ha = world.h(Role.ORG_ADMIN)
    draft = client.post(f"/prompts/{cfg.prompt_version_id}/new-version", headers=ha).json()
    assert draft["status"] == "draft"
    conv = make_conversation(db, world.org_a, WRONG_TIMELINE)
    body = {"conversation_id": conv.id, "configs": [
        {"model": "mock-strict", "prompt_version_id": draft["id"], "criteria_version_id": cfg.criteria_version_id}]}
    r = client.post("/playground/run", json=body, headers=world.h(Role.QUALITY_MANAGER)).json()
    drain(db)
    run = client.get(f"/playground/{r['comparison_id']}", headers=ha).json()["runs"][0]
    assert run["status"] == "completed" and run["prompt_version_id"] == draft["id"]


def test_playground_validation_and_isolation(client, db, world):
    cfg = make_qa_setup(db, world.org_a)
    conv = make_conversation(db, world.org_a, WRONG_TIMELINE)
    h = world.h(Role.REVIEWER)
    assert client.post("/playground/run", json={"conversation_id": conv.id, "configs": [{"model": "mock-lite"}]}, headers=h).status_code == 422
    assert client.post("/playground/run", json={"conversation_id": conv.id, "configs": [{"config_id": cfg.id}] * 2}, headers=h).status_code == 409
    other = make_qa_setup(db, world.org_b)
    body = {"conversation_id": conv.id, "configs": [{"config_id": other.id}]}
    assert client.post("/playground/run", json=body, headers=h).status_code == 404
    assert client.post("/playground/run", json=body, headers=world.h(Role.SUPPORT_AGENT)).status_code == 403
