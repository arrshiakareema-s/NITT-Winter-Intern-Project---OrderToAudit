"""
Report export helpers: shared table-to-XLSX/CSV/PDF.
"""

import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse


def _normalize(value):
    """Make a value export-friendly (exact — no float conversion)."""
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m-%d')
    if value is None:
        return ''
    return value  # Decimal passed through: openpyxl/csv handle it exactly


def export_csv(headers: list, rows: list, filename: str) -> HttpResponse:
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_normalize(v) for v in row])
    return response


def export_xlsx(headers: list, rows: list, filename: str, sheet_name: str = 'Report') -> HttpResponse:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    
    for row in rows:
        ws.append([_normalize(v) for v in row])
    
    # Auto-width
    for column in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in column)
        ws.column_dimensions[column[0].column_letter].width = min(max_len + 4, 40)
    
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    
    response = HttpResponse(
        buffer.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def export_pdf(title: str, headers: list, rows: list, filename: str) -> HttpResponse:
    from apps.sales.pdf import generate_report_pdf
    pdf_bytes = generate_report_pdf(title, headers, rows)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def export_table(request, title: str, headers: list, rows: list, base_name: str):
    """Dispatch to the right exporter based on ?format=xlsx|csv|pdf."""
    fmt = request.GET.get('format', '')
    if fmt == 'xlsx':
        return export_xlsx(headers, rows, f'{base_name}.xlsx', title[:30])
    if fmt == 'csv':
        return export_csv(headers, rows, f'{base_name}.csv')
    if fmt == 'pdf':
        return export_pdf(title, headers, rows, f'{base_name}.pdf')
    return None


def parse_date(request, param: str, default=None):
    """Parse a date query param, fall back to default."""
    value = request.GET.get(param, '')
    if not value:
        return default
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        return default