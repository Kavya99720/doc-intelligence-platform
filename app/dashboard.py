import streamlit as st
import requests
import pandas as pd

st.set_page_config(
    page_title="Document Intelligence Platform",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="collapsed"
)

API_URL = "http://127.0.0.1:8000/process-document"

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', sans-serif;
}

.stApp {
    background-color: #0F1419;
}

.main-header {
    padding: 2rem 0 1rem 0;
    border-bottom: 1px solid #2A3441;
    margin-bottom: 2rem;
}

.main-title {
    font-size: 2rem;
    font-weight: 700;
    color: #E8ECF1;
    margin: 0;
    letter-spacing: -0.02em;
}

.main-subtitle {
    color: #8B96A5;
    font-size: 0.95rem;
    margin-top: 0.4rem;
}

.accent-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #2DD4BF;
    margin-right: 8px;
    box-shadow: 0 0 8px #2DD4BF;
}

.card {
    background: #161C24;
    border: 1px solid #2A3441;
    border-radius: 12px;
    padding: 1.5rem;
    margin-bottom: 1rem;
}

.card-title {
    font-size: 0.85rem;
    font-weight: 600;
    color: #8B96A5;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 1rem;
}

.field-row {
    display: flex;
    justify-content: space-between;
    padding: 0.6rem 0;
    border-bottom: 1px solid #1F2937;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.9rem;
}

.field-label {
    color: #8B96A5;
}

.field-value {
    color: #E8ECF1;
    font-weight: 500;
}

.status-badge {
    display: inline-block;
    padding: 0.4rem 1rem;
    border-radius: 20px;
    font-weight: 600;
    font-size: 0.85rem;
    letter-spacing: 0.02em;
}

.status-approved {
    background: rgba(45, 212, 191, 0.15);
    color: #2DD4BF;
    border: 1px solid rgba(45, 212, 191, 0.3);
}

.status-review {
    background: rgba(251, 191, 36, 0.15);
    color: #FBBF24;
    border: 1px solid rgba(251, 191, 36, 0.3);
}

.status-rejected {
    background: rgba(248, 113, 113, 0.15);
    color: #F87171;
    border: 1px solid rgba(248, 113, 113, 0.3);
}

.confidence-bar-bg {
    background: #1F2937;
    border-radius: 4px;
    height: 6px;
    width: 100%;
    overflow: hidden;
}

.confidence-bar-fill {
    height: 100%;
    border-radius: 4px;
}

[data-testid="stFileUploader"] {
    background: #161C24;
    border: 1px dashed #2A3441;
    border-radius: 12px;
    padding: 1rem;
}

.stButton button {
    background: #2DD4BF;
    color: #0F1419;
    font-weight: 600;
    border: none;
    border-radius: 8px;
    padding: 0.6rem 1.5rem;
}

.stButton button:hover {
    background: #14B8A6;
}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="main-header">
    <div class="main-title"><span class="accent-dot"></span>Document Intelligence Platform</div>
    <div class="main-subtitle">AI-powered extraction, validation, and audit for invoices &amp; contracts</div>
</div>
""", unsafe_allow_html=True)

st.markdown("""
<div style="color: #8B96A5; font-size: 0.9rem; margin-bottom: 0.8rem;">
    Upload an invoice PDF to see AI extraction in action, or
    <a href="https://github.com/Kavya99720/doc-intelligence-platform/raw/main/data/sample_docs/sample_invoice.pdf" target="_blank" style="color: #2DD4BF;">download a sample invoice</a> to test with.
