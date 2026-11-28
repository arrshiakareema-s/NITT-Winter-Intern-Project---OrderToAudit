"""
Stretch goals on top of the benchmark scenario:
production planning, reorder report, Tally XML, e-Invoice / e-Way Bill,
GST summary exports and the monthly audit pack.
"""

import hashlib
import io
import json
import xml.etree.ElementTree as ET
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

from apps.core.management.commands.run_benchmark import run_benchmark, reset_benchmark
from apps.integrations import einvoice
from apps.integrations.models import EInvoice
from apps.integrations.tally import build_tally_xml
from apps.masters.models import Customer
from apps.production.planning import get_material_requirements, get_production_plan
from apps.reports import reports
from apps.reports.views import build_audit_pack
from apps.sales import services as sales_services
from apps.sales.models import Invoice


@pytest.fixture
def bench(db):
    call_command('seed_benchmark')
    return run_benchmark()


def _invoice_a():
    return Invoice.objects.get(customer__name='Retailer A')


class TestProductionPlan:
    def test_distributor_b_shortfall_needs_one_batch(self, bench):
        row = get_production_plan()[0]
        assert row['demand'] == Decimal('120')       # Distributor B on hold
        assert row['on_hand'] == Decimal('88')
        assert row['shortfall'] == Decimal('32')
        assert row['batches'] == Decimal('1')
        assert row['planned_output'] == Decimal('200')
        assert row['surplus_after'] == Decimal('168')

    def test_material_requirement_for_plan(self, bench):
        need = {r['item'].code: r for r in get_material_requirements()}
        assert need['RM-FLOUR']['required'] == Decimal('40')
        assert need['RM-OIL']['required'] == Decimal('10')
        assert need['PK-POUCH']['required'] == Decimal('200')
        assert all(r['shortage'] == 0 for r in need.values())  # 120 kg flour, 19.5 L oil ...

    def test_planned_run_counts_as_pipeline(self, bench):
        from apps.production import services as production_services
        row = get_production_plan()[0]
        production_services.create_run(row['product'], row['bom'],
                                       User.objects.get(username='production'),
                                       batches=row['batches'])
        assert get_production_plan()[0]['batches'] == 0

    def test_plan_page(self, bench, client):
        client.force_login(User.objects.get(username='production'))
        resp = client.get('/production/plan/')
        assert resp.status_code == 200
        assert 'make <strong>1 batch</strong>' in resp.content.decode()

    def test_salesman_cannot_see_plan(self, bench, client):
        client.force_login(User.objects.get(username='salesman_a'))
        assert client.get('/production/plan/').status_code == 403


class TestReorderReport:
    def test_statuses(self, bench):
        headers, rows = reports.reorder_report()
        by_code = {r[0]: dict(zip(headers, r)) for r in rows}
        # Oil 19.5 L on hand vs reorder 10 -> OK; spice 3.8 vs 2 -> OK
        assert by_code['RM-OIL']['Status'] == 'OK'
        assert by_code['RM-OIL']['Planned Need'] == Decimal('10')
        assert 'FG-MURUKKU' not in by_code


class TestTallyXml:
    def test_well_formed_and_vouchers_balance(self, bench):
        xml = build_tally_xml()
        root = ET.fromstring(xml)
        vouchers = root.findall('.//VOUCHER')
        types = sorted(v.get('VCHTYPE') for v in vouchers)
        assert types == ['Purchase', 'Receipt', 'Sales']
        for v in vouchers:
            total = sum(Decimal(e.findtext('AMOUNT')) for e in v.findall('LEDGERENTRIES.LIST'))
            assert total == 0, v.findtext('VOUCHERNUMBER')

    def test_sales_voucher_amounts(self, bench):
        root = ET.fromstring(build_tally_xml())
        sales = next(v for v in root.findall('.//VOUCHER') if v.get('VCHTYPE') == 'Sales')
        amounts = {e.findtext('LEDGERNAME'): Decimal(e.findtext('AMOUNT'))
                   for e in sales.findall('LEDGERENTRIES.LIST')}
        assert amounts == {
            'Retailer A': Decimal('-7875.00'),
            'Sales @ 5% GST': Decimal('7500.00'),
            'Output CGST': Decimal('187.50'),
            'Output SGST': Decimal('187.50'),
        }
        assert sales.findtext('PLACEOFSUPPLY') == 'Tamil Nadu'

    def test_receipt_allocated_against_invoice(self, bench):
        root = ET.fromstring(build_tally_xml())
        receipt = next(v for v in root.findall('.//VOUCHER') if v.get('VCHTYPE') == 'Receipt')
        bill = receipt.find('.//BILLALLOCATIONS.LIST')
        assert bill.findtext('NAME') == _invoice_a().number
        assert Decimal(bill.findtext('AMOUNT')) == Decimal('4000.00')

    def test_credit_note_voucher_balances(self, bench):
        admin = User.objects.get(username='admin')
        sales_services.cancel_invoice_with_credit_note(_invoice_a(), admin, 'test', return_stock=True)
        root = ET.fromstring(build_tally_xml())
        cn = next(v for v in root.findall('.//VOUCHER') if v.get('VCHTYPE') == 'Credit Note')
        total = sum(Decimal(e.findtext('AMOUNT')) for e in cn.findall('LEDGERENTRIES.LIST'))
        assert total == 0

    def test_export_view_roles(self, bench, client):
        client.force_login(User.objects.get(username='accountant'))
        resp = client.get('/integrations/tally.xml')
        assert resp.status_code == 200
        assert resp['Content-Type'].startswith('application/xml')
        client.force_login(User.objects.get(username='salesman_a'))
        assert client.get('/integrations/tally.xml').status_code == 403


