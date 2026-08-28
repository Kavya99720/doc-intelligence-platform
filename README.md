\# AI-Powered Document Intelligence \& Intelligent Data Extraction Platform



An end-to-end AI system that automatically extracts, validates, and audits structured data from invoices and contracts — combining OCR, LLM-based extraction, and a business rules engine into a production-style pipeline.



\## Overview



Manually reviewing invoices and contracts is slow and error-prone. This platform automates that process: it reads a PDF (scanned or digital), uses an LLM to pull out structured fields with confidence scores, validates the data against business rules, flags anything that needs human review, and stores a full audit trail — all through a REST API and an interactive dashboard.



\## Features



\- \*\*OCR Pipeline\*\* — PyMuPDF for digital text, Tesseract OCR fallback for scanned documents

\- \*\*LLM-Based Extraction\*\* — Groq/GPT-OSS extracts structured JSON with a strict schema

\- \*\*Confidence Scoring\*\* — every extracted field includes a confidence score

\- \*\*Business Rules Validation\*\* — checks totals, dates, required fields; flags mismatches

\- \*\*Human-Review Workflow\*\* — low-confidence fields are automatically flagged for manual review

\- \*\*Persistence \& Audit Trail\*\* — every document, extraction, and validation result stored in PostgreSQL

\- \*\*REST API\*\* — FastAPI backend with interactive Swagger docs

\- \*\*Interactive Dashboard\*\* — Streamlit UI for uploading and reviewing documents

\- \*\*Automated Tests\*\* — Pytest test suite for the validation engine

\- \*\*Containerized\*\* — fully Dockerized for consistent, portable deployment



\## Architecture

