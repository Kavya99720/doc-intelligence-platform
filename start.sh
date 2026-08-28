#!/bin/bash
uvicorn app.api.main:app --host 0.0.0.0 --port 8000 &
streamlit run app/dashboard.py --server.port ${PORT:-8501} --server.address 0.0.0.0 --server.headless true