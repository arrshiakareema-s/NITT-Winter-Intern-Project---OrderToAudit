"""
Tally-compatible XML export (Tally Prime / ERP 9 "Import Data" envelope).

The accountant imports one file per period (Gateway of Tally > Import >
Transactions). Daily work never needs Tally: this is a one-way export.

What is exported for the date range:
- Ledger masters for every party, the sales/purchase ledgers per GST rate,
  the output-tax ledgers and the cash/bank ledgers (so the import does not
  fail on a fresh company)
- Sales vouchers (one per invoice, cancelled ones included as posted —
  their reversal is the Credit Note voucher dated on its own date)
- Credit Note vouchers
- Receipt vouchers (payments), with bill-wise allocation to invoices
- Purchase vouchers

Tally sign convention: debit amounts are negative, credit amounts positive,
and ISDEEMEDPOSITIVE is "Yes" on debit lines. Every voucher nets to zero
(asserted in tests).
"""

from decimal import Decimal
from xml.sax.saxutils import escape

from apps.core.money import q2
from apps.integrations.gst_states import state_name

CGST, SGST, IGST = 'Output CGST', 'Output SGST', 'Output IGST'
CASH, BANK = 'Cash', 'Bank Account'


def _d(date) -> str:
    return date.strftime('%Y%m%d')


def _amt(value: Decimal) -> str:
    return f"{q2(value):.2f}"


def _sales_ledger(rate) -> str:
    return f"Sales @ {q2(rate).normalize():f}% GST"


def _entry(ledger: str, amount: Decimal, bills: list = None) -> str:
    """One LEDGERENTRIES.LIST. amount < 0 = debit, > 0 = credit."""
    deemed = 'Yes' if amount < 0 else 'No'
    bill_xml = ''
    for name, bill_type, bill_amount in bills or []:
        bill_xml += (
            '<BILLALLOCATIONS.LIST>'
            f'<NAME>{escape(name)}</NAME><BILLTYPE>{bill_type}</BILLTYPE>'
            f'<AMOUNT>{_amt(bill_amount)}</AMOUNT>'
            '</BILLALLOCATIONS.LIST>'
        )
    return (
        '<LEDGERENTRIES.LIST>'
        f'<LEDGERNAME>{escape(ledger)}</LEDGERNAME>'
        f'<ISDEEMEDPOSITIVE>{deemed}</ISDEEMEDPOSITIVE>'
        f'<AMOUNT>{_amt(amount)}</AMOUNT>'
        f'{bill_xml}'
        '</LEDGERENTRIES.LIST>'
    )


def _voucher(vch_type: str, date, number: str, party: str, narration: str,
             entries: list, extra: str = '') -> str:
    return (
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        f'<VOUCHER VCHTYPE="{vch_type}" ACTION="Create">'
        f'<DATE>{_d(date)}</DATE>'
        f'<EFFECTIVEDATE>{_d(date)}</EFFECTIVEDATE>'
        f'<VOUCHERTYPENAME>{vch_type}</VOUCHERTYPENAME>'
        f'<VOUCHERNUMBER>{escape(number)}</VOUCHERNUMBER>'
        f'<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>'
        f'{extra}'
        f'<NARRATION>{escape(narration)}</NARRATION>'
        + ''.join(entries) +
        '</VOUCHER></TALLYMESSAGE>'
    )


def _ledger_master(name: str, parent: str, extra: str = '') -> str:
    return (
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        f'<LEDGER NAME="{escape(name)}" ACTION="Create">'
        f'<NAME>{escape(name)}</NAME><PARENT>{escape(parent)}</PARENT>{extra}'
        '</LEDGER></TALLYMESSAGE>'
    )


def sales_voucher_entries(invoice) -> list:
    """(ledger, signed amount) pairs for a sales invoice; they sum to zero."""
    entries = [(invoice.customer.name, -invoice.total)]
    by_rate = {}
    for line in invoice.lines.all():
        by_rate[line.gst_rate] = by_rate.get(line.gst_rate, Decimal('0')) + line.taxable
    for rate, taxable in sorted(by_rate.items()):
        entries.append((_sales_ledger(rate), taxable))
    for ledger, amount in ((CGST, invoice.cgst), (SGST, invoice.sgst), (IGST, invoice.igst)):
        if amount:
            entries.append((ledger, amount))
    if invoice.round_off:
        entries.append(('Round Off', invoice.round_off))
    return entries


def credit_note_entries(cn) -> list:
    inv = cn.invoice
    entries = [(inv.customer.name, cn.total)]
    by_rate = {}
    for line in inv.lines.all():
        by_rate[line.gst_rate] = by_rate.get(line.gst_rate, Decimal('0')) + line.taxable
    if cn.taxable == inv.taxable:
        # Full reversal (the only kind the app raises): mirror the invoice's rate split
        for rate, taxable in sorted(by_rate.items()):
            entries.append((_sales_ledger(rate), -taxable))
    else:
        rate = min(by_rate) if by_rate else Decimal('0')
        entries.append((_sales_ledger(rate), -cn.taxable))
    for ledger, amount in ((CGST, cn.cgst), (SGST, cn.sgst), (IGST, cn.igst)):
        if amount:
            entries.append((ledger, -amount))
    return entries


def receipt_entries(payment) -> list:
    cash_or_bank = CASH if payment.mode == 'CASH' else BANK
    return [(cash_or_bank, -payment.amount), (payment.customer.name, payment.amount)]


def purchase_entries(purchase) -> list:
    total = q2(purchase.get_total_value())
    return [('Purchases', -total), (purchase.supplier.name, total)]


