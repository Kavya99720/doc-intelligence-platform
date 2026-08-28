from typing import List, Dict

CONFIDENCE_THRESHOLD = 0.85
REQUIRED_FIELDS = ["invoice_number", "invoice_date", "total_amount", "vendor_name"]


def validate_invoice(data: dict) -> Dict:
    """
    Runs business rule checks on extracted invoice data.
    Returns a validation report with status, errors, warnings,
    and a list of fields flagged for manual review.
    """
    errors: List[str] = []
    warnings: List[str] = []
    review_needed: List[str] = []

    # 1. Required field presence check
    for field in REQUIRED_FIELDS:
        if not data.get(field):
            errors.append(f"Missing required field: {field}")

    # 2. Line item total vs subtotal check
    line_items = data.get("line_items", [])
    if line_items:
        computed_subtotal = sum(
            (item.get("total") or 0) for item in line_items
        )
        stated_subtotal = data.get("subtotal")
        if stated_subtotal is not None:
            if abs(computed_subtotal - stated_subtotal) > 1.0:
                errors.append(
                    f"Subtotal mismatch: line items sum to {computed_subtotal}, "
                    f"but stated subtotal is {stated_subtotal}"
                )

    # 3. Subtotal + tax = total check
    subtotal = data.get("subtotal")
    tax = data.get("tax_amount")
    total = data.get("total_amount")
    if subtotal is not None and tax is not None and total is not None:
        if abs((subtotal + tax) - total) > 1.0:
            errors.append(
                f"Total mismatch: subtotal ({subtotal}) + tax ({tax}) "
                f"!= total_amount ({total})"
            )

    # 4. Due date should not be before invoice date
    if data.get("invoice_date") and data.get("due_date"):
        if data["due_date"] < data["invoice_date"]:
            warnings.append("Due date is earlier than invoice date")

    # 5. Confidence-based review flagging
    confidence_scores = data.get("confidence_scores", {})
    for field, score in confidence_scores.items():
        if score < CONFIDENCE_THRESHOLD:
            review_needed.append(field)

    status = "REJECTED" if errors else ("NEEDS_REVIEW" if (warnings or review_needed) else "APPROVED")

    return {
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "review_needed_fields": review_needed
    }


if __name__ == "__main__":
    import sys, json
    from app.ocr.extractor import extract_text_from_pdf
    from app.extraction.llm_extractor import extract_invoice_data

    if len(sys.argv) < 2:
        print("Usage: python -m app.validation.rules_engine <path_to_pdf>")
    else:
        text = extract_text_from_pdf(sys.argv[1])
        extracted = extract_invoice_data(text)
        report = validate_invoice(extracted)
        print(json.dumps(report, indent=2))