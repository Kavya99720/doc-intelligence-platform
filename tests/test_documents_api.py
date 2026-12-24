import json

from tests.helpers import (
    API_HEADERS,
    GOOD_MODEL,
    GOOD_MODEL_JSON,
    make_text_pdf,
)

NO_SCORES_JSON = json.dumps({**GOOD_MODEL, "confidence_scores": {}})


def process(client, fake_model, tmp_path, reply):
    fake_model.reply(*reply) if isinstance(reply, (list, tuple)) else fake_model.reply(reply)
    path = make_text_pdf(tmp_path / "src.pdf")
    return client.post(
        "/process-document",
        files={"file": ("invoice.pdf", path.read_bytes(), "application/pdf")},
        headers=API_HEADERS,
    )


def make_doc(client, fake_model, tmp_path, kind="approved"):
    if kind == "approved":
        response = process(client, fake_model, tmp_path, GOOD_MODEL_JSON)
    elif kind == "needs_review":
        response = process(client, fake_model, tmp_path, NO_SCORES_JSON)
    else:  # extraction failed
        response = process(client, fake_model, tmp_path, ["not json", "still not json"])
    return response.json()["id"], response


def review(client, doc_id, **body):
    return client.post(f"/documents/{doc_id}/review", json=body, headers=API_HEADERS)


def get(client, path):
    return client.get(path, headers=API_HEADERS)


# ---- basic endpoints -------------------------------------------------------

def test_root_and_health_are_open(client):
    assert client.get("/").status_code == 200
    health = client.get("/health")
    assert health.status_code == 200 and health.json() == {"status": "ok"}


