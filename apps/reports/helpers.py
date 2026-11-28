"""
Report export helpers: shared table-to-XLSX/CSV/PDF, multi-sheet workbooks,
and period (date-range / month) parsing.
"""

import calendar
import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse

XLSX_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _normalize(value):
    """Make a value export-friendly (exact — no float conversion)."""
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m-%d')
    if value is None:
        return ''
    return value  # Decimal passed through: openpyxl/csv handle it exactly


def period_label(from_date, to_date) -> str:
    if not from_date and not to_date:
        return 'All dates'
    return f"{from_date or 'start'} to {to_date or 'today'}"


def export_csv(headers: list, rows: list, filename: str) -> HttpResponse:
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_normalize(v) for v in row])
    return response


def export_sections_csv(sections: list, filename: str) -> HttpResponse:
    """Several tables in one CSV, each preceded by its title row."""
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    for i, section in enumerate(sections):
        if i:
            writer.writerow([])
        writer.writerow([section['title']])
        writer.writerow(section['headers'])
        for row in section['rows']:
            writer.writerow([_normalize(v) for v in row])
    return response


def _fill_sheet(ws, headers: list, rows: list, title_lines: list = None):
    from openpyxl.styles import Font
    for line in title_lines or []:
        ws.append([line])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    if title_lines:
        ws.append([])
    ws.append(headers)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    header_row = ws.max_row
    for row in rows:
        ws.append([_normalize(v) for v in row])
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    for column in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in column[header_row - 1:])
        ws.column_dimensions[column[0].column_letter].width = min(max_len + 4, 40)
    for row in ws.iter_rows(min_row=header_row + 1):
        for cell in row:
            if isinstance(cell.value, Decimal):
                cell.number_format = '#,##0.00' if cell.value.as_tuple().exponent == -2 else '#,##0.###'


def build_workbook(sheets: list) -> bytes:
    """sheets: [{'title', 'headers', 'rows', 'title_lines'?}] -> XLSX bytes."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for sheet in sheets:
        name = ''.join(ch for ch in sheet['title'] if ch not in '[]:*?/\\')[:31] or 'Sheet'
        base, n = name, 2
        while name in used:
            name = f"{base[:28]}-{n}"
            n += 1
        used.add(name)
        ws = wb.create_sheet(name)
        _fill_sheet(ws, sheet['headers'], sheet['rows'], sheet.get('title_lines'))
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def xlsx_response(content: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def export_xlsx(headers: list, rows: list, filename: str, sheet_name: str = 'Report',
                title_lines: list = None) -> HttpResponse:
    content = build_workbook([{'title': sheet_name, 'headers': headers, 'rows': rows,
                               'title_lines': title_lines}])
    return xlsx_response(content, filename)


def export_pdf(title: str, headers: list, rows: list, filename: str, period: str = '',
               sections: list = None) -> HttpResponse:
    from apps.sales.pdf import generate_report_pdf
    pdf_bytes = generate_report_pdf(title, headers, rows, period=period, sections=sections)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def export_table(request, title: str, headers: list, rows: list, base_name: str,
                 period: str = ''):
    """Dispatch to the right exporter based on ?format=xlsx|csv|pdf."""
    fmt = request.GET.get('format', '')
    if fmt == 'xlsx':
        # Header in row 1 so the sheet re-imports cleanly; the audit pack
        # carries period and seller on its cover sheet.
        return export_xlsx(headers, rows, f'{base_name}.xlsx', title[:30])
    if fmt == 'csv':
        return export_csv(headers, rows, f'{base_name}.csv')
    if fmt == 'pdf':
        return export_pdf(title, headers, rows, f'{base_name}.pdf', period=period)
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


def parse_period(request):
    """
    (from_date, to_date) from ?month=YYYY-MM (whole calendar month) or
    ?from=&to= (either may be empty).
    """
    month = request.GET.get('month', '')
    if month:
        try:
            year, mon = (int(p) for p in month.split('-'))
            last = calendar.monthrange(year, mon)[1]
            return date(year, mon, 1), date(year, mon, last)
        except (ValueError, TypeError):
            pass
    return parse_date(request, 'from'), parse_date(request, 'to')
