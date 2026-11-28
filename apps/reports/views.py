"""
Reports views: report hub, each report with period filters and
XLSX/CSV/PDF export, the GST summary, and the monthly audit pack.

Every tabular report is a function ``(from_date, to_date) -> (headers, rows)``
in ``reports.py``; ``_table_view`` turns one into a page + exports, so adding
a report is one entry in ``TABLE_REPORTS``.
"""

from django.shortcuts import render
from django.utils import timezone

from apps.core.permissions import Role, role_required
from apps.reports import reports
from apps.reports.helpers import (
    build_workbook, export_pdf, export_sections_csv, export_table, parse_period,
    period_label, xlsx_response,
)

REPORT_ROLES = (Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)

# name -> (title, builder). Order = order in the audit pack.
TABLE_REPORTS = {
    'sales_register': ('Sales Register', reports.sales_register),
    'customer_wise': ('Customer-wise Sales', reports.customer_wise_sales),
    'product_wise': ('Product-wise Sales', reports.product_wise_sales),
    'purchase_register': ('Purchase Register', reports.purchase_register),
    'stock_summary': ('Stock Summary', reports.stock_summary_report),
    'batch_stock': ('Batch & Expiry Stock', reports.batch_stock_report),
    'reorder': ('Reorder & Low Stock', reports.reorder_report),
    'production_report': ('Production Report', reports.production_report),
    'cost_report': ('Cost Per Packet', reports.cost_report),
    'collections': ('Collections', reports.collections_report),
    'outstanding': ('Outstanding & Ageing', lambda f, t: reports.outstanding_report()),
}


def _table_view(request, name, title=None, builder=None, extra=None):
    if title is None:
        title, builder = TABLE_REPORTS[name]
    from_date, to_date = parse_period(request)
    headers, rows = builder(from_date, to_date)
    period = period_label(from_date, to_date)
    export = export_table(request, title, headers, rows, name, period=period)
    if export:
        return export
    context = {
        'title': title,
        'headers': headers,
        'rows': rows,
        'report_name': name,
        'period': period,
        'from_date': from_date,
        'to_date': to_date,
    }
    context.update(extra or {})
    return render(request, 'reports/table.html', context)


def _make_view(name):
    @role_required(*REPORT_ROLES)
    def view(request):
        return _table_view(request, name)
    view.__name__ = name
    return view


sales_register = _make_view('sales_register')
customer_wise = _make_view('customer_wise')
product_wise = _make_view('product_wise')
purchase_register = _make_view('purchase_register')
stock_summary = _make_view('stock_summary')
batch_stock = _make_view('batch_stock')
reorder = _make_view('reorder')
production_report = _make_view('production_report')
cost_report = _make_view('cost_report')
collections = _make_view('collections')
outstanding = _make_view('outstanding')


@role_required(*REPORT_ROLES)
def hub(request):
    today = timezone.now().date()
    return render(request, 'reports/hub.html', {'this_month': today.strftime('%Y-%m')})


@role_required(*REPORT_ROLES)
def stock_ledger(request):
    from apps.masters.models import Item
    item_id = request.GET.get('item_id', '')
    item_pk = int(item_id) if item_id.isdigit() else None
    return _table_view(
        request, 'stock_ledger', title='Stock Ledger',
        extra={'items': Item.objects.filter(is_active=True), 'selected_item': item_id},
        builder=lambda f, t: reports.stock_ledger_report(item_pk, f, t),
    )


GST_SECTION_TITLES = [
    ('rate_wise', 'Outward supply by rate (GSTR-3B 3.1(a))'),
    ('b2b', 'B2B invoices (GSTR-1 Table 4)'),
    ('b2c', 'B2C invoices (GSTR-1 Table 7)'),
    ('hsn', 'HSN-wise summary (GSTR-1 Table 12)'),
    ('credit_notes', 'Credit notes (GSTR-1 Table 9B)'),
    ('counts', 'Documents issued (GSTR-1 Table 13)'),
]


def _gst_sections(from_date, to_date):
    data = reports.gst_summary(from_date, to_date)
    return data, [{'title': title, 'headers': data[key]['headers'], 'rows': data[key]['rows']}
                  for key, title in GST_SECTION_TITLES]


@role_required(*REPORT_ROLES)
def gst_summary(request):
    from_date, to_date = parse_period(request)
    data, sections = _gst_sections(from_date, to_date)
    period = period_label(from_date, to_date)
    fmt = request.GET.get('format', '')
    if fmt == 'xlsx':
        return xlsx_response(build_workbook(sections), 'gst_summary.xlsx')
    if fmt == 'csv':
        return export_sections_csv(sections, 'gst_summary.csv')
    if fmt == 'pdf':
        return export_pdf('GST Summary', None, None, 'gst_summary.pdf', period=period,
                          sections=sections)
    return render(request, 'reports/gst_summary.html', {
        'title': 'GST Summary',
        'sections': data,
        'period': period,
        'from_date': from_date,
        'to_date': to_date,
        'report_name': 'gst_summary',
    })


def build_audit_pack(from_date, to_date) -> bytes:
    """
    One workbook for the auditor: a cover sheet with the period and the
    stock identity check, then every report as its own sheet.
    """
    from apps.core.models import Setting
    seller = Setting.get_solo()
    period = period_label(from_date, to_date)
    sheets = []

    stock_headers, stock_rows = reports.stock_summary_report(from_date, to_date)
    check_idx = stock_headers.index('Check')
    identity_ok = all(row[check_idx] == 0 for row in stock_rows)
    _, gst = _gst_sections(from_date, to_date)

    contents = [[title] for title, _ in TABLE_REPORTS.values()]
    contents += [['Stock Ledger (all items)']] + [[s['title']] for s in gst]
    sheets.append({
        'title': 'Cover',
        'title_lines': [
            f"Monthly audit pack — {seller.seller_name} (GSTIN {seller.seller_gstin})",
            f"Period: {period}",
            f"Generated: {timezone.now():%Y-%m-%d %H:%M}",
            'Stock identity (opening + receipts - issues +/- adjustments = closing): '
            + ('holds for every item' if identity_ok else 'MISMATCH — see Stock Summary Check column'),
            'Valuation: weighted average cost (perpetual). Money exact to the paisa (Decimal).',
        ],
        'headers': ['Sheets in this pack'],
        'rows': contents,
    })
    for title, builder in TABLE_REPORTS.values():
        headers, rows = builder(from_date, to_date)
        sheets.append({'title': title, 'headers': headers, 'rows': rows})
    headers, rows = reports.stock_ledger_report(None, from_date, to_date)
    sheets.append({'title': 'Stock Ledger', 'headers': headers, 'rows': rows})
    for section in gst:
        sheets.append({**section, 'title': 'GST ' + section['title'].split(' (')[0]})
    return build_workbook(sheets)


@role_required(*REPORT_ROLES)
def audit_pack(request):
    from_date, to_date = parse_period(request)
    suffix = request.GET.get('month') or f"{from_date or 'start'}_{to_date or 'today'}"
    return xlsx_response(build_audit_pack(from_date, to_date), f'audit_pack_{suffix}.xlsx')
