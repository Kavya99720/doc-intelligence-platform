import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app.dashboard_common import (  # noqa: E402
    api_request,
    header,
    money_to_input,
    require_login,
    setup_page,
    status_badge,
)

setup_page("Review queue")
require_login()  # nothing below is rendered until this passes

header("Review queue: documents that need a human look")

TEXT_FIELDS = [
    ("invoice_number", "Invoice number"),
    ("invoice_date", "Invoice date (YYYY-MM-DD)"),
    ("due_date", "Due date (YYYY-MM-DD)"),
    ("vendor_name", "Vendor name"),
    ("vendor_gstin", "Vendor GSTIN"),
    ("bill_to", "Bill to"),
    ("payment_terms", "Payment terms"),
    ("currency", "Currency (3-letter code, e.g. INR)"),
    ("subtotal", "Subtotal"),
    ("tax_amount", "Tax amount"),
    ("total_amount", "Total amount"),
]
MONEY_FIELDS = {"subtotal", "tax_amount", "total_amount"}
ITEM_COLUMNS = ["description", "quantity", "unit_price", "total"]

message = st.session_state.pop("review_message", None)
if message:
    st.success(message)

queue = api_request("GET", "/documents", params={"queue": "true", "limit": 100})
if not queue.ok:
    st.error(queue.message)
    st.stop()

items = queue.data["items"]
if not items:
    st.info("Nothing is waiting for review.")
    st.stop()

labels = {
    item["id"]: f"#{item['id']}  {item['filename']}  [{item['validation_status']}]" for item in items
}
doc_id = st.selectbox(
    "Document", list(labels), format_func=lambda i: labels[i], help="Newest first."
)

detail_result = api_request("GET", f"/documents/{doc_id}")
if not detail_result.ok:
    st.error(detail_result.message)
    st.stop()
doc = detail_result.data

st.markdown(status_badge(doc["validation_status"]), unsafe_allow_html=True)
validation = doc["validation"]
if doc.get("extraction_error"):
    st.error(f"Extraction failed: {doc['extraction_error']}. Fill the fields in by hand.")
for text in validation["errors"]:
    st.error(text)
for text in validation["warnings"]:
    st.warning(text)
if validation["review_needed_fields"]:
    st.info("Fields to check: " + ", ".join(validation["review_needed_fields"]))

data = doc.get("extracted_data") or {}
original = {}
for name, _label in TEXT_FIELDS:
    value = data.get(name)
    original[name] = money_to_input(value) if name in MONEY_FIELDS else ("" if value is None else str(value))
original_items = [
    {
        "description": str(item.get("description") or ""),
        "quantity": "" if item.get("quantity") is None else str(item.get("quantity")),
        "unit_price": money_to_input(item.get("unit_price")),
        "total": money_to_input(item.get("total")),
    }
    for item in (data.get("line_items") or [])
    if isinstance(item, dict)
]

left, right = st.columns([1, 1.2])

with left:
    st.markdown('<div class="card-title">Document text</div>', unsafe_allow_html=True)
    st.text_area(
        "Text read from the PDF",
        value=doc.get("raw_text") or "",
        height=620,
        disabled=True,
        label_visibility="collapsed",
        key=f"text_{doc_id}",
    )

with right:
    st.markdown('<div class="card-title">Review</div>', unsafe_allow_html=True)
    with st.form(f"review_form_{doc_id}"):
        values = {}
        for name, label in TEXT_FIELDS:
            values[name] = st.text_input(label, value=original[name], key=f"{doc_id}_{name}")

        st.caption("Line items (add, edit or delete rows)")
        edited = st.data_editor(
            pd.DataFrame(original_items, columns=ITEM_COLUMNS),
            num_rows="dynamic",
            width="stretch",
            key=f"{doc_id}_items",
        )

        reviewer = st.text_input(
            "Your name",
            help="Free text. It is recorded as typed and is NOT verified.",
            max_chars=100,
        )
        st.caption(
            "The reviewer name is not verified: anyone who can open this dashboard "
            "can type any name. This is not authenticated review."
        )
        notes = st.text_area("Notes (optional)", max_chars=2000)
        decision = st.radio(
            "Decision",
            ["accept", "correct", "reject"],
            horizontal=True,
            help="accept: the extraction is right. correct: save the changes above. "
            "reject: the document is not usable.",
        )
        submitted = st.form_submit_button("Submit review")

if submitted:
    corrections = {}
    for name, _label in TEXT_FIELDS:
        if values[name].strip() != original[name].strip():
            corrections[name] = values[name].strip()
    edited_items = [
        {col: ("" if pd.isna(row[col]) else str(row[col]).strip()) for col in ITEM_COLUMNS}
        for row in edited.to_dict("records")
    ]
    edited_items = [row for row in edited_items if any(row.values())]
    if edited_items != original_items:
        corrections["line_items"] = edited_items

    if not reviewer.strip():
        st.warning("Please enter your name.")
    elif decision == "accept" and corrections:
        st.warning("You changed some fields. Choose 'correct' to save them, or undo the changes.")
    elif decision == "reject" and corrections:
        st.warning("Changes are not saved with 'reject'. Undo them or choose 'correct'.")
    elif decision == "correct" and not corrections:
        st.warning("Nothing was changed. Choose 'accept' if the extraction is right.")
    else:
        body = {"decision": decision, "reviewed_by": reviewer.strip(), "notes": notes or None}
        if decision == "correct":
            body["corrections"] = corrections
        result = api_request("POST", f"/documents/{doc_id}/review", json=body)
        if result.ok:
            text = f"Document #{doc_id} reviewed: {decision}."
            revalidation = (result.data or {}).get("revalidation")
            if revalidation and revalidation.get("errors"):
                text += " Note: the corrected values still fail a check: " + "; ".join(
                    revalidation["errors"]
                )
            st.session_state["review_message"] = text
            st.rerun()
        else:
            st.error(result.message)