def build_tally_xml(from_date=None, to_date=None, company: str = None) -> str:
    from apps.core.models import Setting
    from apps.masters.models import Customer, Supplier
    from apps.purchasing.models import Purchase
    from apps.sales.models import CreditNote, Invoice, Payment

    setting = Setting.get_solo()
    company = company or setting.seller_name

    def in_range(qs):
        if from_date:
            qs = qs.filter(date__gte=from_date)
        if to_date:
            qs = qs.filter(date__lte=to_date)
        return qs

    invoices = in_range(Invoice.objects.select_related('customer').prefetch_related('lines'))
    credit_notes = in_range(CreditNote.objects.filter(status='POSTED').select_related('invoice__customer'))
    payments = in_range(Payment.objects.select_related('customer').prefetch_related('allocations__invoice'))
    purchases = in_range(Purchase.objects.select_related('supplier').prefetch_related('lines'))

    messages = []
    # ---- Ledger masters ----
    for c in Customer.objects.all():
        extra = (f'<PARTYGSTIN>{escape(c.gstin)}</PARTYGSTIN>' if c.gstin else '') + \
                f'<LEDSTATENAME>{escape(state_name(c.state_code))}</LEDSTATENAME>' + \
                '<ISBILLWISEON>Yes</ISBILLWISEON>'
        messages.append(_ledger_master(c.name, 'Sundry Debtors', extra))
    for s in Supplier.objects.all():
        extra = (f'<PARTYGSTIN>{escape(s.gstin)}</PARTYGSTIN>' if s.gstin else '') + \
                '<ISBILLWISEON>Yes</ISBILLWISEON>'
        messages.append(_ledger_master(s.name, 'Sundry Creditors', extra))
    rates = sorted({line.gst_rate for inv in invoices for line in inv.lines.all()})
    for rate in rates:
        messages.append(_ledger_master(_sales_ledger(rate), 'Sales Accounts'))
    for ledger, kind in ((CGST, 'Central Tax'), (SGST, 'State Tax'), (IGST, 'Integrated Tax')):
        messages.append(_ledger_master(
            ledger, 'Duties & Taxes',
            f'<TAXTYPE>GST</TAXTYPE><GSTDUTYHEAD>{kind}</GSTDUTYHEAD>'))
    messages.append(_ledger_master('Purchases', 'Purchase Accounts'))
    messages.append(_ledger_master('Round Off', 'Indirect Expenses'))
    messages.append(_ledger_master(CASH, 'Cash-in-Hand'))
    messages.append(_ledger_master(BANK, 'Bank Accounts'))

    # ---- Vouchers ----
    for inv in invoices.order_by('date', 'id'):
        items = '; '.join(f"{l.product.item.name} x {q2(l.qty).normalize():f} @ {l.rate}"
                          for l in inv.lines.all())
        party = inv.customer.name
        entries = []
        for ledger, amount in sales_voucher_entries(inv):
            bills = [(inv.number, 'New Ref', amount)] if ledger == party else None
            entries.append(_entry(ledger, amount, bills))
        extra = (
            (f'<PARTYGSTIN>{escape(inv.customer.gstin)}</PARTYGSTIN>' if inv.customer.gstin else '')
            + f'<PLACEOFSUPPLY>{escape(state_name(inv.place_of_supply))}</PLACEOFSUPPLY>'
            + f'<REFERENCE>{escape(inv.order.order_no)}</REFERENCE>'
        )
        messages.append(_voucher('Sales', inv.date, inv.number, party,
                                 f'{items}. Order {inv.order.order_no}.', entries, extra))

    for cn in credit_notes.order_by('date', 'id'):
        party = cn.invoice.customer.name
        entries = []
        for ledger, amount in credit_note_entries(cn):
            bills = [(cn.invoice.number, 'Agst Ref', amount)] if ledger == party else None
            entries.append(_entry(ledger, amount, bills))
        messages.append(_voucher('Credit Note', cn.date, cn.number, party,
                                 f'Against {cn.invoice.number}: {cn.reason}', entries))

    for p in payments.order_by('date', 'id'):
        party = p.customer.name
        allocs = [(a.invoice.number, 'Agst Ref', a.amount) for a in p.allocations.all()]
        unallocated = q2(p.amount - sum((a[2] for a in allocs), Decimal('0')))
        if unallocated > 0:
            allocs.append((p.number, 'On Account', unallocated))
        entries = []
        for ledger, amount in receipt_entries(p):
            entries.append(_entry(ledger, amount, allocs if ledger == party else None))
        messages.append(_voucher('Receipt', p.date, p.number, party,
                                 f'{p.get_mode_display()} {p.reference}'.strip(), entries))

    for pur in purchases.order_by('date', 'id'):
        party = pur.supplier.name
        entries = []
        for ledger, amount in purchase_entries(pur):
            bills = [(pur.bill_no or pur.number, 'New Ref', amount)] if ledger == party else None
            entries.append(_entry(ledger, amount, bills))
        items = '; '.join(f"{l.item.name} {q2(l.qty).normalize():f} {l.uom.code} @ {l.rate}"
                          for l in pur.lines.all())
        messages.append(_voucher('Purchase', pur.date, pur.number, party,
                                 f'Bill {pur.bill_no}: {items}', entries,
                                 f'<REFERENCE>{escape(pur.bill_no)}</REFERENCE>'))

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ENVELOPE>'
        '<HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>'
        '<BODY><IMPORTDATA>'
        '<REQUESTDESC><REPORTNAME>All Masters</REPORTNAME>'
        f'<STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY></STATICVARIABLES>'
        '</REQUESTDESC>'
        '<REQUESTDATA>' + ''.join(messages) + '</REQUESTDATA>'
        '</IMPORTDATA></BODY></ENVELOPE>\n'
    )
