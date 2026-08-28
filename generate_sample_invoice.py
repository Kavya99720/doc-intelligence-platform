from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

def generate_invoice(path="data/sample_docs/sample_invoice.pdf"):
    c = canvas.Canvas(path, pagesize=A4)
    width, height = A4

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height - 50, "INVOICE")

    c.setFont("Helvetica", 11)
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
        "Authorized Signature: ___________________"
    ]

    y = height - 90
    for line in lines:
        c.drawString(50, y, line)
        y -= 20

    c.save()
    print(f"Sample invoice created at: {path}")

if __name__ == "__main__":
    generate_invoice()