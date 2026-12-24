"""Recreate the single fictional sample invoice (data/sample_docs/sample_invoice.pdf).

For the larger fictional evaluation set use scripts/generate_fictional_invoices.py.
This script uses PyMuPDF, which is already a project dependency.
"""
import pymupdf


def generate_invoice(path="data/sample_docs/sample_invoice.pdf"):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4

    page.insert_text((50, 50), "INVOICE", fontsize=16, fontname="hebo")

    lines = [
        "Invoice Number: INV-2026-00123",
        "Invoice Date: 2026-08-20",
        "Due Date: 2026-09-20",
        "",
        "Bill From: Acme Supplies Pvt Ltd",
        "GSTIN: 29ABCDE1234F1Z5",
        "",
        "Bill To: Kavyashree Enterprises",
        "Address: Bangalore, Karnataka, 560099",
        "",
        "Description                Qty    Unit Price    Total",
        "Office Chairs               10       2500.00    25000.00",
        "Desk Lamps                  20        450.00      9000.00",
        "",
        "Subtotal:                                        34000.00",
        "Tax (18% GST):                                     6120.00",
        "Total Amount Due:                                40120.00",
        "",
        "Payment Terms: Net 30 days",
        "Authorized Signature: ___________________",
    ]

    y = 90
    for line in lines:
        if line:
            page.insert_text((50, y), line, fontsize=11, fontname="helv")
        y += 20

    doc.save(path)
    doc.close()
    print(f"Sample invoice created at: {path}")


if __name__ == "__main__":
    generate_invoice()