</div>
""", unsafe_allow_html=True)

uploaded_file = st.file_uploader("Upload a PDF document", type=["pdf"], label_visibility="collapsed")

if uploaded_file is not None:
    if st.button("Process Document", use_container_width=False):
        with st.spinner("Running OCR to AI extraction to validation..."):
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")}
            response = requests.post(API_URL, files=files)

        if response.status_code == 200:
            result = response.json()
            data = result["extracted_data"]
            validation = result["validation"]
            status = validation["status"]

            status_class = {
                "APPROVED": "status-approved",
                "NEEDS_REVIEW": "status-review",
                "REJECTED": "status-rejected"
            }.get(status, "status-review")

            st.markdown(f"""
            <div style="margin: 1.5rem 0;">
                <span class="status-badge {status_class}">{status.replace('_', ' ')}</span>
            </div>
            """, unsafe_allow_html=True)

            col1, col2 = st.columns([1.2, 1])

            with col1:
                st.markdown('<div class="card"><div class="card-title">Extracted Fields</div>', unsafe_allow_html=True)
                for key, value in data.items():
                    if key not in ["line_items", "confidence_scores"]:
                        label = key.replace("_", " ").title()
                        st.markdown(f"""
                        <div class="field-row">
                            <span class="field-label">{label}</span>
                            <span class="field-value">{value}</span>
                        </div>
                        """, unsafe_allow_html=True)
                st.markdown('</div>', unsafe_allow_html=True)

                if data.get("line_items"):
                    st.markdown('<div class="card"><div class="card-title">Line Items</div>', unsafe_allow_html=True)
                    st.dataframe(pd.DataFrame(data["line_items"]), use_container_width=True, hide_index=True)
                    st.markdown('</div>', unsafe_allow_html=True)

            with col2:
                st.markdown('<div class="card"><div class="card-title">Confidence Scores</div>', unsafe_allow_html=True)
                for field, score in data.get("confidence_scores", {}).items():
                    pct = int(score * 100)
                    color = "#2DD4BF" if score >= 0.85 else "#FBBF24" if score >= 0.6 else "#F87171"
                    label = field.replace("_", " ").title()
                    st.markdown(f"""
                    <div style="margin-bottom: 0.8rem;">
                        <div style="display: flex; justify-content: space-between; font-size: 0.85rem; margin-bottom: 4px;">
                            <span style="color: #8B96A5;">{label}</span>
                            <span style="color: {color}; font-weight: 600;">{pct}%</span>
                        </div>
                        <div class="confidence-bar-bg">
                            <div class="confidence-bar-fill" style="width: {pct}%; background: {color};"></div>
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
                st.markdown('</div>', unsafe_allow_html=True)

                if validation["errors"]:
                    st.markdown('<div class="card"><div class="card-title" style="color: #F87171;">Errors</div>', unsafe_allow_html=True)
                    for e in validation["errors"]:
                        st.markdown(f'<div style="color: #F87171; font-size: 0.9rem; margin-bottom: 0.4rem;">- {e}</div>', unsafe_allow_html=True)
                    st.markdown('</div>', unsafe_allow_html=True)

                if validation["warnings"]:
                    st.markdown('<div class="card"><div class="card-title" style="color: #FBBF24;">Warnings</div>', unsafe_allow_html=True)
                    for w in validation["warnings"]:
                        st.markdown(f'<div style="color: #FBBF24; font-size: 0.9rem; margin-bottom: 0.4rem;">- {w}</div>', unsafe_allow_html=True)
                    st.markdown('</div>', unsafe_allow_html=True)

                if validation["review_needed_fields"]:
                    st.markdown('<div class="card"><div class="card-title" style="color: #FBBF24;">Needs Manual Review</div>', unsafe_allow_html=True)
                    st.markdown(f'<div style="color: #E8ECF1; font-size: 0.9rem;">{", ".join(validation["review_needed_fields"])}</div>', unsafe_allow_html=True)
                    st.markdown('</div>', unsafe_allow_html=True)
        else:
            st.error(f"Error {response.status_code}: {response.text}")
else:
    st.markdown("""
    <div class="card" style="text-align: center; padding: 3rem;">
        <div style="color: #8B96A5; font-size: 0.95rem;">Upload an invoice or contract PDF above to begin extraction</div>
    </div>
    """, unsafe_allow_html=True)
