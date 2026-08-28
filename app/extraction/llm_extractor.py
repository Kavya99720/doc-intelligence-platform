import os
import json
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

EXTRACTION_PROMPT = """You are a document data extraction engine. Extract structured invoice data from the raw text below.

Return ONLY valid JSON (no markdown, no explanation) matching this exact schema:
{{
  "invoice_number": string or null,
  "invoice_date": string or null,
  "due_date": string or null,
  "vendor_name": string or null,
  "vendor_gstin": string or null,
  "bill_to": string or null,
  "line_items": [{{"description": string, "quantity": number, "unit_price": number, "total": number}}],
  "subtotal": number or null,
  "tax_amount": number or null,
  "total_amount": number or null,
  "payment_terms": string or null,
  "confidence_scores": {{"field_name": float between 0 and 1 for each top-level field you extracted}}
}}

Raw document text:
{document_text}
"""

def extract_invoice_data(raw_text: str) -> dict:
    prompt = EXTRACTION_PROMPT.format(document_text=raw_text)

    response = client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=[{"role": "user", "content": prompt}],
        temperature=0
    )

    content = response.choices[0].message.content.strip()

    # Strip markdown code fences if present
    if content.startswith("```"):
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]

    return json.loads(content.strip())


if __name__ == "__main__":
    import sys
    from app.ocr.extractor import extract_text_from_pdf

    if len(sys.argv) < 2:
        print("Usage: python -m app.extraction.llm_extractor <path_to_pdf>")
    else:
        text = extract_text_from_pdf(sys.argv[1])
        result = extract_invoice_data(text)
        print(json.dumps(result, indent=2))