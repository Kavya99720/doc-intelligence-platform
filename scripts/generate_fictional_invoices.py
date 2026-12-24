"""Generate a set of FICTIONAL invoices with exact ground truth.

Usage (from the repository root):
    python scripts\\generate_fictional_invoices.py [--out data/eval]

Everything here is made up: company names, GSTINs, amounts and dates. Nothing
is copied from a real document. The generator writes the PDFs and the labels
together, so the labels are exact by construction. The seed is fixed, so the
same files (and the same labels) come out every time.

Layout of the output folder:
    dev/      development part: used to look at results and choose the
              confidence threshold
    heldout/  held-out part: used once, with a threshold already chosen
    manifest.json

Ground truth (``<name>.json``) holds the printed values in the stored shape
(money as integer minor units). Two rules follow the project:
  * an ambiguous day/month order (for example 05/08/2026) is labelled null;
  * ``expected_status`` is what the rules engine says for the ground-truth
    data when confidence scores are ignored. The model's own confidence
    scores can legitimately change the final status.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from app.core.parsing import decimal_to_plain_string, parse_date  # noqa: E402
from app.validation.rules_engine import validate_invoice  # noqa: E402

SEED = 20260101
FIXED_TODAY = date(2027, 1, 1)  # keeps expected_status independent of the run date

VENDORS = [
    "Bluefern Supplies Pvt Ltd",
    "Quillon Stationers LLP",
    "Harbor and Pine Trading Co",
    "Tamarind Logistics Pvt Ltd",
    "Zephyr Office Works",
    "Marigold Tools Ltd",
    "Copperleaf Foods Pvt Ltd",
    "Lumen Print Studio",
    "Saffron Hardware Co",
    "Orchid Cloud Services",
]
CUSTOMERS = [
    "Demo Customer Alpha Pvt Ltd",
    "Sampleton Retail Co",
    "Example Works LLP",
    "Fictional Foods Ltd",
    "Placeholder Trading Co",
]
LONG_VENDOR = "International Consolidated Fictional Trading and Distribution Company Private Limited"
LONG_CUSTOMER = "The Imaginary Regional Cooperative Society for Sample Goods and Services Limited"
ITEM_NAMES = [
    "Office Chairs", "Desk Lamps", "A4 Paper Reams", "Printer Toner", "Standing Desks",
    "Whiteboard Markers", "Network Cables", "USB Hubs", "Filing Cabinets", "Notebooks",
    "Monitor Stands", "Cleaning Supplies", "Packing Tape", "Wall Clocks", "Shredders",
]
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December",
]
LABEL_SETS = [
    {"title": "INVOICE", "number": "Invoice Number", "date": "Invoice Date", "due": "Due Date",
     "vendor": "Bill From", "tax_id": "GSTIN", "customer": "Bill To", "subtotal": "Subtotal",
     "tax": "Tax", "total": "Total Amount Due", "terms": "Payment Terms"},
    {"title": "TAX INVOICE", "number": "Invoice No.", "date": "Date of Issue", "due": "Payment Due",
     "vendor": "Vendor", "tax_id": "Tax ID", "customer": "Customer", "subtotal": "Net Amount",
     "tax": "VAT/GST", "total": "Grand Total", "terms": "Terms"},
    {"title": "Invoice", "number": "Inv #", "date": "Dated", "due": "Pay By",
     "vendor": "From", "tax_id": "GSTIN", "customer": "Billed To", "subtotal": "Sub-total",
     "tax": "Tax Amount", "total": "Total", "terms": "Payment terms"},
]

DEFAULTS = dict(
    labels=0, currency="INR", money_style="comma", symbol="INR ", currency_line=False,
    date_style="iso", n_items=3, tax_rate=18, gstin=True, omit=(), break_=None,
    scanned=False, distractors=False, decimal_qty=False, terms="Net 30 days",
    force_ambiguous=False, lines_per_page=44, long_names=False,
)


def spec(name: str, split: str, **overrides) -> dict:
    return {**DEFAULTS, "name": name, "split": split, **overrides}


SPECS = [
    spec("clean_inr_iso", "dev"),
    spec("clean_usd_plain", "dev", currency="USD", money_style="plain", symbol="USD ",
         gstin=False, labels=1, tax_rate=8),
    spec("clean_eur_european", "heldout", currency="EUR", money_style="european",
         symbol="EUR ", gstin=False, labels=2, tax_rate=19),
    spec("inr_rs_prefix_indian", "dev", symbol="Rs. ", money_style="indian", labels=2, n_items=4),
    spec("date_dmy_slash", "dev", date_style="dmy_slash"),
    spec("date_ambiguous", "heldout", date_style="dmy_slash", force_ambiguous=True, labels=1),
    spec("date_month_name", "dev", date_style="month_name", labels=1),
    spec("missing_due_date", "dev", omit=("due_date",)),
    spec("missing_invoice_number", "heldout", omit=("invoice_number",), labels=2),
    spec("wrong_total", "dev", break_="total"),
    spec("wrong_subtotal", "heldout", break_="subtotal", labels=1),
    spec("no_currency_marks", "dev", currency=None, symbol="", money_style="plain"),
    spec("dollar_sign_only", "heldout", currency=None, symbol="$", gstin=False, labels=2),
    spec("currency_line_only", "dev", symbol="", currency_line=True, labels=2),
    spec("many_items", "heldout", n_items=9, labels=2),
    spec("multi_page", "dev", n_items=14, lines_per_page=20),
    spec("scanned_clean", "dev"),
    spec("scanned_multi_page", "heldout", n_items=12, lines_per_page=20, labels=1),
    spec("distractor_numbers_and_dates", "dev", distractors=True, labels=1),
    spec("decimal_quantities", "heldout", decimal_qty=True, labels=2),
    spec("zero_tax", "dev", tax_rate=0, gstin=False),
    spec("minimal_fields", "heldout", omit=("due_date", "bill_to", "payment_terms"), gstin=False),
    spec("long_names", "dev", long_names=True, labels=1),
    spec("gbp_plain", "heldout", currency="GBP", symbol="GBP ", money_style="plain",
         gstin=False, labels=1, tax_rate=20),
    spec("payment_terms_on_receipt", "dev", terms="Due on receipt", labels=2),
]
# The scanned cases are image-only PDFs so that the OCR path is exercised.
SPECS[16]["scanned"] = True
SPECS[17]["scanned"] = True


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------

def indian_group(digits: str) -> str:
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def fmt_amount(minor: int, style: str, symbol: str) -> str:
    major, frac = divmod(abs(minor), 100)
    if style == "plain":
        body = f"{major}.{frac:02d}"
    elif style == "comma":
        body = f"{major:,}.{frac:02d}"
    elif style == "indian":
        body = f"{indian_group(str(major))}.{frac:02d}"
    elif style == "european":
        body = f"{major:,}".replace(",", ".") + f",{frac:02d}"
    else:
        raise ValueError(style)
    return f"{symbol}{body}"


def fmt_date(value: date, style: str) -> str:
    if style == "iso":
        return value.isoformat()
    if style == "dmy_slash":
        return f"{value.day:02d}/{value.month:02d}/{value.year}"
    if style == "month_name":
        return f"{value.day} {MONTH_NAMES[value.month - 1]} {value.year}"
    raise ValueError(style)


def label_date(value: date, style: str) -> tuple[str, str | None]:
    """(printed text, ground-truth ISO date or None when ambiguous)."""
    printed = fmt_date(value, style)
    if style == "dmy_slash":
        parsed = parse_date(printed)  # applies the project's ambiguity rule
        return printed, parsed.isoformat() if parsed else None
    return printed, value.isoformat()


def money(minor: int, currency: str | None) -> dict:
    return {"amount_minor": minor, "currency": currency}


def make_gstin(rng: random.Random) -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    state = rng.choice(["29", "27", "07", "33", "24"])
    return (
        state
        + "".join(rng.choice(letters) for _ in range(5))
        + f"{rng.randint(0, 9999):04d}"
        + rng.choice(letters)
        + str(rng.randint(1, 9))
        + "Z"
        + rng.choice("0123456789ABCDEFGH")
    )


def pick_dates(rng: random.Random, force_ambiguous: bool) -> tuple[date, date]:
    if force_ambiguous:
        while True:
            day, month = rng.randint(1, 12), rng.randint(1, 12)
            if day != month:
                break
        invoice = date(2026, month, day)
        due = invoice + timedelta(days=30)
        for offset in range(28, 46):
            candidate = invoice + timedelta(days=offset)
            if candidate.day <= 12 and candidate.month <= 12 and candidate.day != candidate.month:
                due = candidate
                break
        return invoice, due
    invoice = date(2026, 1, 1) + timedelta(days=rng.randint(0, 300))
    return invoice, invoice + timedelta(days=30)


# --------------------------------------------------------------------------
# One invoice: ground truth + the lines of text to print
# --------------------------------------------------------------------------

def build_case(index: int, sp: dict) -> tuple[dict, list[str]]:
    rng = random.Random(f"{SEED}-{index}")
    labels = LABEL_SETS[sp["labels"]]
    currency = sp["currency"]
    style, symbol = sp["money_style"], sp["symbol"]

    # Line items
    items = []
    for _ in range(sp["n_items"]):
        quantity = Decimal(rng.randint(1, 20))
        if sp["decimal_qty"]:
            quantity = Decimal(rng.randint(1, 8)) + Decimal("0.5")
        unit_minor = rng.randint(500, 90000)
        total_minor = int((quantity * unit_minor).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        items.append((rng.choice(ITEM_NAMES), quantity, unit_minor, total_minor))

    subtotal_minor = sum(i[3] for i in items)
    tax_minor = int(
        (Decimal(subtotal_minor) * Decimal(sp["tax_rate"]) / Decimal(100)).quantize(
            Decimal(1), rounding=ROUND_HALF_UP
        )
    )
    printed_subtotal = subtotal_minor
    if sp["break_"] == "subtotal":
        printed_subtotal = subtotal_minor + rng.randint(5, 50) * 10000
    total_minor = printed_subtotal + tax_minor
    if sp["break_"] == "total":
        total_minor += rng.randint(5, 50) * 10000

    invoice_date, due_date = pick_dates(rng, sp["force_ambiguous"])
    invoice_text, invoice_iso = label_date(invoice_date, sp["date_style"])
    due_text, due_iso = label_date(due_date, sp["date_style"])

    number_styles = [
        f"INV-2026-{rng.randint(100, 99999):05d}",
        f"2026/{rng.randint(100, 9999):04d}",
        f"A-{rng.randint(1000, 9999)}",
    ]
    invoice_number = number_styles[sp["labels"]]
    vendor = LONG_VENDOR if sp["long_names"] else rng.choice(VENDORS)
    customer = LONG_CUSTOMER if sp["long_names"] else rng.choice(CUSTOMERS)
    gstin = make_gstin(rng) if sp["gstin"] else None
    omit = set(sp["omit"])

    truth = {
        "invoice_number": None if "invoice_number" in omit else invoice_number,
        "invoice_date": invoice_iso,
        "due_date": None if "due_date" in omit else due_iso,
        "vendor_name": vendor,
        "vendor_gstin": gstin,
        "bill_to": None if "bill_to" in omit else customer,
        "currency": currency,
        "line_items": [
            {
                "description": name,
                "quantity": decimal_to_plain_string(quantity),
                "unit_price": money(unit_minor, currency),
                "total": money(total, currency),
            }
            for name, quantity, unit_minor, total in items
        ],
        "subtotal": money(printed_subtotal, currency),
        "tax_amount": money(tax_minor, currency),
        "total_amount": money(total_minor, currency),
        "payment_terms": None if "payment_terms" in omit else sp["terms"],
        "confidence_scores": {},
    }

    def amount(minor: int) -> str:
        return fmt_amount(minor, style, symbol)

    lines = [labels["title"]]
    if "invoice_number" not in omit:
        lines.append(f"{labels['number']}: {invoice_number}")
    lines.append(f"{labels['date']}: {invoice_text}")
    if "due_date" not in omit:
        lines.append(f"{labels['due']}: {due_text}")
    lines.append("")
    lines.append(f"{labels['vendor']}: {vendor}")
    if gstin:
        lines.append(f"{labels['tax_id']}: {gstin}")
    lines.append("")
    if "bill_to" not in omit:
        lines.append(f"{labels['customer']}: {customer}")
        lines.append("")
    if sp["currency_line"] and currency:
        lines.append(f"All amounts are in {currency}")
        lines.append("")
    lines.append("Description | Qty | Unit Price | Total")
    for name, quantity, unit_minor, total in items:
        lines.append(
            f"{name} | {decimal_to_plain_string(quantity)} | {amount(unit_minor)} | {amount(total)}"
        )
    lines.append("")
    lines.append(f"{labels['subtotal']}: {amount(printed_subtotal)}")
    lines.append(f"{labels['tax']} ({sp['tax_rate']}%): {amount(tax_minor)}")
    lines.append(f"{labels['total']}: {amount(total_minor)}")
    lines.append("")
    if "payment_terms" not in omit:
        lines.append(f"{labels['terms']}: {sp['terms']}")
    if sp["distractors"]:
        other = invoice_date - timedelta(days=rng.randint(10, 60))
        lines.append("")
        lines.append(f"Quotation Ref: Q-{rng.randint(1000, 9999)} dated {fmt_date(other, 'iso')}")
        lines.append(f"PO Number: PO-{rng.randint(10000, 99999)}")
        lines.append(f"Delivery slot: {rng.randint(1, 12)}:{rng.randint(10, 59)}")
        lines.append("Customer care: 555-0100")
    lines.append("")
    lines.append("This is a fictional invoice generated for testing.")
    return truth, lines


# --------------------------------------------------------------------------
# PDF writing
# --------------------------------------------------------------------------

def write_pdf(lines: list[str], path: Path, *, scanned: bool, lines_per_page: int) -> None:
    doc = pymupdf.open()
    page = None
    y = 0.0
    on_page = 0
    for number, line in enumerate(lines):
        if page is None or on_page >= lines_per_page or y > 800:
            page = doc.new_page(width=595, height=842)
            y, on_page = 60.0, 0
        if line:
            if number == 0:
                page.insert_text((50, y), line, fontsize=16, fontname="hebo")
            else:
                page.insert_text((50, y), line, fontsize=11, fontname="helv")
        y += 18
        on_page += 1
    doc.set_metadata({})
    if scanned:
        image_doc = pymupdf.open()
        for source_page in doc:
            pix = source_page.get_pixmap(dpi=200)
            target = image_doc.new_page(
                width=source_page.rect.width, height=source_page.rect.height
            )
            target.insert_image(target.rect, pixmap=pix)
        image_doc.set_metadata({})
        image_doc.save(str(path))
        image_doc.close()
    else:
        doc.save(str(path))
    doc.close()


def generate(out_dir: Path) -> list[dict]:
    out_dir = Path(out_dir)
    manifest: list[dict] = []
    for index, sp in enumerate(SPECS, start=1):
        truth, lines = build_case(index, sp)
        report = validate_invoice(
            truth, "\n".join(lines), check_confidence=False, today=FIXED_TODAY
        )
        folder = out_dir / sp["split"]
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{index:02d}_{sp['name']}"
        write_pdf(lines, folder / f"{stem}.pdf", scanned=sp["scanned"],
                  lines_per_page=sp["lines_per_page"])
        label = {
            "case": sp["name"],
            "split": sp["split"],
            "scanned": sp["scanned"],
            "expected_status": report["status"],
            "expected_errors": report["errors"],
            "data": truth,
        }
        (folder / f"{stem}.json").write_text(
            json.dumps(label, indent=2, sort_keys=True), encoding="utf-8"
        )
        manifest.append(
            {"stem": stem, "case": sp["name"], "split": sp["split"], "scanned": sp["scanned"]}
        )
    (out_dir / "manifest.json").write_text(
        json.dumps({"seed": SEED, "cases": manifest}, indent=2), encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", default=str(ROOT / "data" / "eval"))
    args = parser.parse_args()
    manifest = generate(Path(args.out))
    dev = sum(1 for m in manifest if m["split"] == "dev")
    heldout = len(manifest) - dev
    print(f"Wrote {len(manifest)} fictional invoices to {args.out} (dev: {dev}, heldout: {heldout}).")


if __name__ == "__main__":
    main()
