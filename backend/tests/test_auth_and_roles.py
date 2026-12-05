from app.auth import PERMISSIONS
from app.models import Role
from tests.conftest import PASSWORD


def test_login_and_me(client, world):
    r = client.post("/auth/login", json={"email": "org_admin.a@test.dev", "password": PASSWORD})
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["user"]["role"] == Role.ORG_ADMIN
    assert "users.manage" in me["permissions"]


def test_bad_password_rejected(client, world):
    r = client.post("/auth/login", json={"email": "org_admin.a@test.dev", "password": "nope"})
    assert r.status_code == 401


def test_missing_token_is_401(client, world):
    assert client.get("/users").status_code == 401


def test_only_admins_can_create_users(client, world):
    body = {"email": "new@test.dev", "name": "New Person", "role": "reviewer", "password": "longenough"}
    for role in (Role.QUALITY_MANAGER, Role.REVIEWER, Role.SUPPORT_AGENT):
        assert client.post("/users", json=body, headers=world.h(role)).status_code == 403
    r = client.post("/users", json=body, headers=world.h(Role.ORG_ADMIN))
    assert r.status_code == 201
    assert r.json()["org_id"] == world.org_a.id


def test_org_admin_cannot_create_super_admin(client, world):
    body = {"email": "evil@test.dev", "name": "Evil", "role": "super_admin", "password": "longenough"}
    assert client.post("/users", json=body, headers=world.h(Role.ORG_ADMIN)).status_code == 422


def test_super_admin_must_pick_org(client, world):
    h = world.h(Role.SUPER_ADMIN)
    h.pop("X-Org-Id")
    assert client.get("/users", headers=h).status_code == 400


def test_member_cannot_switch_org_with_header(client, world):
    h = {**world.h(Role.ORG_ADMIN, "a"), "X-Org-Id": str(world.org_b.id)}
    assert client.get("/users", headers=h).status_code == 403


def test_user_lists_are_isolated(client, world):
    emails = {u["email"] for u in client.get("/users", headers=world.h(Role.ORG_ADMIN, "a")).json()}
    assert emails and all(e.endswith(".a@test.dev") for e in emails)


def test_cannot_edit_user_of_other_org(client, world):
    other = world.user(Role.REVIEWER, "b")
    r = client.patch(f"/users/{other.id}", json={"name": "hacked"}, headers=world.h(Role.ORG_ADMIN, "a"))
    assert r.status_code == 404


def test_agent_sees_only_self(client, world):
    users = client.get("/users", headers=world.h(Role.SUPPORT_AGENT)).json()
    assert [u["id"] for u in users] == [world.user(Role.SUPPORT_AGENT).id]


def test_permission_matrix_sane():
    # super admin can do everything; agents can never write anything
    assert all(Role.SUPER_ADMIN in roles for roles in PERMISSIONS.values())
    agent_perms = {p for p, roles in PERMISSIONS.items() if Role.SUPPORT_AGENT in roles}
    assert all(p.endswith(".read") for p in agent_perms)


def test_org_settings_update_and_isolation(client, world, db):
    from app.models import Dataset

    h = world.h(Role.ORG_ADMIN)
    r = client.patch("/org/settings", json={"gate": {"min_violation_recall": 0.9}, "review_sample_rate": 0.2}, headers=h)
    assert r.status_code == 200 and r.json()["settings"]["gate"]["min_violation_recall"] == 0.9
    assert client.patch("/org/settings", json={"gate": {"bogus": 1}}, headers=h).status_code == 422
    other = Dataset(org_id=world.org_b.id, name="b only")
    db.add(other)
    db.commit()
    assert client.patch("/org/settings", json={"regression_schedule": {"dataset_id": other.id}}, headers=h).status_code == 404
    assert client.patch("/org/settings", json={"review_sample_rate": 0.5}, headers=world.h(Role.QUALITY_MANAGER)).status_code == 403
