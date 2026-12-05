import json
from pathlib import Path

import pytest

from app.models import Role
from app.services.ingest import parse_csv, parse_json, parse_txt, parse_upload

FIX = Path(__file__).parent / "fixtures"


def test_txt_keeps_speakers_timestamps_and_multiline():
    res = parse_txt((FIX / "sample.txt").read_bytes())
    assert not res.errors
    call, mail = res.conversations
    assert call.channel == "phone" and call.agent_email == "support_agent.a@test.dev"
    assert [m.speaker_role for m in call.messages] == ["agent", "customer", "agent"]
    assert call.messages[0].ts.minute == 1 and call.started_at == call.messages[0].ts
    assert mail.channel == "email" and "rebooting" in mail.messages[0].text and "Thanks" in mail.messages[0].text
    assert mail.messages[1].speaker_name == "Sam"


def test_csv_groups_rows_by_conversation():
    data = (
        "conversation_id,channel,agent_name,speaker_role,speaker_name,timestamp,text\n"
        "c1,chat,Zoe,customer,Kim,2026-11-01T09:00:00Z,hi\n"
        "c1,chat,Zoe,agent,Zoe,2026-11-01T09:00:10Z,hello\n"
        "c2,email,Zoe,client,Lee,,need invoice\n"
    ).encode()
    res = parse_csv(data)
    assert [c.external_id for c in res.conversations] == ["c1", "c2"]
    assert res.conversations[1].messages[0].speaker_role == "customer"


def test_csv_missing_columns_rejected():
    with pytest.raises(ValueError, match="missing columns"):
        parse_csv(b"conversation_id,text\n1,hi\n")


def test_json_bad_items_reported_not_fatal():
    doc = {"conversations": [
        {"id": "ok", "channel": "chat", "agent": {"name": "Zoe"}, "messages": [{"speaker": "agent", "text": "hi"}]},
        {"id": "bad-channel", "channel": "fax", "messages": [{"speaker": "agent", "text": "hi"}]},
        {"id": "bad-speaker", "channel": "chat", "messages": [{"speaker": "martian", "text": "hi"}]},
    ]}
    res = parse_json(json.dumps(doc).encode())
    assert [c.external_id for c in res.conversations] == ["ok"]
    assert {e["item"] for e in res.errors} == {"bad-channel", "bad-speaker"}


def test_unknown_extension():
    with pytest.raises(ValueError):
        parse_upload("x.pdf", b"")


def test_upload_assigns_agent_dedupes_and_isolates(client, world):
    h = world.h(Role.QUALITY_MANAGER)
    files = {"file": ("calls.txt", (FIX / "sample.txt").read_bytes(), "text/plain")}
    r = client.post("/conversations/upload", files=files, headers=h).json()
    assert r["imported"] == 2 and r["skipped_duplicates"] == 0
    again = client.post("/conversations/upload", files=files, headers=h).json()
    assert again["imported"] == 0 and again["skipped_duplicates"] == 2

    convs = client.get("/conversations", headers=h).json()
    assert convs["total"] == 2
    call = next(c for c in convs["items"] if c["external_id"] == "CALL-1")
    assert call["agent_id"] == world.user(Role.SUPPORT_AGENT).id

    # the assigned agent sees only their conversation; the other org sees nothing
    agent_view = client.get("/conversations", headers=world.h(Role.SUPPORT_AGENT)).json()
    assert [c["external_id"] for c in agent_view["items"]] == ["CALL-1"]
    assert client.get("/conversations", headers=world.h(Role.QUALITY_MANAGER, "b")).json()["total"] == 0
    assert client.get(f"/conversations/{call['id']}", headers=world.h(Role.ORG_ADMIN, "b")).status_code == 404


def test_reviewer_cannot_upload(client, world):
    files = {"file": ("calls.txt", (FIX / "sample.txt").read_bytes(), "text/plain")}
    assert client.post("/conversations/upload", files=files, headers=world.h(Role.REVIEWER)).status_code == 403
