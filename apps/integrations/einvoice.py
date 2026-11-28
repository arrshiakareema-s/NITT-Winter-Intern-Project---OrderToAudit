"""
e-Invoice (GST INV-01 schema v1.1) and e-Way Bill JSON, with a mock IRP.

Real e-invoicing posts the INV-01 JSON to the Invoice Registration Portal
(IRP), which returns the IRN, an acknowledgement number/date and a signed QR
code. The government API needs registered credentials, so ``register_irn``
mocks the IRP: it validates the payload the way the IRP would (mandatory
fields, value cross-checks), computes the IRN exactly as the IRP does —
SHA-256 of supplier GSTIN + financial year + document type + document
number — and stores the response.

Neither e-invoicing nor e-way bills are mandatory at this factory's size
(e-invoice: aggregate turnover above Rs 5 crore; e-way bill: consignment
value above Rs 50,000). They are built as a ready-to-switch-on extra.
"""

import base64
import hashlib
import json
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.models import log_audit
from apps.core.money import q2

EWAY_BILL_THRESHOLD = Decimal('50000.00')
UNIT_CODE = 'PAC'  # GST UQC for packets


class EInvoiceValidationError(ValueError):
    pass


def _pin(address: str):
    match = re.search(r'\b(\d{6})\b', address or '')
    return int(match.group(1)) if match else None


def _place(address: str) -> str:
    parts = [p.strip() for p in (address or '').split(',') if p.strip()]
    if len(parts) >= 2:
        return re.sub(r'\s*\d{6}\s*', '', parts[-2]).strip() or parts[-2]
    return parts[0] if parts else ''


def _num(value: Decimal) -> Decimal:
    """Amounts stay Decimal (rounded to the paisa); dumps_exact writes them as JSON numbers."""
    return q2(value)


_DEC = re.compile(r'"__dec__(-?[0-9.]+)__"')


def dumps_exact(obj, indent=2) -> str:
    """json.dumps that writes Decimal as a JSON number digit-for-digit (never via binary floats)."""
    def default(o):
        if isinstance(o, Decimal):
            return f"__dec__{o}__"
        raise TypeError(f"{type(o).__name__} is not JSON serialisable")
    return _DEC.sub(r'\1', json.dumps(obj, default=default, indent=indent, ensure_ascii=False))


def build_einvoice_payload(invoice) -> dict:
    from apps.core.models import Setting
    setting = Setting.get_solo()
    cust = invoice.customer
    items = []
    for i, line in enumerate(invoice.lines.select_related('product__item'), start=1):
        total = line.taxable + line.cgst + line.sgst + line.igst
        items.append({
            'SlNo': str(i),
            'PrdDesc': line.product.item.name,
            'IsServc': 'N',
            'HsnCd': line.hsn,
            'Qty': _num(line.qty),
            'Unit': UNIT_CODE,
            'UnitPrice': _num(line.rate),
            'TotAmt': _num(line.taxable),
            'Discount': 0,
            'AssAmt': _num(line.taxable),
            'GstRt': _num(line.gst_rate),
            'IgstAmt': _num(line.igst),
            'CgstAmt': _num(line.cgst),
            'SgstAmt': _num(line.sgst),
            'TotItemVal': _num(total),
        })
    return {
        'Version': '1.1',
        'TranDtls': {'TaxSch': 'GST', 'SupTyp': 'B2B', 'RegRev': 'N', 'IgstOnIntra': 'N'},
        'DocDtls': {'Typ': 'INV', 'No': invoice.number, 'Dt': invoice.date.strftime('%d/%m/%Y')},
        'SellerDtls': {
            'Gstin': setting.seller_gstin,
            'LglNm': setting.seller_name,
            'Addr1': (setting.seller_address or '')[:100],
            'Loc': _place(setting.seller_address),
            'Pin': _pin(setting.seller_address),
            'Stcd': setting.seller_state_code,
        },
        'BuyerDtls': {
            'Gstin': cust.gstin,
            'LglNm': cust.name,
            'Pos': invoice.place_of_supply,
            'Addr1': (cust.address or '')[:100],
            'Loc': _place(cust.address),
            'Pin': _pin(cust.address),
            'Stcd': cust.state_code,
        },
        'ItemList': items,
        'ValDtls': {
            'AssVal': _num(invoice.taxable),
            'CgstVal': _num(invoice.cgst),
            'SgstVal': _num(invoice.sgst),
            'IgstVal': _num(invoice.igst),
            'RndOffAmt': _num(invoice.round_off),
            'TotInvVal': _num(invoice.total),
        },
    }


def validate_payload(invoice) -> list:
    """IRP-style checks. Returns a list of error strings (empty = valid)."""
    errors = []
    cust = invoice.customer
    if invoice.status != 'POSTED':
        errors.append('Only posted invoices can be registered.')
    if not cust.gstin:
        errors.append('Buyer GSTIN is required for a B2B e-invoice.')
    elif len(cust.gstin) != 15 or cust.gstin[:2] != (cust.state_code or '').zfill(2):
        errors.append('Buyer GSTIN must be 15 characters and start with the buyer state code.')
    if len(invoice.number) > 16:
        errors.append('Document number must be at most 16 characters.')
    lines = list(invoice.lines.all())
    if sum((l.taxable for l in lines), Decimal('0')) != invoice.taxable:
        errors.append('Sum of item assessable values does not match invoice taxable value.')
    tax = invoice.cgst + invoice.sgst + invoice.igst
    if invoice.taxable + tax + invoice.round_off != invoice.total:
        errors.append('Invoice total does not equal taxable + tax + round-off.')
    intra = invoice.place_of_supply == _seller_state()
    if intra and invoice.igst:
        errors.append('IGST charged on an intra-state supply.')
    if not intra and (invoice.cgst or invoice.sgst):
        errors.append('CGST/SGST charged on an inter-state supply.')
    return errors


