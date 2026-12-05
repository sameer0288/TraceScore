from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.models import KbChunk, KbDocument
from app.routers.schemas import ORM
from app.services import kb

router = APIRouter(prefix="/kb", tags=["knowledge base"])

DOC_TYPES = ("policy", "faq", "product", "refund")
MAX_DOC_BYTES = 10 * 1024 * 1024


class DocOut(ORM):
    id: int
    title: str
    doc_type: str
    filename: str | None
    status: str
    created_at: datetime
    chunk_count: int = 0


class ChunkOut(ORM):
    id: int
    chunk_index: int
    section: str | None
    text: str


class DocDetail(DocOut):
    content: str
    chunks: list[ChunkOut]


@router.post("/documents", response_model=DocOut, status_code=201)
async def upload_document(title: str = Form(...), doc_type: str = Form(...), file: UploadFile = File(...),
                          ctx: Ctx = Depends(require("kb.write")), db: Session = Depends(get_db)):
    if doc_type not in DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {DOC_TYPES}")
    data = await file.read(MAX_DOC_BYTES + 1)
    if len(data) > MAX_DOC_BYTES:
        raise HTTPException(413, "Document larger than 10 MB")
    try:
        text = kb.extract_text(file.filename or "", data)
    except Exception as e:  # pypdf raises several error types on broken files
        raise HTTPException(422, f"Could not read document: {e}")
    if len(text) < 20:
        raise HTTPException(422, "Document has no extractable text")
    doc = KbDocument(org_id=ctx.org_id, title=title.strip(), doc_type=doc_type, filename=file.filename,
                     content=text, uploaded_by=ctx.user.id)
    db.add(doc)
    count = kb.index_document(db, doc)
    db.commit()
    return DocOut.model_validate(doc).model_copy(update={"chunk_count": count})


@router.get("/documents", response_model=list[DocOut])
def list_documents(ctx: Ctx = Depends(require("kb.read")), db: Session = Depends(get_db)):
    docs = db.scalars(select(KbDocument).where(KbDocument.org_id == ctx.org_id).order_by(KbDocument.doc_type, KbDocument.title)).all()
    counts = dict(db.execute(select(KbChunk.document_id, func.count()).where(KbChunk.org_id == ctx.org_id)
                             .group_by(KbChunk.document_id)).all())
    return [DocOut.model_validate(d).model_copy(update={"chunk_count": counts.get(d.id, 0)}) for d in docs]


@router.get("/documents/{doc_id}", response_model=DocDetail)
def get_document(doc_id: int, ctx: Ctx = Depends(require("kb.read")), db: Session = Depends(get_db)):
    doc = get_owned(db, KbDocument, doc_id, ctx)
    return DocDetail.model_validate(doc).model_copy(update={"chunk_count": len(doc.chunks)})


class StatusIn(BaseModel):
    status: str


@router.patch("/documents/{doc_id}", response_model=DocOut)
def set_status(doc_id: int, body: StatusIn, ctx: Ctx = Depends(require("kb.write")), db: Session = Depends(get_db)):
    if body.status not in ("active", "archived"):
        raise HTTPException(422, "status must be active or archived")
    doc = get_owned(db, KbDocument, doc_id, ctx)
    doc.status = body.status
    db.commit()
    return DocOut.model_validate(doc).model_copy(update={"chunk_count": len(doc.chunks)})


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, ctx: Ctx = Depends(require("kb.write")), db: Session = Depends(get_db)):
    db.delete(get_owned(db, KbDocument, doc_id, ctx))
    db.commit()


@router.get("/search")
def search(q: str = Query(min_length=2, max_length=500), k: int = Query(6, le=20),
           ctx: Ctx = Depends(require("kb.read")), db: Session = Depends(get_db)):
    return [asdict(h) for h in kb.search(db, ctx.org_id, q, k=k)]
