import sys
from pathlib import Path

# `streamlit run app/dashboard.py` does not put the repository root on the
# import path, so add it before importing from the app package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app.dashboard_common import (  # noqa: E402
    api_request,
    display_value,
    esc,
    format_money,
    header,
    require_login,
    setup_page,
    status_badge,
)

setup_page()
require_login()  # nothing below is rendered until this passes

header("AI-powered extraction, validation, and review for invoices")

st.markdown(
    """
<div style="color: #8B96A5; font-size: 0.9rem; margin-bottom: 0.8rem;">
    Upload an invoice PDF to see AI extraction in action, or
    <a href="https://github.com/Kavya99720/doc-intelligence-platform/raw/main/data/sample_docs/sample_invoice.pdf" target="_blank" style="color: #2DD4BF;">download a sample invoice</a> to test with.
    PDF files only; the server enforces the size, page and time limits.
</div>
""",
    unsafe_allow_html=True,
)

uploaded_file = st.file_uploader(
    "Upload a PDF document", type=["pdf"], label_visibility="collapsed"
)

if uploaded_file is not None:
    if st.button("Process Document"):
        with st.spinner("Running OCR to AI extraction to validation..."):
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")}
            result = api_request("POST", "/process-document", files=files)

        if not result.ok:
            st.error(f"Error {result.status}: {result.message}" if result.status else result.message)
            if result.status == 422 and isinstance(result.data, dict) and result.data.get("id"):
                st.info(
                    f"The document was saved as #{result.data['id']} with status "
                    "EXTRACTION_FAILED. A reviewer can fill it in by hand in the Review queue."
                )
        else:
            payload = result.data
            data = payload["extracted_data"]
            validation = payload["validation"]
            status = validation["status"]

            st.markdown(
                f'<div style="margin: 1.5rem 0;">{status_badge(status)}</div>',
                unsafe_allow_html=True,
            )
            st.caption(f"Saved as document #{payload['id']}.")

            col1, col2 = st.columns([1.2, 1])

            with col1:
                st.markdown(
                    '<div class="card"><div class="card-title">Extracted Fields</div>',
                    unsafe_allow_html=True,
                )
                for key, value in data.items():
                    if key not in ["line_items", "confidence_scores"]:
                        label = key.replace("_", " ").title()
                        st.markdown(
                            f"""
                        <div class="field-row">
                            <span class="field-label">{esc(label)}</span>
                            <span class="field-value">{esc(display_value(key, value))}</span>
                        </div>
                        """,
                            unsafe_allow_html=True,
                        )
                st.markdown("</div>", unsafe_allow_html=True)

                if data.get("line_items"):
                    st.markdown(
                        '<div class="card"><div class="card-title">Line Items</div>',
                        unsafe_allow_html=True,
                    )
                    rows = [
                        {
                            "description": item.get("description"),
                            "quantity": item.get("quantity"),
                            "unit_price": format_money(item.get("unit_price")),
                            "total": format_money(item.get("total")),
                        }
                        for item in data["line_items"]
                    ]
                    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
                    st.markdown("</div>", unsafe_allow_html=True)

            with col2:
                st.markdown(
                    '<div class="card"><div class="card-title">Confidence Scores</div>',
                    unsafe_allow_html=True,
                )
                st.caption(
                    "Scores are reported by the model about itself and are not verified."
                )
                for field_name, score in data.get("confidence_scores", {}).items():
                    pct = int(score * 100)
                    color = "#2DD4BF" if score >= 0.85 else "#FBBF24" if score >= 0.6 else "#F87171"
                    label = field_name.replace("_", " ").title()
                    st.markdown(
                        f"""
                    <div style="margin-bottom: 0.8rem;">
                        <div style="display: flex; justify-content: space-between; font-size: 0.85rem; margin-bottom: 4px;">
                            <span style="color: #8B96A5;">{esc(label)}</span>
                            <span style="color: {color}; font-weight: 600;">{pct}%</span>
                        </div>
                        <div class="confidence-bar-bg">
                            <div class="confidence-bar-fill" style="width: {pct}%; background: {color};"></div>
                        </div>
                    </div>
                    """,
                        unsafe_allow_html=True,
                    )
                st.markdown("</div>", unsafe_allow_html=True)

                if validation["errors"]:
                    st.markdown(
                        '<div class="card"><div class="card-title" style="color: #F87171;">Errors</div>',
                        unsafe_allow_html=True,
                    )
                    for e in validation["errors"]:
                        st.markdown(
                            f'<div style="color: #F87171; font-size: 0.9rem; margin-bottom: 0.4rem;">- {esc(e)}</div>',
                            unsafe_allow_html=True,
                        )
                    st.markdown("</div>", unsafe_allow_html=True)

                if validation["warnings"]:
                    st.markdown(
                        '<div class="card"><div class="card-title" style="color: #FBBF24;">Warnings</div>',
                        unsafe_allow_html=True,
                    )
                    for w in validation["warnings"]:
                        st.markdown(
                            f'<div style="color: #FBBF24; font-size: 0.9rem; margin-bottom: 0.4rem;">- {esc(w)}</div>',
                            unsafe_allow_html=True,
                        )
                    st.markdown("</div>", unsafe_allow_html=True)

                if validation["review_needed_fields"]:
                    st.markdown(
                        '<div class="card"><div class="card-title" style="color: #FBBF24;">Needs Manual Review</div>',
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f'<div style="color: #E8ECF1; font-size: 0.9rem;">{esc(", ".join(validation["review_needed_fields"]))}</div>',
                        unsafe_allow_html=True,
                    )
                    st.markdown("</div>", unsafe_allow_html=True)
else:
    st.markdown(
        """
    <div class="card" style="text-align: center; padding: 3rem;">
        <div style="color: #8B96A5; font-size: 0.95rem;">Upload an invoice PDF above to begin extraction</div>
    </div>
    """,
        unsafe_allow_html=True,
    )