def _seller_state() -> str:
    from apps.core.models import Setting
    return Setting.get_solo().seller_state_code


def compute_irn(seller_gstin: str, financial_year: str, doc_type: str, doc_no: str) -> str:
    """The IRP's IRN: SHA-256 hex of GSTIN + FY + doc type + doc number."""
    return hashlib.sha256(f"{seller_gstin}{financial_year}{doc_type}{doc_no}".encode()).hexdigest()


@transaction.atomic
def register_irn(invoice, user):
    """Mock IRP call: validate, compute IRN, store the acknowledgement."""
    from apps.core.models import Setting
    from apps.integrations.models import EInvoice

    existing = EInvoice.objects.filter(invoice=invoice).first()
    if existing:
        return existing
    errors = validate_payload(invoice)
    if errors:
        raise EInvoiceValidationError(' '.join(errors))

    payload = build_einvoice_payload(invoice)
    seller_gstin = Setting.get_solo().seller_gstin
    irn = compute_irn(seller_gstin, invoice.financial_year, 'INV', invoice.number)
    now = timezone.now()
    ack_no = f"{now:%y}{(EInvoice.objects.count() + 1):012d}"
    qr = {
        'SellerGstin': seller_gstin, 'BuyerGstin': invoice.customer.gstin,
        'DocNo': invoice.number, 'DocTyp': 'INV', 'DocDt': payload['DocDtls']['Dt'],
        'TotInvVal': payload['ValDtls']['TotInvVal'], 'ItemCnt': len(payload['ItemList']),
        'MainHsnCode': payload['ItemList'][0]['HsnCd'] if payload['ItemList'] else '',
        'Irn': irn, 'IrnDt': now.strftime('%Y-%m-%d %H:%M:%S'),
    }
    record = EInvoice.objects.create(
        invoice=invoice, irn=irn, ack_no=ack_no, ack_date=now,
        payload=json.loads(dumps_exact(payload), parse_float=str),
        signed_qr=base64.b64encode(dumps_exact(qr, indent=None).encode()).decode(), created_by=user,
    )
    log_audit(user, 'EInvoice', record.id, 'CREATE', after={
        'invoice': invoice.number, 'irn': irn, 'ack_no': ack_no,
    })
    return record


def cancel_irn(invoice, user, reason: str = ''):
    """Mark the IRN cancelled when the invoice is cancelled by credit note."""
    from apps.integrations.models import EInvoice
    record = EInvoice.objects.filter(invoice=invoice, status=EInvoice.Status.ACTIVE).first()
    if record is None:
        return None
    record.status = EInvoice.Status.CANCELLED
    record.cancelled_at = timezone.now()
    record.save(update_fields=['status', 'cancelled_at'])
    log_audit(user, 'EInvoice', record.id, 'CANCEL', before={'status': 'ACT'},
              after={'status': 'CNL', 'reason': reason})
    return record


def build_eway_bill_payload(invoice, vehicle_no: str = '', distance_km: int = 0) -> dict:
    """NIC e-Way Bill bulk-generation JSON for one invoice (outward supply by road)."""
    from apps.core.models import Setting
    setting = Setting.get_solo()
    cust = invoice.customer
    if not vehicle_no:
        dispatch = invoice.dispatches.first()
        vehicle_no = dispatch.vehicle_no if dispatch else ''
    items = []
    for i, line in enumerate(invoice.lines.select_related('product__item'), start=1):
        half = q2(line.gst_rate / 2)
        intra = bool(line.cgst or line.sgst)
        items.append({
            'itemNo': i,
            'productName': line.product.item.name,
            'productDesc': line.product.item.name,
            'hsnCode': int(line.hsn),
            'quantity': _num(line.qty),
            'qtyUnit': UNIT_CODE,
            'taxableAmount': _num(line.taxable),
            'cgstRate': _num(half if intra else Decimal('0')),
            'sgstRate': _num(half if intra else Decimal('0')),
            'igstRate': _num(Decimal('0') if intra else line.gst_rate),
            'cessRate': 0,
        })
    return {
        'version': '1.0.0621',
        'billLists': [{
            'userGstin': setting.seller_gstin,
            'supplyType': 'O', 'subSupplyType': 1, 'docType': 'INV',
            'docNo': invoice.number, 'docDate': invoice.date.strftime('%d/%m/%Y'),
            'transType': 1,
            'fromGstin': setting.seller_gstin, 'fromTrdName': setting.seller_name,
            'fromAddr1': (setting.seller_address or '')[:120],
            'fromPlace': _place(setting.seller_address),
            'fromPincode': _pin(setting.seller_address),
            'fromStateCode': int(setting.seller_state_code),
            'actualFromStateCode': int(setting.seller_state_code),
            'toGstin': cust.gstin or 'URP', 'toTrdName': cust.name,
            'toAddr1': (cust.address or '')[:120], 'toPlace': _place(cust.address),
            'toPincode': _pin(cust.address),
            'toStateCode': int(cust.state_code or invoice.place_of_supply),
            'actualToStateCode': int(invoice.place_of_supply),
            'totalValue': _num(invoice.taxable),
            'cgstValue': _num(invoice.cgst), 'sgstValue': _num(invoice.sgst),
            'igstValue': _num(invoice.igst), 'cessValue': 0,
            'totInvValue': _num(invoice.total),
            'transMode': 1, 'transDistance': distance_km,
            'vehicleNo': vehicle_no.replace(' ', '').upper(), 'vehicleType': 'R',
            'itemList': items,
        }],
    }


def eway_bill_required(invoice) -> bool:
    return invoice.total > EWAY_BILL_THRESHOLD
