FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Install system dependencies: Tesseract OCR + build tools
RUN apt-get update && apt-get install -y \
    tesseract-ocr \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as a normal user, not root. Uploads are written under data/uploads.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p data/uploads \
    && chmod +x start.sh \
    && chown -R appuser:appuser /app
USER appuser

# Only the dashboard port is meant to be public. The API listens on
# 127.0.0.1:8000 inside the container (see start.sh).
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python scripts/healthcheck.py

CMD ["./start.sh"]
