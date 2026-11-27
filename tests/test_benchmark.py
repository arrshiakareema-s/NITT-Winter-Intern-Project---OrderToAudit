"""
Acceptance test: asserts every row in the benchmark table (section 11).
Runs the full benchmark flow through the services layer.
"""

import datetime
from decimal import Decimal

import pytest
from django.core.management import call_command

from apps.core.models import Setting
from apps.core.management.commands.run_benchmark import run_benchmark


class TestBenchmark:
    """Every expected result from the plan's section 11 table."""
    
    @pytest.fixture
    def results(self, db):
        call_command('seed_benchmark')
        return run_benchmark()
    
    def test_flour_closing(self, results):
        assert results['flour_closing'] == Decimal('120')
    
    def test_oil_closing(self, results):
        assert results['oil_closing'] == Decimal('19.5')
    
    def test_spice_closing(self, results):
        assert results['spice_closing'] == Decimal('3.8')
    
    def test_pouches_closing(self, results):
        assert results['pouch_closing'] == Decimal('306')
    
    def test_cartons_closing(self, results):
        assert results['carton_closing'] == Decimal('21')
    
    def test_fg_after_run(self, results):
        assert results['fg_after_run'] == Decimal('238')
    
    def test_fg_after_dispatch(self, results):
        assert results['fg_after_dispatch'] == Decimal('88')
    
    def test_yield_variance(self, results):
        assert results['yield_variance'] == Decimal('-6.00')
        assert results['yield_flagged'] is True
    
    def test_oil_variance(self, results):
        oil = results['line_variances']['RM-OIL']
        assert oil[0] == Decimal('5.00')
        assert oil[1] is True  # flagged
    
    def test_flour_variance(self, results):
        flour = results['line_variances']['RM-FLOUR']
        assert flour[0] == Decimal('0.00')
        assert flour[1] is False  # not flagged
    
    def test_spice_variance(self, results):
        spice = results['line_variances']['RM-SPICE']
        assert spice[0] == Decimal('0.00')
        assert spice[1] is False
    
    def test_pouch_variance(self, results):
        pouch = results['line_variances']['PK-POUCH']
        assert pouch[0] == Decimal('-3.00')
        assert pouch[1] is False  # tolerance strictly greater than 3%
    
    def test_carton_variance(self, results):
        carton = results['line_variances']['PK-CARTON']
        assert carton[0] == Decimal('-10.00')
        assert carton[1] is True
    
    def test_retailer_a_invoice(self, results):
        assert results['invoice_a_taxable'] == Decimal('7500.00')
        assert results['invoice_a_cgst'] == Decimal('187.50')
        assert results['invoice_a_sgst'] == Decimal('187.50')
        assert results['invoice_a_total'] == Decimal('7875.00')
    
    def test_retailer_a_outstanding(self, results):
        assert results['retailer_a_outstanding'] == Decimal('3875.00')
    
    def test_distributor_b_shortage(self, results):
        assert results['distributor_b_ordered'] == Decimal('120')
        assert results['distributor_b_available'] == Decimal('88')
        assert results['distributor_b_shortage'] == Decimal('32')
        assert results['order_b_status'] == 'ON_HOLD'
    
    def test_distributor_b_igst_preview(self, results):
        preview = results['distributor_b_igst_preview']
        assert preview['igst'] == Decimal('300.00')
        assert preview['taxable'] == Decimal('6000.00')
    
    def test_weighted_average_flour_rate(self, results):
        assert results['flour_wac'] == Decimal('43.1250')
    
    def test_run_material_cost(self, results):
        assert results['run_material_cost'] == Decimal('4055.00')
    
    def test_run_total_cost(self, results):
        assert results['run_total_cost'] == Decimal('5855.00')
        assert results['run_overhead_cost'] == Decimal('1800.00')
    
    def test_cost_per_packet(self, results):
        # 5855 / 188 = 31.1436 → displayed 31.14
        from apps.core.money import q2
        assert q2(results['cost_per_packet']) == Decimal('31.14')
    
    def test_margin_per_packet(self, results):
        assert results['margin_per_packet'] == Decimal('18.86')