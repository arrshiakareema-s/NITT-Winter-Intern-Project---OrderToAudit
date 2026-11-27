"""
Reports views: report hub, each report with filters and export buttons.
"""

from django.shortcuts import render
from django.utils import timezone

from apps.core.permissions import Role, role_required
from apps.reports import reports
from apps.reports.helpers import export_table, parse_date


def _handle_export(request, title, headers, rows, base_name):
    """Return export response if format requested, else None."""
    fmt = request.GET.get('format', '')
    if fmt:
        return export_table(request, title, headers, rows, base_name)
    return None


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def hub(request):
    return render(request, 'reports/hub.html', {})


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def sales_register(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.sales_register(from_date, to_date)
    
    export = _handle_export(request, 'Sales Register', headers, rows, 'sales_register')
    if export:
        return export
    
    return render(request, 'reports/table.html', {
        'title': 'Sales Register',
        'headers': headers,
        'rows': rows,
        'report_name': 'sales_register',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def customer_wise(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.customer_wise_sales(from_date, to_date)
    export = _handle_export(request, 'Customer-wise Sales', headers, rows, 'customer_wise')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Customer-wise Sales',
        'headers': headers,
        'rows': rows,
        'report_name': 'customer_wise',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def product_wise(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.product_wise_sales(from_date, to_date)
    export = _handle_export(request, 'Product-wise Sales', headers, rows, 'product_wise')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Product-wise Sales',
        'headers': headers,
        'rows': rows,
        'report_name': 'product_wise',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def gst_summary(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    sections = reports.gst_summary(from_date, to_date)
    return render(request, 'reports/gst_summary.html', {
        'title': 'GST Summary',
        'sections': sections,
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def purchase_register(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.purchase_register(from_date, to_date)
    export = _handle_export(request, 'Purchase Register', headers, rows, 'purchase_register')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Purchase Register',
        'headers': headers,
        'rows': rows,
        'report_name': 'purchase_register',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def stock_summary(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.stock_summary_report(from_date, to_date)
    export = _handle_export(request, 'Stock Summary', headers, rows, 'stock_summary')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Stock Summary',
        'headers': headers,
        'rows': rows,
        'report_name': 'stock_summary',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def stock_ledger(request):
    from apps.masters.models import Item
    items = Item.objects.filter(is_active=True)
    item_id = request.GET.get('item_id', '')
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.stock_ledger_report(
        int(item_id) if item_id else None, from_date, to_date,
    )
    export = _handle_export(request, 'Stock Ledger', headers, rows, 'stock_ledger')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Stock Ledger',
        'headers': headers,
        'rows': rows,
        'report_name': 'stock_ledger',
        'items': items,
        'selected_item': item_id,
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def production_report(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.production_report(from_date, to_date)
    export = _handle_export(request, 'Production Report', headers, rows, 'production_report')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Production Report',
        'headers': headers,
        'rows': rows,
        'report_name': 'production_report',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def cost_report(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.cost_report(from_date, to_date)
    export = _handle_export(request, 'Cost Per Packet', headers, rows, 'cost_report')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Cost Per Packet',
        'headers': headers,
        'rows': rows,
        'report_name': 'cost_report',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def collections(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    headers, rows = reports.collections_report(from_date, to_date)
    export = _handle_export(request, 'Collections', headers, rows, 'collections')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Collections',
        'headers': headers,
        'rows': rows,
        'report_name': 'collections',
    })


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def outstanding(request):
    headers, rows = reports.outstanding_report()
    export = _handle_export(request, 'Outstanding & Ageing', headers, rows, 'outstanding')
    if export:
        return export
    return render(request, 'reports/table.html', {
        'title': 'Outstanding & Ageing',
        'headers': headers,
        'rows': rows,
        'report_name': 'outstanding',
    })