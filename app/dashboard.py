import streamlit as st
import requests
import pandas as pd

st.set_page_config(page_title="Document Intelligence Platform", layout="wide")
st.title("📄 Enterprise Document Intelligence Platform")
st.caption("Upload an invoice or contract PDF to extract structured data and validate it automatically.")

API_URL = "http://127.0.0.1:8000/process-document"

uploaded_file = st.file_uploader("Upload a PDF document", type=["pdf"])

if uploaded_file is not None:
    if st.button("Process Document"):
        with st.spinner("Extracting and validating..."):
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")}
            response = requests.post(API_URL, files=files)

        if response.status_code == 200:
            result = response.json()
            data = result["extracted_data"]
            validation = result["validation"]

            status = validation["status"]
            if status == "APPROVED":
                st.success(f"Status: {status}")
            elif status == "NEEDS_REVIEW":
                st.warning(f"Status: {status}")
            else:
                st.error(f"Status: {status}")

            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Extracted Fields")
                st.json({k: v for k, v in data.items() if k not in ["line_items", "confidence_scores"]})

            with col2:
                st.subheader("Confidence Scores")
                conf_df = pd.DataFrame(
                    list(data.get("confidence_scores", {}).items()),
                    columns=["Field", "Confidence"]
                )
                st.dataframe(conf_df, use_container_width=True)

            st.subheader("Line Items")
            if data.get("line_items"):
                st.dataframe(pd.DataFrame(data["line_items"]), use_container_width=True)

            if validation["errors"]:
                st.subheader("❌ Errors")
                for e in validation["errors"]:
                    st.write(f"- {e}")

            if validation["warnings"]:
                st.subheader("⚠️ Warnings")
                for w in validation["warnings"]:
                    st.write(f"- {w}")

            if validation["review_needed_fields"]:
                st.subheader("🔍 Fields Needing Manual Review")
                st.write(", ".join(validation["review_needed_fields"]))
        else:
            st.error(f"Error: {response.status_code} - {response.text}")