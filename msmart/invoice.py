"""PDF invoices."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#17231f")
RULE = colors.HexColor("#c9d1cd")


def build_invoice(bill, shop_name):
    """Return the invoice for a bill as PDF bytes."""
    styles = getSampleStyleSheet()
    body = styles["BodyText"]

    # The built-in PDF fonts have no rupee sign, so the header row says "Rs.".
    rows = [["Item", "Qty", "Price (Rs.)", "GST", "GST (Rs.)", "Total (Rs.)"]]
    for line in bill["lines"]:
        rows.append([
            Paragraph(escape(line["product_name"]), body),
            line["quantity"],
            f"{line['unit_price']:,.2f}",
            f"{line['tax_rate'].normalize():f}%",
            f"{line['line_tax']:,.2f}",
            f"{line['line_total']:,.2f}",
        ])
    rows += [
        ["Subtotal", "", "", "", "", f"{bill['subtotal']:,.2f}"],
        ["GST", "", "", "", "", f"{bill['tax_total']:,.2f}"],
        ["Total to pay", "", "", "", "", f"{bill['total']:,.2f}"],
    ]
    table = Table(rows, colWidths=[62 * mm, 14 * mm, 27 * mm, 16 * mm, 25 * mm, 30 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, -1), (-1, -1), 12),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
        ("LINEBELOW", (0, 1), (-1, -4), 0.4, RULE),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, INK),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, title=f"Invoice {bill['id']}", author=shop_name,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
    )
    document.build([
        Paragraph(escape(shop_name), styles["Title"]),
        Paragraph(f"Invoice {bill['id']}", styles["Heading2"]),
        Paragraph(f"Date: {bill['created_at']:%d %b %Y, %H:%M}", body),
        Paragraph(f"Customer: {escape(bill['customer_name'])}", body),
        Spacer(1, 8 * mm),
        table,
    ])
    return output.getvalue()