def test_document_detail_and_real_404(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path)
    detail = get(client, f"/documents/{doc_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["validation_status"] == "APPROVED"
    assert body["review_status"] == "NOT_REVIEWED"
    assert "INV-2026-00123" in body["raw_text"]
    assert body["validation"]["errors"] == []

    missing = get(client, "/documents/99999")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Document not found."}
    assert get(client, "/documents/abc").status_code == 422


def test_documents_need_the_key(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path)
    assert client.get(f"/documents/{doc_id}").status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.post(f"/documents/{doc_id}/review", json={}).status_code == 401


# ---- listing -----------------------------------------------------------------

def test_listing_filters_queue_and_pagination(client, fake_model, tmp_path):
    approved, _ = make_doc(client, fake_model, tmp_path, "approved")
    needs_review, _ = make_doc(client, fake_model, tmp_path, "needs_review")
    failed, _ = make_doc(client, fake_model, tmp_path, "failed")

    everything = get(client, "/documents").json()
    assert everything["total"] == 3
    assert [i["id"] for i in everything["items"]] == [failed, needs_review, approved]  # newest first

    queue = get(client, "/documents?queue=true").json()
    assert {i["id"] for i in queue["items"]} == {needs_review, failed}

    only_approved = get(client, "/documents?status=APPROVED").json()
    assert [i["id"] for i in only_approved["items"]] == [approved]

    page = get(client, "/documents?limit=1&offset=1").json()
    assert page["total"] == 3 and len(page["items"]) == 1

    assert get(client, "/documents?limit=0").status_code == 422
    assert get(client, "/documents?status=BOGUS").status_code == 422

    assert review(client, needs_review, decision="accept", reviewed_by="Tester").status_code == 200
    queue = get(client, "/documents?queue=true").json()
    assert {i["id"] for i in queue["items"]} == {failed}


# ---- extraction failure --------------------------------------------------------

def test_failed_extraction_is_stored_and_returns_422(client, fake_model, tmp_path):
    doc_id, response = make_doc(client, fake_model, tmp_path, "failed")
    assert response.status_code == 422
    assert response.json()["status"] == "EXTRACTION_FAILED"
    detail = get(client, f"/documents/{doc_id}").json()
    assert detail["validation_status"] == "EXTRACTION_FAILED"
    assert detail["extraction_error"]
    assert detail["extracted_data"] == {}
    assert "INV-2026-00123" in detail["raw_text"]


def test_failed_extraction_can_be_filled_in_by_hand(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path, "failed")
    assert review(client, doc_id, decision="accept", reviewed_by="Tester").status_code == 422

    done = review(
        client, doc_id, decision="correct", reviewed_by="Tester",
        corrections={"invoice_number": "N-1", "invoice_date": "2026-01-01", "vendor_name": "V",
                     "currency": "INR", "total_amount": "100.00"},
    )
    assert done.status_code == 200
    assert done.json()["corrected_data"]["total_amount"] == {"amount_minor": 10000, "currency": "INR"}
    assert done.json()["review_status"] == "REVIEWED_CORRECTED"


# ---- review workflow -------------------------------------------------------------

def test_accept_records_the_reviewer_and_blocks_a_second_review(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path, "needs_review")
    before = get(client, f"/documents/{doc_id}").json()["extracted_data"]

    first = review(client, doc_id, decision="accept", reviewed_by="  Test Reviewer ", notes="Looks fine")
    assert first.status_code == 200
    assert first.json()["review_status"] == "REVIEWED_ACCEPTED"

    detail = get(client, f"/documents/{doc_id}").json()
    assert detail["reviewed_by"] == "Test Reviewer"
    assert detail["reviewed_at"] and detail["review_notes"] == "Looks fine"
    assert detail["extracted_data"] == before  # the original is untouched

    second = review(client, doc_id, decision="reject", reviewed_by="Someone Else")
    assert second.status_code == 409
    assert get(client, f"/documents/{doc_id}").json()["review_status"] == "REVIEWED_ACCEPTED"


def test_correct_keeps_the_original_and_revalidates(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path, "needs_review")
    response = review(
        client, doc_id, decision="correct", reviewed_by="Tester",
        corrections={"total_amount": "50,000.00", "vendor_name": "Fixed Vendor"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["review_status"] == "REVIEWED_CORRECTED"
    assert body["corrected_data"]["total_amount"]["amount_minor"] == 5000000
    assert any("Total mismatch" in e for e in body["revalidation"]["errors"])

    detail = get(client, f"/documents/{doc_id}").json()
    assert detail["extracted_data"]["total_amount"]["amount_minor"] == 4012000
    assert detail["corrected_data"]["vendor_name"] == "Fixed Vendor"


def test_reject_decision(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path, "needs_review")
    response = review(client, doc_id, decision="reject", reviewed_by="Tester", notes="Wrong vendor")
    assert response.status_code == 200
    assert response.json()["review_status"] == "REVIEWED_REJECTED"


def test_bad_review_requests_are_422_and_change_nothing(client, fake_model, tmp_path):
    doc_id, _ = make_doc(client, fake_model, tmp_path, "needs_review")
    bad_bodies = [
        {"decision": "correct", "reviewed_by": "T", "corrections": {"total_amount": "abc"}},
        {"decision": "correct", "reviewed_by": "T", "corrections": {"nonsense": "x"}},
        {"decision": "correct", "reviewed_by": "T"},
        {"decision": "correct", "reviewed_by": "T", "corrections": {}},
        {"decision": "accept", "reviewed_by": "T", "corrections": {"vendor_name": "x"}},
        {"decision": "reject", "reviewed_by": "T", "corrections": {"vendor_name": "x"}},
        {"decision": "accept", "reviewed_by": "   "},
        {"decision": "accept", "reviewed_by": "T", "unexpected": 1},
        {"decision": "maybe", "reviewed_by": "T"},
    ]
    for body in bad_bodies:
        assert review(client, doc_id, **body).status_code == 422, body
    assert get(client, f"/documents/{doc_id}").json()["review_status"] == "NOT_REVIEWED"


def test_review_of_a_missing_document_is_404(client):
    assert review(client, 12345, decision="accept", reviewed_by="T").status_code == 404
