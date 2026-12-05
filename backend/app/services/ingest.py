"""Parse uploaded support conversations (JSON, CSV, TXT) into one normalized shape.

All three formats keep speaker identity, timestamps, channel and the assigned agent.
Parsers are pure functions so they are easy to unit test; the router does the db work.

TXT format (conversations separated by a line containing only ===):
    # id: CALL-1001
    # channel: phone
    # agent: Priya Nair <priya@acme.test>
    # customer: Dan Brooks
    # subject: Double charge on invoice
    [2026-11-02 10:01:12] Agent (Priya Nair): Thanks for calling...
    [2026-11-02 10:01:30] Customer: Hi, I was charged twice.
Lines without a speaker prefix continue the previous message (useful for emails).
"""
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator

from app.models import Channel

MAX_MESSAGES = 2000
MAX_TEXT = 20_000
SPEAKER_ALIASES = {
    "agent": "agent", "support": "agent", "rep": "agent", "representative": "agent", "staff": "agent",
    "customer": "customer", "client": "customer", "caller": "customer", "user": "customer",
    "system": "system", "bot": "system", "ivr": "system",
}


class ParsedMessage(BaseModel):
    speaker_role: str
    speaker_name: str | None = None
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    ts: datetime | None = None

    @field_validator("speaker_role", mode="before")
    @classmethod
    def norm_role(cls, v: str) -> str:
        role = SPEAKER_ALIASES.get(str(v).strip().lower())
        if not role:
            raise ValueError(f"unknown speaker '{v}' (use agent / customer / system)")
        return role


class ParsedConversation(BaseModel):
    external_id: str | None = None
    channel: str
    subject: str | None = None
    customer_name: str | None = None
    agent_email: str | None = None
    agent_name: str | None = None
    started_at: datetime | None = None
    messages: list[ParsedMessage] = Field(min_length=1, max_length=MAX_MESSAGES)

    @field_validator("channel", mode="before")
    @classmethod
    def norm_channel(cls, v: str) -> str:
        v = str(v).strip().lower()
        v = {"call": "phone", "voice": "phone", "mail": "email", "live_chat": "chat", "livechat": "chat"}.get(v, v)
        if v not in Channel.ALL:
            raise ValueError(f"channel must be one of {Channel.ALL}")
        return v

    def content_hash(self) -> str:
        """Same transcript uploaded twice -> same hash -> skipped as duplicate."""
        h = hashlib.sha256(self.channel.encode())
        for m in self.messages:
            h.update(f"|{m.speaker_role}|{m.text.strip()}".encode())
        return h.hexdigest()


class ParseResult(BaseModel):
    conversations: list[ParsedConversation] = []
    errors: list[dict] = []


def _parse_ts(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    s = str(value).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"unrecognized timestamp '{value}'")


def _collect(raw_items: list[tuple[str, dict]]) -> ParseResult:
    out = ParseResult()
    for label, item in raw_items:
        try:
            msgs = [
                {**m, "ts": _parse_ts(m.get("ts") or m.get("timestamp"))} for m in item.get("messages", [])
            ]
            conv = ParsedConversation(**{**item, "messages": msgs, "started_at": _parse_ts(item.get("started_at"))})
            if conv.started_at is None:
                conv.started_at = next((m.ts for m in conv.messages if m.ts), None)
            out.conversations.append(conv)
        except (ValueError, TypeError) as e:  # pydantic ValidationError is a ValueError
            out.errors.append({"item": label, "error": str(e).splitlines()[0] if str(e) else repr(e)})
    return out


def parse_json(data: bytes) -> ParseResult:
    doc = json.loads(data)
    items = doc.get("conversations", []) if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        raise ValueError("JSON must be a list of conversations or {\"conversations\": [...]}")
    norm = []
    for i, it in enumerate(items):
        it = dict(it)
        for m in it.get("messages", []):
            m.setdefault("speaker_role", m.pop("speaker", m.pop("role", None)))
            m.setdefault("speaker_name", m.pop("name", None))
        agent = it.pop("agent", None)
        if isinstance(agent, dict):
            it.setdefault("agent_name", agent.get("name"))
            it.setdefault("agent_email", agent.get("email"))
        elif isinstance(agent, str):
            it.setdefault("agent_name", agent)
        it.setdefault("external_id", it.pop("id", None))
        norm.append((it.get("external_id") or f"#{i + 1}", it))
    return _collect(norm)


CSV_REQUIRED = {"conversation_id", "channel", "speaker_role", "text"}


def parse_csv(data: bytes) -> ParseResult:
    """One row per message, grouped by conversation_id (row order = message order)."""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    missing = CSV_REQUIRED - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"CSV is missing columns: {sorted(missing)}")
    grouped: dict[str, dict] = {}
    for row in reader:
        cid = row["conversation_id"].strip()
        conv = grouped.setdefault(cid, {
            "external_id": cid,
            "channel": row.get("channel"),
            "subject": row.get("subject") or None,
            "customer_name": row.get("customer_name") or None,
            "agent_name": row.get("agent_name") or None,
            "agent_email": row.get("agent_email") or None,
            "messages": [],
        })
        conv["messages"].append({
            "speaker_role": row["speaker_role"],
            "speaker_name": row.get("speaker_name") or None,
            "text": row["text"],
            "ts": row.get("timestamp") or None,
        })
    return _collect(list(grouped.items()))


_HEADER = re.compile(r"^#\s*(\w+)\s*:\s*(.*)$")
_LINE = re.compile(
    r"^(?:\[(?P<ts>[^\]]+)\]\s*)?(?P<who>[A-Za-z_]+)(?:\s*\((?P<name>[^)]*)\))?\s*:\s?(?P<text>.*)$"
)
_AGENT = re.compile(r"^(?P<name>[^<]+?)\s*(?:<(?P<email>[^>]+)>)?$")


def parse_txt(data: bytes, default_channel: str = "chat") -> ParseResult:
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    blocks = [b.strip() for b in re.split(r"^\s*===+\s*$", text, flags=re.M) if b.strip()]
    items = []
    for i, block in enumerate(blocks):
        conv: dict = {"channel": default_channel, "messages": []}
        for line in block.split("\n"):
            if m := _HEADER.match(line):
                key, val = m.group(1).lower(), m.group(2).strip()
                if key == "agent" and (a := _AGENT.match(val)):
                    conv["agent_name"], conv["agent_email"] = a.group("name").strip(), a.group("email")
                else:
                    conv[{"id": "external_id", "customer": "customer_name"}.get(key, key)] = val
                continue
            m = _LINE.match(line)
            if m and m.group("who").lower() in SPEAKER_ALIASES:
                conv["messages"].append({
                    "speaker_role": m.group("who"),
                    "speaker_name": (m.group("name") or "").strip() or None,
                    "text": m.group("text").strip(),
                    "ts": m.group("ts"),
                })
            elif line.strip() and conv["messages"]:
                conv["messages"][-1]["text"] += "\n" + line.strip()
        conv["messages"] = [m for m in conv["messages"] if m["text"]]
        items.append((conv.get("external_id") or f"block {i + 1}", conv))
    return _collect(items)


def parse_upload(filename: str, data: bytes) -> ParseResult:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "json":
        return parse_json(data)
    if ext == "csv":
        return parse_csv(data)
    if ext == "txt":
        return parse_txt(data)
    raise ValueError("Unsupported file type. Use .json, .csv or .txt")
