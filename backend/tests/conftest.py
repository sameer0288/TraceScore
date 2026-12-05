"""Tests run against a real Postgres (pgvector) database: isolation, SKIP LOCKED jobs and
vector search are database features, so mocking the db would hide the bugs we care about."""
import os

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://tracescore:change-me-locally@localhost:5432/tracescore_test")
os.environ["DATABASE_URL"] = TEST_DB
os.environ["EMBEDDING_PROVIDER"] = "hash"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["MOCK_LATENCY"] = "false"
os.environ["LLM_BACKOFF_SECONDS"] = "0"
os.environ["JOB_BACKOFF_SECONDS"] = "0"
os.environ["MOCK_LATENCY"] = "false"
os.environ["LLM_BACKOFF_SECONDS"] = "0"
os.environ["JOB_BACKOFF_SECONDS"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402


def _ensure_database():
    url = make_url(TEST_DB)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}):
            c.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


_ensure_database()

from app.auth import create_token, hash_password  # noqa: E402
from app.db import Base, SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services import regression as _regression  # noqa: E402,F401  (registers job handler)
from app.models import Organization, Role, User  # noqa: E402

PASSWORD = "Passw0rd!"
_HASH = hash_password(PASSWORD)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    with engine.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    init_db()
    yield


@pytest.fixture(autouse=True)
def _clean():
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as c:
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


class World:
    """Two orgs with one user per role, plus a super admin."""

    def __init__(self, db):
        self.db = db
        self.org_a = Organization(name="Acme Telecom", slug="acme")
        self.org_b = Organization(name="Globex Retail", slug="globex")
        db.add_all([self.org_a, self.org_b])
        db.flush()
        self.users = {}
        for org, tag in ((self.org_a, "a"), (self.org_b, "b")):
            for role in Role.ALL[1:]:
                u = User(org_id=org.id, email=f"{role}.{tag}@test.dev", name=f"{role} {tag}", role=role, password_hash=_HASH)
                db.add(u)
                self.users[(tag, role)] = u
        self.super = User(org_id=None, email="root@test.dev", name="Root", role=Role.SUPER_ADMIN, password_hash=_HASH)
        db.add(self.super)
        db.commit()

    def h(self, role: str, tag: str = "a") -> dict:
        """Auth headers for a user of the given role in org a/b."""
        if role == Role.SUPER_ADMIN:
            org = self.org_a if tag == "a" else self.org_b
            return {"Authorization": f"Bearer {create_token(self.super)}", "X-Org-Id": str(org.id)}
        return {"Authorization": f"Bearer {create_token(self.users[(tag, role)])}"}

    def user(self, role: str, tag: str = "a") -> User:
        return self.users[(tag, role)]


@pytest.fixture
def world(db):
    return World(db)


REFUND_POLICY_MD = """# Refund policy

Annual plans can be refunded in full within 30 days of purchase.
Monthly plans are non-refundable once the billing date has passed.

## Processing time

Approved refunds are returned to the original payment method within 5 to 7 business days.
Agents must never promise faster refunds.

## Account security

Agents must never ask customers for their password, full card number or one-time codes.
"""


def make_qa_setup(db, org, prompt_v: int = 2, model: str = "mock-strict", fallback: str | None = None, with_kb: bool = True):
    """Org with a refund policy in the KB, published prompt + criteria and one model config."""
    from app.llm import prompts as P
    from app.models import CriteriaVersion, EvalConfig, KbDocument, PromptVersion
    from app.services.kb import index_document

    if with_kb:
        doc = KbDocument(org_id=org.id, title="Refund policy", doc_type="refund", content=REFUND_POLICY_MD)
        db.add(doc)
        index_document(db, doc)
    spec = P.DEFAULT_PROMPTS[prompt_v - 1]
    pv = PromptVersion(org_id=org.id, name=spec["name"], version=prompt_v, system_prompt=spec["system_prompt"],
                       user_template=spec["user_template"], status="published")
    cv = CriteriaVersion(org_id=org.id, name="Default QA", version=1, criteria=P.DEFAULT_CRITERIA,
                         overall_pass_threshold=70, status="published")
    db.add_all([pv, cv])
    db.flush()
    cfg = EvalConfig(org_id=org.id, name=f"{model} config", provider="mock" if model.startswith("mock") else "anthropic",
                     model=model, fallback_model=fallback, prompt_version_id=pv.id, criteria_version_id=cv.id)
    db.add(cfg)
    db.commit()
    return cfg


_conv_counter = [0]


def make_conversation(db, org, agent_lines, customer_lines=None, subject="Refund question", channel="chat", agent=None):
    from app.models import Conversation, Message

    _conv_counter[0] += 1
    customer_lines = customer_lines or ["Hi, I want a refund for my annual plan."]
    conv = Conversation(org_id=org.id, channel=channel, subject=subject, customer_name="Test Customer",
                        agent_id=agent.id if agent else None, agent_name=agent.name if agent else "Agent",
                        source_format="json", content_hash=f"test-{_conv_counter[0]}")
    seq = []
    for i in range(max(len(agent_lines), len(customer_lines))):
        if i < len(customer_lines):
            seq.append(("customer", customer_lines[i]))
        if i < len(agent_lines):
            seq.append(("agent", agent_lines[i]))
    conv.messages = [Message(org_id=org.id, seq=i, speaker_role=r, text=t) for i, (r, t) in enumerate(seq)]
    db.add(conv)
    db.commit()
    return conv
