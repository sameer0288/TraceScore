"""Knowledge base: extract text from uploaded documents, split into chunks, embed, and retrieve.

Retrieval is hybrid: pgvector cosine similarity + Postgres full-text rank, merged with
Reciprocal Rank Fusion. Vectors catch paraphrases ("money back" ~ "refund"), full-text
catches exact terms like plan names and numbers that small embedding models blur.
Every query is filtered by org_id and to active documents only.
"""
import io
import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import KbChunk, KbDocument
from app.services.embeddings import embed_query, embed_texts

CHUNK_CHARS = 900
OVERLAP_CHARS = 150
RRF_K = 60
STOPWORDS = set("""a an and are as at be but by can do for from has have hi hello how i if in is it its me my no not of
on or our please so that the their them then there this to us was we what when will with you your yes ok thanks thank""".split())


def similarity_thresholds() -> tuple[float, float]:
    """(minimum similarity to count as evidence, similarity that counts as strong evidence).
    Calibrated per embedder: bge-small scores unrelated text around 0.5, hashed vectors near 0."""
    if get_settings().embedding_provider == "hash":
        return 0.08, 0.2
    return 0.58, 0.72


def extract_text(filename: str, data: bytes) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((p.extract_text() or "") for p in reader.pages).strip()
    if ext in ("txt", "md", "markdown"):
        return data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    raise ValueError("Unsupported document type. Use .md, .txt or .pdf")


def chunk_text(text: str) -> list[tuple[str | None, str]]:
    """Split on markdown headings first, then pack paragraphs into ~900 char chunks with overlap.
    Each chunk remembers its section heading so citations can say *where* in the policy it came from."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.split("\n"):
        if m := re.match(r"^#{1,4}\s+(.+)$", line.strip()):
            sections.append((m.group(1).strip(), []))
        else:
            sections[-1][1].append(line)

    chunks: list[tuple[str | None, str]] = []
    for heading, lines in sections:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(lines)) if p.strip()]
        buf = ""
        for para in paragraphs:
            if buf and len(buf) + len(para) > CHUNK_CHARS:
                chunks.append((heading, buf))
                buf = buf[-OVERLAP_CHARS:].split(" ", 1)[-1] + "\n" + para  # carry a tail for context
            else:
                buf = f"{buf}\n\n{para}" if buf else para
            while len(buf) > CHUNK_CHARS * 1.5:  # one giant paragraph
                cut = buf.rfind(". ", 0, CHUNK_CHARS) + 1 or CHUNK_CHARS
                chunks.append((heading, buf[:cut].strip()))
                buf = buf[cut - OVERLAP_CHARS if cut > OVERLAP_CHARS else cut:].strip()
        if buf:
            chunks.append((heading, buf))
    return chunks


def index_document(db: Session, doc: KbDocument) -> int:
    pieces = chunk_text(doc.content)
    vectors = embed_texts([f"{h}: {t}" if h else t for h, t in pieces])
    doc.chunks = [
        KbChunk(org_id=doc.org_id, chunk_index=i, section=h, text=t, embedding=v)
        for i, ((h, t), v) in enumerate(zip(pieces, vectors))
    ]
    return len(doc.chunks)


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    document_title: str
    doc_type: str
    section: str | None
    text: str
    similarity: float  # cosine similarity, 0..1
    keyword_rank: float
    score: float  # fused RRF score


def _keyword_query(text: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOPWORDS]
    return " | ".join(dict.fromkeys(words[:40]))  # OR the terms; plainto_tsquery would AND them


def search(db: Session, org_id: int, query: str, k: int = 6, doc_types: list[str] | None = None,
           candidates: int = 20) -> list[Hit]:
    base = (select(KbChunk, KbDocument)
            .join(KbDocument, KbDocument.id == KbChunk.document_id)
            .where(KbChunk.org_id == org_id, KbDocument.org_id == org_id, KbDocument.status == "active"))
    if doc_types:
        base = base.where(KbDocument.doc_type.in_(doc_types))

    qvec = embed_query(query)
    distance = KbChunk.embedding.cosine_distance(qvec)
    vec_rows = db.execute(base.add_columns(distance.label("d")).order_by(distance).limit(candidates)).all()

    fts_rows = []
    if kq := _keyword_query(query):
        tsq = func.to_tsquery("english", kq)
        rank = func.ts_rank_cd(KbChunk.tsv, tsq)
        fts_rows = db.execute(base.add_columns(rank.label("r")).where(KbChunk.tsv.op("@@")(tsq))
                              .order_by(rank.desc()).limit(candidates)).all()

    fused: dict[int, dict] = {}
    for rank_pos, (chunk, doc, d) in enumerate(vec_rows):
        e = fused.setdefault(chunk.id, {"chunk": chunk, "doc": doc, "sim": 1 - d, "kw": 0.0, "score": 0.0})
        e["score"] += 1 / (RRF_K + rank_pos + 1)
    for rank_pos, (chunk, doc, r) in enumerate(fts_rows):
        e = fused.setdefault(chunk.id, {"chunk": chunk, "doc": doc, "sim": None, "kw": 0.0, "score": 0.0})
        e["kw"] = float(r)
        e["score"] += 1 / (RRF_K + rank_pos + 1)

    hits = []
    for e in sorted(fused.values(), key=lambda e: e["score"], reverse=True)[:k]:
        c, d = e["chunk"], e["doc"]
        sim = e["sim"]
        if sim is None:  # keyword-only hit: compute its similarity so callers can judge evidence strength
            sim = 1 - db.scalar(select(KbChunk.embedding.cosine_distance(qvec)).where(KbChunk.id == c.id))
        hits.append(Hit(c.id, d.id, d.title, d.doc_type, c.section, c.text, round(float(sim), 4),
                        round(e["kw"], 4), round(e["score"], 5)))
    return hits
