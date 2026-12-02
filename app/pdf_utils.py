import io
from fpdf import FPDF

CATEGORY_LABELS = {
    "treatment": "Treatment",
    "hospital": "Hospital",
    "travel": "Travel",
    "accommodation": "Accommodation",
    "service": "Service Charges",
}


def latin1_safe(value: str | None) -> str:
    """Convert text safely for core PDF Helvetica font rendering."""
    if not value:
        return ""
    return str(value).encode("latin-1", "replace").decode("latin-1")


def format_money(amount, currency: str) -> str:
    """Format a decimal amount with currency code."""
    return f"{currency} {amount:,.2f}"


def generate_quotation_pdf(quotation) -> io.BytesIO:
    """Generate a downloadable blue-and-white AuraCare PDF quotation."""
    case = quotation.case
    patient = case.patient
    coordinator = case.assigned_coordinator

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header banner
    pdf.set_fill_color(29, 78, 216)
    pdf.rect(0, 0, 210, 32, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_xy(14, 8)
    pdf.cell(100, 10, "AuraCare Quotation")

    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(14, 19)
    pdf.cell(100, 6, "Modern Healthcare & Care Coordination")

    pdf.set_xy(130, 9)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(66, 6, latin1_safe(f"{quotation.quote_number} (v{quotation.version})"), align="R")
    pdf.set_xy(130, 17)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(66, 6, latin1_safe(f"Status: {quotation.status.title()}"), align="R")

    # Reset text color and move below header
    pdf.set_text_color(15, 23, 42)
    pdf.set_y(40)

    # Case & Patient Summary Box
    pdf.set_fill_color(239, 246, 255)
    pdf.set_draw_color(219, 234, 254)
    pdf.rect(14, 38, 182, 34, style="DF")

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(18, 42)
    pdf.cell(85, 6, latin1_safe(f"Patient: {patient.full_name}"))
    pdf.cell(85, 6, latin1_safe(f"Case Ref: {case.case_number}"))

    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_xy(18, 49)
    hospital_text = f"{case.hospital.name} ({case.hospital.city})" if case.hospital else "Pending"
    doctor_text = case.doctor.full_name if case.doctor else "Pending"
    pdf.cell(85, 6, latin1_safe(f"Hospital: {hospital_text}"))
    pdf.cell(85, 6, latin1_safe(f"Doctor: {doctor_text}"))

    pdf.set_xy(18, 56)
    coord_text = coordinator.full_name if coordinator else "Unassigned"
    valid_text = quotation.valid_until.strftime("%Y-%m-%d") if quotation.valid_until else "N/A"
    pdf.cell(85, 6, latin1_safe(f"Coordinator: {coord_text}"))
    pdf.cell(85, 6, latin1_safe(f"Valid Until: {valid_text}"))

    pdf.set_xy(18, 63)
    issued_text = quotation.created_at.strftime("%Y-%m-%d %H:%M UTC")
    pdf.cell(170, 6, latin1_safe(f"Issued: {issued_text} | Case: {case.title}"))

    pdf.set_y(80)

    # Itemized Charges Table Header
    col_widths = [34, 78, 16, 27, 27]
    headers = ["Category", "Description", "Qty", "Unit Price", "Line Total"]

    pdf.set_fill_color(30, 64, 175)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_x(14)
    for idx, label in enumerate(headers):
        align = "R" if idx >= 2 else "L"
        pdf.cell(col_widths[idx], 9, label, border=1, align=align, fill=True)
    pdf.ln()

    # Table Rows
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "", 9)
    for row_idx, item in enumerate(quotation.items):
        fill = row_idx % 2 == 1
        pdf.set_fill_color(248, 250, 252)
        pdf.set_x(14)
        cat_label = CATEGORY_LABELS.get(item.category, item.category.title())
        desc_text = latin1_safe(item.description)
        if len(desc_text) > 46:
            desc_text = desc_text[:43] + "..."

        pdf.cell(col_widths[0], 8, latin1_safe(cat_label), border=1, align="L", fill=fill)
        pdf.cell(col_widths[1], 8, desc_text, border=1, align="L", fill=fill)
        pdf.cell(col_widths[2], 8, str(item.quantity), border=1, align="R", fill=fill)
        pdf.cell(col_widths[3], 8, format_money(item.unit_price, quotation.currency), border=1, align="R", fill=fill)
        pdf.cell(col_widths[4], 8, format_money(item.line_total, quotation.currency), border=1, align="R", fill=fill)
        pdf.ln()

    # Totals Summary
    pdf.ln(4)
    summary_rows = [
        ("Subtotal", format_money(quotation.subtotal, quotation.currency), False),
        ("Discount", f"- {format_money(quotation.discount_amount, quotation.currency)}", False),
        ("Tax", format_money(quotation.tax_amount, quotation.currency), False),
        ("Total Amount", format_money(quotation.total_amount, quotation.currency), True),
    ]
    for label, val, is_total in summary_rows:
        pdf.set_x(124)
        if is_total:
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_fill_color(219, 234, 254)
            pdf.cell(36, 9, label, border=1, align="L", fill=True)
            pdf.cell(36, 9, val, border=1, align="R", fill=True)
        else:
            pdf.set_font("Helvetica", "", 9.5)
            pdf.cell(36, 7, label, border=0, align="L")
            pdf.cell(36, 7, val, border=0, align="R")
        pdf.ln()

    # Notes & Patient Decision
    if quotation.notes:
        pdf.ln(5)
        pdf.set_x(14)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "Quotation Notes", ln=True)
        pdf.set_x(14)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(182, 5.5, latin1_safe(quotation.notes))

    if quotation.responded_at:
        pdf.ln(4)
        pdf.set_x(14)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(
            0,
            6,
            latin1_safe(
                f"Patient Decision: {quotation.status.title()} on {quotation.responded_at.strftime('%Y-%m-%d %H:%M UTC')}"
            ),
            ln=True,
        )
        if quotation.patient_decision_note:
            pdf.set_x(14)
            pdf.set_font("Helvetica", "", 9.5)
            pdf.multi_cell(182, 5.5, latin1_safe(f"Comment: {quotation.patient_decision_note}"))

    output = bytes(pdf.output())
    buffer = io.BytesIO(output)
    buffer.seek(0)
    return buffer
