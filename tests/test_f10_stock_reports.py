"""
F10 tests: stock summary/ledger reports with date ranges and identity Check.
(Rename to test_f10_stock_reports.py when F10 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.core.management.commands.run_benchmark import run_benchmark
from apps.reports.reports import stock_summary_report, stock_ledger_report


def _row_for(headers, rows, item_code):
    idx = headers.index('Item')
    for row in rows:
        if row[idx].startswith(item_code):
            return row
    raise AssertionError(f'{item_code} not in report')


@pytest.fixture
def benchmark_report(seeded):
    from apps.masters.models import Supplier
    Supplier.objects.get_or_create(name='Supplier S1',
                                   defaults={'gstin': '33DDDDD3333D1Z8', 'state_code': '33'})
    run_benchmark()
    return seeded


class TestStockSummaryReport:
    def test_identity_and_numbers_after_benchmark(self, benchmark_report):
        from tests.conftest import BENCHMARK_DATE
        headers, rows = stock_summary_report(from_date=BENCHMARK_DATE)
        
        flour = _row_for(headers, rows, 'RM-FLOUR')
        assert flour[3] == Decimal('100.000')   # opening
        assert flour[4] == Decimal('60.000')    # receipts
        assert flour[5] == Decimal('40.000')    # issues
        assert flour[6] == Decimal('0.000')     # adjustments
        assert flour[7] == Decimal('120.000')   # closing
        
        fg = _row_for(headers, rows, 'FG-MURUKKU')
        assert fg[3] == Decimal('50.000')
        assert fg[4] == Decimal('188.000')
        assert fg[5] == Decimal('150.000')
        assert fg[6] == Decimal('0.000')
        assert fg[7] == Decimal('88.000')
        
        # Check column is 0 for every row
        check_idx = headers.index('Check')
        for row in rows:
            assert row[check_idx] == Decimal('0.000'), f"identity broken for {row[0]}"
    
    def test_date_range_excludes_run(self, benchmark_report):
        from tests.conftest import BENCHMARK_DATE
        # October only: before the benchmark run, flour is 100 (opening) and
        # nothing else happened.
        headers, rows = stock_summary_report(
            from_date=BENCHMARK_DATE - datetime.timedelta(days=31),
            to_date=BENCHMARK_DATE - datetime.timedelta(days=1),
        )
        flour = _row_for(headers, rows, 'RM-FLOUR')
        assert flour[4] == Decimal('100.000')   # receipts = opening stock
        assert flour[5] == Decimal('0.000')     # no issues yet
        assert flour[7] == Decimal('100.000')   # closing 100
        
        # November: the 60 receipt and 40 issue appear in this period
        headers, rows = stock_summary_report(from_date=BENCHMARK_DATE)
        flour = _row_for(headers, rows, 'RM-FLOUR')
        assert flour[3] == Decimal('100.000')   # opening from October
        assert flour[4] == Decimal('60.000')
        assert flour[5] == Decimal('40.000')
    
    def test_ledger_report_has_opening_row(self, benchmark_report):
        from tests.conftest import BENCHMARK_DATE
        from apps.masters.models import Item
        flour = Item.objects.get(code='RM-FLOUR')
        headers, rows = stock_ledger_report(flour.id)
        # An opening-balance row precedes the movements
        type_idx = headers.index('Type')
        assert any('Opening' in str(row[type_idx]) for row in rows)