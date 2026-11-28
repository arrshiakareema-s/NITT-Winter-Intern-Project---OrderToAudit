"""
Integration views: Tally XML export, e-Invoice (mock IRP) and e-Way Bill JSON.
"""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.core.permissions import Role, role_required
from apps.integrations import einvoice
from apps.integrations.models import EInvoice
from apps.integrations.tally import build_tally_xml
from apps.reports.helpers import parse_date
from apps.sales.models import Invoice


def _json_download(text: str, filename: str) -> HttpResponse:
    response = HttpResponse(text, content_type='application/json; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@role_required(Role.ACCOUNTANT, Role.OWNER, Role.ADMIN)
def tally_export(request):
    from_date = parse_date(request, 'from')
    to_date = parse_date(request, 'to')
    xml = build_tally_xml(from_date, to_date)
    suffix = f"_{from_date or 'start'}_{to_date or 'today'}"
    response = HttpResponse(xml, content_type='application/xml; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="tally_vouchers{suffix}.xml"'
    return response


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def register_einvoice(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        record = einvoice.register_irn(invoice, request.user)
        messages.success(request, f'e-Invoice registered (mock IRP). IRN {record.irn[:16]}…, Ack {record.ack_no}.')
    except einvoice.EInvoiceValidationError as e:
        messages.error(request, f'e-Invoice rejected: {e}')
    return redirect('sales:invoice_detail', pk=invoice.id)


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def einvoice_json(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    payload = einvoice.build_einvoice_payload(invoice)
    record = EInvoice.objects.filter(invoice=invoice).first()
    if record:
        payload = {'Irn': record.irn, 'AckNo': record.ack_no,
                   'AckDt': record.ack_date.strftime('%Y-%m-%d %H:%M:%S'),
                   'Status': record.status, **payload}
    name = invoice.number.replace('/', '-')
    return _json_download(einvoice.dumps_exact(payload), f'einvoice_{name}.json')


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def eway_bill_json(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        distance = int(request.GET.get('distance', '0') or 0)
    except ValueError:
        distance = 0
    payload = einvoice.build_eway_bill_payload(invoice, request.GET.get('vehicle', ''), distance)
    name = invoice.number.replace('/', '-')
    return _json_download(einvoice.dumps_exact(payload), f'ewaybill_{name}.json')
