import pymupdf
from pathlib import Path

ROOT = Path(__file__).parent
CASES = [
    ("happy.pdf", "Northstar Office Supply", "NS-2026-014", "PO-1042", "Full", 1150, 100, 1250),
    ("partial.pdf", "Harbor Industrial", "HI-2026-031", "PO-1078", "Partial", 1100, 100, 1200),
    ("overrun.pdf", "Harbor Industrial", "HI-2026-032", "PO-1078", "Partial", 1800, 100, 1900),
    ("missing.pdf", "Atlas IT Services", "", "PO-1091", "Full", 2200, 200, 2400),
    ("variance.pdf", "Cedar Logistics", "CL-2026-010", "PO-1120", "Full", 900, 80, 980),
]


def generate():
    for index, (filename, vendor, number, po, billing, subtotal, tax, total) in enumerate(CASES):
        doc = pymupdf.open()
        page = doc.new_page()
        ink = (0.10, 0.16, 0.23)
        # Two genuine document layouts with different label ordering.
        page.insert_text((48, 64), "INVOICE", fontsize=30, color=ink)
        page.insert_text((48, 100), vendor, fontsize=19, color=ink)
        page.draw_line((48, 120), (545, 120), color=ink)
        rows = [f"Vendor: {vendor}", f"Invoice No: {number}", "Invoice Date: 2026-12-18",
                f"Purchase Order: {po}", "Currency: USD", f"Billing: {billing}"]
        if index % 2:
            rows = [rows[2], rows[3], rows[0], rows[1], rows[5], rows[4]]
        for row, y in zip(rows, range(151, 271, 21)):
            page.insert_text((48, y), row, fontsize=12)
        page.draw_rect(pymupdf.Rect(48, 300, 545, 335), fill=(0.92, 0.94, 0.96), color=None)
        page.insert_text((60, 322), "Description", fontsize=12)
        page.insert_text((425, 322), "Amount (USD)", fontsize=12)
        page.insert_text((60, 360), "Goods / services per purchase order", fontsize=12)
        page.insert_text((445, 360), f"{subtotal:,.2f}", fontsize=12)
        for label, amount, y in [("Subtotal", subtotal, 420), ("Tax", tax, 444), ("Grand Total", total, 482)]:
            page.insert_text((320, y), f"{label}: ${amount:,.2f}", fontsize=13 if y != 482 else 17)
        page.insert_text((48, 560), "Payment terms: Net 30", fontsize=11)
        doc.save(ROOT / "samples" / filename)
        doc.close()


if __name__ == "__main__":
    generate()
