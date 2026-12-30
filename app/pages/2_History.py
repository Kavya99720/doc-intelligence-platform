import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app.dashboard_common import (  # noqa: E402
    api_download,
    api_request,
    display_value,
    format_money,
    header,
    require_login,
    setup_page,
    status_badge,
)

setup_page("History")
require_login()  # nothing below is rendered until this passes

header("History: every processed document (read-only)")

PAGE_SIZE = 20
VALIDATION_OPTIONS = ["(all)", "APPROVED", "NEEDS_REVIEW", "REJECTED", "EXTRACTION_FAILED"]
REVIEW_OPTIONS = ["(all)", "NOT_REVIEWED", "REVIEWED_ACCEPTED", "REVIEWED_CORRECTED", "REVIEWED_REJECTED"]

col_a, col_b, col_c = st.columns(3)
status = col_a.selectbox("Validation status", VALIDATION_OPTIONS)
review_status = col_b.selectbox("Review status", REVIEW_OPTIONS)
page = int(col_c.number_input("Page", min_value=1, value=1, step=1))

params = {"limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
if status != "(all)":
    params["status"] = status
if review_status != "(all)":
    params["review_status"] = review_status

listing = api_request("GET", "/documents", params=params)
if not listing.ok:
    st.error(listing.message)
    st.stop()

items = listing.data["items"]
st.caption(f"{listing.data['total']} document(s) match. Showing page {page}.")
if not items:
    st.info("No documents on this page.")
    st.stop()

st.dataframe(pd.DataFrame(items), width="stretch", hide_index=True)

# The Excel export follows the two filters above (all pages, not just this one).
filter_params = {k: v for k, v in params.items() if k in ("status", "review_status")}
excel = api_download("/documents/export.xlsx", params=filter_params)
if excel.ok:
    st.download_button(
        "Download all matching documents as Excel",
        data=excel.content,
        file_name="invoices.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
else:
    st.warning(f"Excel export is not available: {excel.message}")

doc_id = st.selectbox("Open a document", [item["id"] for item in items])
detail_result = api_request("GET", f"/documents/{doc_id}")
if not detail_result.ok:
    st.error(detail_result.message)
    st.stop()
doc = detail_result.data

pdf = api_download(f"/documents/{doc_id}/summary.pdf")
if pdf.ok:
    st.download_button(
        "Download PDF summary of this document",
        data=pdf.content,
        file_name=f"invoice-{doc_id}-summary.pdf",
        mime="application/pdf",
    )
else:
    st.caption(f"PDF summary not available: {pdf.message}")

st.markdown(status_badge(doc["validation_status"]), unsafe_allow_html=True)
st.write(
    f"Review status: **{doc['review_status']}**"
    + (f", by *{doc['reviewed_by']}* (name not verified)" if doc.get("reviewed_by") else "")
)
if doc.get("review_notes"):
    st.write(f"Notes: {doc['review_notes']}")


def fields_frame(data):
    rows = []
    for key, value in (data or {}).items():
        if key in ("line_items", "confidence_scores"):
            continue
        rows.append({"field": key, "value": display_value(key, value)})
    return pd.DataFrame(rows, columns=["field", "value"])


def items_frame(data):
    rows = [
        {
            "description": item.get("description"),
            "quantity": item.get("quantity"),
            "unit_price": format_money(item.get("unit_price")),
            "total": format_money(item.get("total")),
        }
        for item in ((data or {}).get("line_items") or [])
        if isinstance(item, dict)
    ]
    return pd.DataFrame(rows, columns=["description", "quantity", "unit_price", "total"])


left, right = st.columns(2)
with left:
    st.subheader("Extracted by the model")
    st.dataframe(fields_frame(doc.get("extracted_data")), width="stretch", hide_index=True)
    st.dataframe(items_frame(doc.get("extracted_data")), width="stretch", hide_index=True)
with right:
    if doc.get("corrected_data"):
        st.subheader("After correction")
        st.dataframe(fields_frame(doc["corrected_data"]), width="stretch", hide_index=True)
        st.dataframe(items_frame(doc["corrected_data"]), width="stretch", hide_index=True)
    else:
        st.subheader("Validation")
        validation = doc["validation"]
        for text in validation["errors"]:
            st.error(text)
        for text in validation["warnings"]:
            st.warning(text)
        if doc.get("extraction_error"):
            st.error(f"Extraction failed: {doc['extraction_error']}")

with st.expander("Text read from the PDF"):
    st.text(doc.get("raw_text") or "")
