"""
Invoice PDF generation with WeasyPrint.
"""

from django.template.loader import render_to_string
from weasyprint import HTML
from apps.core.models import Setting
from apps.sales.tax import amount_in_words


def generate_invoice_pdf(invoice) -> bytes:
    """Generate invoice PDF and return bytes."""
    setting = Setting.get_solo()
    
    context = {
        'invoice': invoice,
        'lines': invoice.lines.all(),
        'setting': setting,
        'amount_words': amount_in_words(invoice.total),
        'is_intra_state': invoice.place_of_supply == setting.seller_state_code,
    }
    
    html_string = render_to_string('sales/invoice_pdf.html', context)
    html = HTML(string=html_string, base_url='.')
    return html.write_pdf()


def generate_report_pdf(title: str, headers: list, rows: list, filename: str = None) -> bytes:
    """Generate a generic report PDF."""
    context = {
        'title': title,
        'headers': headers,
        'rows': rows,
        'generated_at': __import__('django').utils.timezone.now(),
    }
    html_string = render_to_string('reports/report_pdf.html', context)
    html = HTML(string=html_string, base_url='.')
    return html.write_pdf()