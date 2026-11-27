"""
F12 tests: outward supplies include every invoice dated in the period
whatever its status; credit notes reported on their own date; net totals.
(Rename to test_f12_gst_cancellations.py when F12 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import Invoice, CreditNote
from apps.reports.reports import gst_summary, sales_register


@pytest.fixture
def cancelled_across_months(seeded, benchmark_date):
    """Invoice dated Nov, cancelled in Dec."""
    data = seeded
    nov = benchmark_date
    dec = benchmark_date + datetime.timedelta(days=31)
    
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=nov,
        lines=[{'product': data['product'], 'uom': 'PACKET',
                'qty': Decimal('20'), 'price': Decimal('50.00')}],
        user=data['users']['salesman_a'],
    )
    sales_services.approve_order(order, data['users']['admin'])
    invoice = sales_services.create_invoice(order, data['users']['admin'], date=nov)
    credit_note = sales_services.cancel_invoice_with_credit_note(
        invoice, data['users']['admin'], reason='wrong order',
        return_stock=False, date=dec,
    )
    return data, invoice, credit_note


def _rate_rows(sections):
    return sections['rate_wise']['rows']


def _net_row(rows):
    return rows[-1]


def _less_cn_row(rows):
    return rows[-2]


class TestGstCancellations:
    def test_november_includes_invoice(self, cancelled_across_months):
        data, invoice, credit_note = cancelled_across_months
        nov = invoice.date
        sections = gst_summary(from_date=nov, to_date=nov)
        rows = _rate_rows(sections)
        
        # Rate rows include the invoice despite its later cancellation
        net = _net_row(rows)
        taxable_idx = 2
        assert Decimal(net[taxable_idx]) == Decimal('1000.00')
        assert Decimal(net[3]) == Decimal('25.00')   # CGST
        assert Decimal(net[4]) == Decimal('25.00')   # SGST
    
    def test_december_shows_credit_note(self, cancelled_across_months):
        data, invoice, credit_note = cancelled_across_months
        dec = credit_note.date
        sections = gst_summary(from_date=dec, to_date=dec)
        rows = _rate_rows(sections)
        less = _less_cn_row(rows)
        net = _net_row(rows)
        
        assert less[0] == 'Credit notes'
        assert Decimal(less[2]) == Decimal('-1000.00')
        assert Decimal(net[2]) == Decimal('-1000.00')
    
    def test_november_plus_december_net_to_zero(self, cancelled_across_months):
        data, invoice, credit_note = cancelled_across_months
        nov_sections = gst_summary(from_date=invoice.date, to_date=invoice.date)
        dec_sections = gst_summary(from_date=credit_note.date, to_date=credit_note.date)
        
        nov_net = _net_row(_rate_rows(nov_sections))
        dec_net = _net_row(_rate_rows(dec_sections))
        for idx in (2, 3, 4, 5):
            assert Decimal(nov_net[idx]) + Decimal(dec_net[idx]) == Decimal('0')
    
    def test_sales_register_lists_cancelled_invoice_with_status(self, cancelled_across_months):
        data, invoice, credit_note = cancelled_across_months
        headers, rows = sales_register(from_date=invoice.date, to_date=invoice.date)
        status_idx = headers.index('Status')
        numbers = [row[0] for row in rows]
        assert invoice.number in numbers
        for row in rows:
            if row[0] == invoice.number:
                assert row[status_idx] == 'CANCELLED'