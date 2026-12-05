from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.models import Conversation, Message, Role, User
from app.routers.schemas import ORM
from app.services.ingest import ParsedConversation, parse_upload

router = APIRouter(prefix="/conversations", tags=["conversations"])

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


class MessageOut(ORM):
    id: int
    seq: int
    speaker_role: str
    speaker_name: str | None
    text: str
    ts: datetime | None


class ConversationOut(ORM):
    id: int
    external_id: str | None
    channel: str
    subject: str | None
    customer_name: str | None
    agent_id: int | None
    agent_name: str | None
    started_at: datetime | None
    source_format: str
    is_reference: bool
    created_at: datetime
    message_count: int = 0


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


def scoped_conversations(ctx: Ctx):
    """Base query for conversations the caller may see (agents: only their own)."""
    q = select(Conversation).where(Conversation.org_id == ctx.org_id)
    if ctx.is_agent:
        q = q.where(Conversation.agent_id == ctx.user.id)
    return q


def agent_lookup(db: Session, org_id: int) -> dict[str, User]:
    agents = db.scalars(select(User).where(User.org_id == org_id, User.role == Role.SUPPORT_AGENT)).all()
    return {**{a.name.lower(): a for a in agents}, **{a.email.lower(): a for a in agents}}


def store_conversation(db: Session, org_id: int, parsed: ParsedConversation, source_format: str,
                       agents: dict[str, User], is_reference: bool = False) -> Conversation | None:
    """Insert one parsed conversation; returns None if the same transcript already exists in this org."""
    digest = parsed.content_hash()
    if db.scalar(select(Conversation.id).where(Conversation.org_id == org_id, Conversation.content_hash == digest)):
        return None
    agent = agents.get((parsed.agent_email or "").lower()) or agents.get((parsed.agent_name or "").lower())
    conv = Conversation(
        org_id=org_id, external_id=parsed.external_id, channel=parsed.channel, subject=parsed.subject,
        customer_name=parsed.customer_name, agent_id=agent.id if agent else None,
        agent_name=agent.name if agent else parsed.agent_name, started_at=parsed.started_at,
        source_format=source_format, content_hash=digest, is_reference=is_reference,
    )
    default_names = {"agent": conv.agent_name, "customer": parsed.customer_name}
    conv.messages = [
        Message(org_id=org_id, seq=i, speaker_role=m.speaker_role,
                speaker_name=m.speaker_name or default_names.get(m.speaker_role), text=m.text, ts=m.ts)
        for i, m in enumerate(parsed.messages)
    ]
    db.add(conv)
    return conv


@router.post("/upload")
async def upload(file: UploadFile = File(...), as_reference: bool = False,
                 ctx: Ctx = Depends(require("conversations.write")), db: Session = Depends(get_db)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File larger than 5 MB")
    try:
        result = parse_upload(file.filename or "", data)
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(422, f"Could not parse file: {e}")
    fmt = (file.filename or "").rsplit(".", 1)[-1].lower()
    agents = agent_lookup(db, ctx.org_id)
    imported, duplicates = [], 0
    for parsed in result.conversations:
        conv = store_conversation(db, ctx.org_id, parsed, fmt, agents, is_reference=as_reference)
        if conv is None:
            duplicates += 1
        else:
            db.flush()
            imported.append(conv.id)
    db.commit()
    return {"imported": len(imported), "conversation_ids": imported, "skipped_duplicates": duplicates,
            "errors": result.errors}


@router.get("")
def list_conversations(
    channel: str | None = None, agent_id: int | None = None, q: str | None = None,
    date_from: datetime | None = None, date_to: datetime | None = None,
    include_reference: bool = False, limit: int = Query(25, le=200), offset: int = 0,
    ctx: Ctx = Depends(require("conversations.read")), db: Session = Depends(get_db),
):
    query = scoped_conversations(ctx)
    if not include_reference:
        query = query.where(Conversation.is_reference.is_(False))
    if channel:
        query = query.where(Conversation.channel == channel)
    if agent_id:
        query = query.where(Conversation.agent_id == agent_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Conversation.subject.ilike(like), Conversation.customer_name.ilike(like),
                                Conversation.external_id.ilike(like), Conversation.agent_name.ilike(like)))
    if date_from:
        query = query.where(Conversation.started_at >= date_from)
    if date_to:
        query = query.where(Conversation.started_at <= date_to)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(Conversation.started_at.desc().nulls_last(), Conversation.id.desc())
                      .limit(limit).offset(offset)).all()
    counts = {}
    if rows:
        counts = dict(db.execute(select(Message.conversation_id, func.count())
                                 .where(Message.conversation_id.in_([r.id for r in rows]))
                                 .group_by(Message.conversation_id)).all())
    items = [ConversationOut.model_validate(r).model_copy(update={"message_count": counts.get(r.id, 0)}) for r in rows]
    return {"total": total, "items": items}


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, ctx: Ctx = Depends(require("conversations.read")),
                     db: Session = Depends(get_db)):
    conv = db.scalar(scoped_conversations(ctx).where(Conversation.id == conversation_id)
                     .options(selectinload(Conversation.messages)))
    if not conv:
        raise HTTPException(404, "Conversation not found")
    return ConversationDetail.model_validate(conv).model_copy(update={"message_count": len(conv.messages)})


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, ctx: Ctx = Depends(require("conversations.write")),
                        db: Session = Depends(get_db)):
    db.delete(get_owned(db, Conversation, conversation_id, ctx))
    db.commit()
