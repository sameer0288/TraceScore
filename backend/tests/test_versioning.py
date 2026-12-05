from app.llm.prompts import DEFAULT_CRITERIA, SYSTEM_V2, USER_V2
from app.models import Role

CRITERIA = {"name": "Default QA", "criteria": DEFAULT_CRITERIA, "overall_pass_threshold": 70}
PROMPT = {"name": "Support QA", "system_prompt": SYSTEM_V2, "user_template": USER_V2}


def test_criteria_version_lifecycle(client, world):
    h = world.h(Role.ORG_ADMIN)
    v1 = client.post("/criteria", json=CRITERIA, headers=h).json()
    assert v1["version"] == 1 and v1["status"] == "draft"

    edited = {**CRITERIA, "overall_pass_threshold": 75}
    assert client.put(f"/criteria/{v1['id']}", json=edited, headers=h).json()["overall_pass_threshold"] == 75
    assert client.post(f"/criteria/{v1['id']}/publish", headers=h).json()["status"] == "published"

    # published versions are frozen
    assert client.put(f"/criteria/{v1['id']}", json=CRITERIA, headers=h).status_code == 409
    assert client.post(f"/criteria/{v1['id']}/publish", headers=h).status_code == 409

    v2 = client.post(f"/criteria/{v1['id']}/new-version", headers=h).json()
    assert v2["version"] == 2 and v2["status"] == "draft" and v2["criteria"] == v1["criteria"]
    assert client.get(f"/criteria/{v1['id']}", headers=h).json()["overall_pass_threshold"] == 75


def test_criteria_validation(client, world):
    h = world.h(Role.ORG_ADMIN)
    dup = {**CRITERIA, "criteria": [DEFAULT_CRITERIA[0], DEFAULT_CRITERIA[0]]}
    assert client.post("/criteria", json=dup, headers=h).status_code == 422
    zero = {**CRITERIA, "criteria": [{**DEFAULT_CRITERIA[0], "weight": 0}]}
    assert client.post("/criteria", json=zero, headers=h).status_code == 422


def test_prompt_needs_placeholders(client, world):
    bad = {**PROMPT, "user_template": "Just score this conversation please {{transcript}}"}
    r = client.post("/prompts", json=bad, headers=world.h(Role.ORG_ADMIN))
    assert r.status_code == 422 and "criteria" in r.text


def test_prompt_versions_increment_per_name(client, world):
    h = world.h(Role.ORG_ADMIN)
    a = client.post("/prompts", json=PROMPT, headers=h).json()
    b = client.post("/prompts", json=PROMPT, headers=h).json()
    other = client.post("/prompts", json={**PROMPT, "name": "Other"}, headers=h).json()
    assert (a["version"], b["version"], other["version"]) == (1, 2, 1)
    # version numbers are per org
    assert client.post("/prompts", json=PROMPT, headers=world.h(Role.ORG_ADMIN, "b")).json()["version"] == 1


def test_only_admins_edit_prompts(client, world):
    for role in (Role.QUALITY_MANAGER, Role.REVIEWER):
        assert client.post("/prompts", json=PROMPT, headers=world.h(role)).status_code == 403
        assert client.get("/prompts", headers=world.h(role)).status_code == 200
    assert client.get("/prompts", headers=world.h(Role.SUPPORT_AGENT)).status_code == 403


def test_config_requires_published_versions(client, world):
    h = world.h(Role.ORG_ADMIN)
    p = client.post("/prompts", json=PROMPT, headers=h).json()
    c = client.post("/criteria", json=CRITERIA, headers=h).json()
    body = {"name": "Baseline", "model": "mock-strict", "prompt_version_id": p["id"], "criteria_version_id": c["id"]}
    assert client.post("/configs", json=body, headers=h).status_code == 409
    client.post(f"/prompts/{p['id']}/publish", headers=h)
    client.post(f"/criteria/{c['id']}/publish", headers=h)
    cfg = client.post("/configs", json=body, headers=h).json()
    assert cfg["provider"] == "mock" and cfg["status"] == "candidate" and cfg["prompt_label"] == "Support QA v1"
    assert client.post("/configs", json={**body, "model": "gpt-x"}, headers=h).status_code == 422


def test_config_cannot_use_other_org_prompt(client, world):
    hb = world.h(Role.ORG_ADMIN, "b")
    p = client.post("/prompts", json=PROMPT, headers=hb).json()
    client.post(f"/prompts/{p['id']}/publish", headers=hb)
    ha = world.h(Role.ORG_ADMIN)
    c = client.post("/criteria", json=CRITERIA, headers=ha).json()
    client.post(f"/criteria/{c['id']}/publish", headers=ha)
    body = {"name": "Cross org", "model": "mock-strict", "prompt_version_id": p["id"], "criteria_version_id": c["id"]}
    assert client.post("/configs", json=body, headers=ha).status_code == 404