class TestEInvoice:
    def test_irn_is_portal_hash(self, bench):
        inv = _invoice_a()
        record = einvoice.register_irn(inv, User.objects.get(username='admin'))
        expected = hashlib.sha256(
            f"33AAAAA0000A1Z5{inv.financial_year}INV{inv.number}".encode()).hexdigest()
        assert record.irn == expected
        assert einvoice.register_irn(inv, User.objects.get(username='admin')) == record  # idempotent

    def test_payload_values(self, bench):
        payload = json.loads(einvoice.dumps_exact(einvoice.build_einvoice_payload(_invoice_a())),
                             parse_float=Decimal)
        val = payload['ValDtls']
        assert val['AssVal'] == Decimal('7500.00')
        assert val['CgstVal'] == Decimal('187.50') and val['SgstVal'] == Decimal('187.50')
        assert val['IgstVal'] == 0
        assert val['TotInvVal'] == Decimal('7875.00')
        assert payload['ItemList'][0]['HsnCd'] == '21069099'
        assert payload['SellerDtls']['Pin'] == 620001

    def test_unregistered_buyer_rejected(self, bench):
        inv = _invoice_a()
        Customer.objects.filter(pk=inv.customer_id).update(gstin='')
        inv.refresh_from_db()
        with pytest.raises(einvoice.EInvoiceValidationError):
            einvoice.register_irn(inv, User.objects.get(username='admin'))

    def test_cancel_invoice_cancels_irn(self, bench):
        inv = _invoice_a()
        admin = User.objects.get(username='admin')
        einvoice.register_irn(inv, admin)
        sales_services.cancel_invoice_with_credit_note(inv, admin, 'wrong rate')
        assert EInvoice.objects.get(invoice=inv).status == EInvoice.Status.CANCELLED

    def test_eway_bill_payload_and_threshold(self, bench):
        inv = _invoice_a()
        bill = json.loads(einvoice.dumps_exact(einvoice.build_eway_bill_payload(inv)),
                          parse_float=Decimal)['billLists'][0]
        assert bill['totInvValue'] == Decimal('7875.00')
        assert bill['fromStateCode'] == 33 and bill['toStateCode'] == 33
        assert bill['itemList'][0]['cgstRate'] == Decimal('2.50')
        assert einvoice.eway_bill_required(inv) is False

    def test_dumps_exact_never_uses_floats(self):
        text = einvoice.dumps_exact({'a': Decimal('0.10'), 'b': Decimal('-187.50')}, indent=None)
        assert text == '{"a": 0.10, "b": -187.50}'

    def test_views(self, bench, client):
        inv = _invoice_a()
        client.force_login(User.objects.get(username='admin'))
        resp = client.post(f'/integrations/invoices/{inv.id}/einvoice/')
        assert resp.status_code == 302
        assert EInvoice.objects.filter(invoice=inv).exists()
        resp = client.get(f'/integrations/invoices/{inv.id}/einvoice.json')
        assert json.loads(resp.content)['Irn'] == EInvoice.objects.get(invoice=inv).irn
        assert client.get(f'/integrations/invoices/{inv.id}/ewaybill.json').status_code == 200
        page = client.get(f'/sales/invoices/{inv.id}/').content.decode()
        assert 'IRN' in page and 'first-expiry-first-out' in page

    def test_benchmark_reset_clears_einvoices(self, bench):
        einvoice.register_irn(_invoice_a(), User.objects.get(username='admin'))
        reset_benchmark()
        assert run_benchmark()['invoice_a_total'] == Decimal('7875.00')


class TestReportExports:
    def test_gst_summary_exports(self, bench, client):
        client.force_login(User.objects.get(username='accountant'))
        from openpyxl import load_workbook
        resp = client.get('/reports/gst-summary/?format=xlsx')
        wb = load_workbook(io.BytesIO(resp.content))
        assert len(wb.sheetnames) == 6
        assert 'INV/' in client.get('/reports/gst-summary/?format=csv').content.decode()
        assert client.get('/reports/gst-summary/?format=pdf').content[:4] == b'%PDF'

    def test_month_filter(self, bench, client):
        client.force_login(User.objects.get(username='accountant'))
        resp = client.get('/reports/sales-register/?month=2026-11')
        assert _invoice_a().number in resp.content.decode()
        resp = client.get('/reports/sales-register/?month=2026-12')
        assert _invoice_a().number not in resp.content.decode()

    def test_stock_ledger_all_items_with_batches(self, bench):
        headers, rows = reports.stock_ledger_report()
        assert {r[0] for r in rows} >= {'RM-FLOUR', 'FG-MURUKKU'}
        batch_idx = headers.index('Batch')
        assert any(r[batch_idx].startswith('PRN/') for r in rows if r[0] == 'FG-MURUKKU')

    def test_audit_pack(self, bench, client):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(build_audit_pack(None, None)))
        assert wb.sheetnames[0] == 'Cover'
        for name in ('Sales Register', 'Stock Ledger', 'Production Report', 'Cost Per Packet',
                     'Outstanding & Ageing', 'Batch & Expiry Stock'):
            assert name in wb.sheetnames
        cover = [c.value for c in wb['Cover']['A'] if c.value]
        assert any('holds for every item' in str(v) for v in cover)
        client.force_login(User.objects.get(username='accountant'))
        resp = client.get('/reports/audit-pack/?month=2026-11')
        assert resp.status_code == 200
        client.force_login(User.objects.get(username='production'))
        assert client.get('/reports/audit-pack/?month=2026-11').status_code == 403
