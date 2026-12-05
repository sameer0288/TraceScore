from app.models import Role
from app.services.kb import chunk_text

REFUND_POLICY = """# Refund policy

Customers can request a full refund within 30 days of purchase for annual plans.
Monthly plans are not refundable after the billing date.

## Processing time

Approved refunds are returned to the original payment method within 5 to 7 business days.
Agents must never promise faster refunds.
"""

SHIPPING_FAQ = """# Shipping FAQ

Standard delivery takes 3 to 5 days. Express delivery arrives next day when ordered before noon.
"""


def upload(client, headers, title, text, doc_type="policy", name="doc.md"):
    return client.post("/kb/documents", data={"title": title, "doc_type": doc_type},
                       files={"file": (name, text.encode(), "text/markdown")}, headers=headers)


def test_chunking_keeps_sections():
    chunks = chunk_text(REFUND_POLICY)
    assert [h for h, _ in chunks] == ["Refund policy", "Processing time"]
    assert "30 days" in chunks[0][1]


def test_chunking_splits_long_text_with_overlap():
    long = "# Big\n\n" + "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(20))
    chunks = chunk_text(long)
    assert len(chunks) > 3
    assert all(len(t) < 1500 for _, t in chunks)


def test_upload_and_hybrid_search(client, world):
    h = world.h(Role.ORG_ADMIN)
    r = upload(client, h, "Refund policy", REFUND_POLICY, "refund")
    assert r.status_code == 201 and r.json()["chunk_count"] == 2
    upload(client, h, "Shipping FAQ", SHIPPING_FAQ, "faq")

    hits = client.get("/kb/search", params={"q": "how many business days until my refund arrives"}, headers=h).json()
    assert hits[0]["document_title"] == "Refund policy"
    assert hits[0]["section"] == "Processing time"
    assert 0 <= hits[0]["similarity"] <= 1


def test_search_never_crosses_orgs(client, world):
    upload(client, world.h(Role.ORG_ADMIN, "b"), "Secret refund rules", REFUND_POLICY, "refund")
    hits = client.get("/kb/search", params={"q": "refund within 30 days"}, headers=world.h(Role.ORG_ADMIN, "a")).json()
    assert hits == []


def test_archived_documents_are_not_evidence(client, world):
    h = world.h(Role.ORG_ADMIN)
    doc = upload(client, h, "Refund policy", REFUND_POLICY, "refund").json()
    client.patch(f"/kb/documents/{doc['id']}", json={"status": "archived"}, headers=h)
    assert client.get("/kb/search", params={"q": "refund 30 days"}, headers=h).json() == []


def test_kb_permissions(client, world):
    assert upload(client, world.h(Role.QUALITY_MANAGER), "x", REFUND_POLICY).status_code == 403
    assert client.get("/kb/documents", headers=world.h(Role.SUPPORT_AGENT)).status_code == 403
    assert client.get("/kb/documents", headers=world.h(Role.REVIEWER)).status_code == 200


def test_cannot_read_other_org_document(client, world):
    doc = upload(client, world.h(Role.ORG_ADMIN, "b"), "B policy", REFUND_POLICY).json()
    assert client.get(f"/kb/documents/{doc['id']}", headers=world.h(Role.ORG_ADMIN, "a")).status_code == 404


def test_rejects_unsupported_files(client, world):
    r = upload(client, world.h(Role.ORG_ADMIN), "bin", "x" * 50, name="file.exe")
    assert r.status_code == 422
