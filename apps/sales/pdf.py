"""
Invoice PDF generation with WeasyPrint.
"""

from django.template.loader import render_to_string
from weasyprint import HTML
from apps.core.models import Setting
from apps.integrations.models import EInvoice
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
        'einvoice': EInvoice.objects.filter(invoice=invoice, status=EInvoice.Status.ACTIVE).first(),
    }
    
    html_string = render_to_string('sales/invoice_pdf.html', context)
    html = HTML(string=html_string, base_url='.')
    return html.write_pdf()


def generate_report_pdf(title: str, headers: list = None, rows: list = None,
                        filename: str = None, period: str = '', sections: list = None) -> bytes:
    """
    Generate a report PDF: one table (headers/rows) or several ``sections``
    ({'title', 'headers', 'rows'}). Header carries seller and period.
    """
    from django.utils import timezone
    setting = Setting.get_solo()
    if sections is None:
        sections = [{'title': '', 'headers': headers or [], 'rows': rows or []}]
    context = {
        'title': title,
        'sections': sections,
        'period': period,
        'seller_name': setting.seller_name,
        'seller_gstin': setting.seller_gstin,
        'generated_at': timezone.now(),
    }
    html_string = render_to_string('reports/report_pdf.html', context)
    html = HTML(string=html_string, base_url='.')
    return html.write_pdf()
