"""
F11 tests: production report has one row per material line.
(Rename to test_f11_production_report.py when F11 code lands.)
"""

import pytest

from apps.core.management.commands.run_benchmark import run_benchmark
from apps.reports.reports import production_report


@pytest.fixture
def report_rows(seeded):
    from apps.masters.models import Supplier
    Supplier.objects.get_or_create(name='Supplier S1',
                                   defaults={'gstin': '33DDDDD3333D1Z8', 'state_code': '33'})
    run_benchmark()
    headers, rows = production_report()
    return headers, rows


class TestProductionReport:
    def test_five_material_rows(self, report_rows):
        headers, rows = report_rows
        assert len(rows) == 5  # flour, oil, spice, pouch, carton
    
    def test_row_columns(self, report_rows):
        headers, rows = report_rows
        assert headers[:5] == ['Run', 'Date', 'Product', 'Item', 'Planned']
        assert 'Actual' in headers
        assert 'Wastage' in headers
        assert 'Variance %' in headers
        assert 'Flag' in headers
        assert 'Yield variance %' in headers
    
    def test_oil_flagged_pouch_not(self, report_rows):
        headers, rows = report_rows
        item_idx = headers.index('Item')
        var_idx = headers.index('Variance %')
        flag_idx = headers.index('Flag')
        
        by_item = {row[item_idx].split(' - ')[0]: row for row in rows}
        oil = by_item['RM-OIL']
        assert oil[var_idx] == 5.0 or str(oil[var_idx]) == '5.00'
        assert oil[flag_idx] == 'YES'
        
        pouch = by_item['PK-POUCH']
        assert str(pouch[var_idx]) in ('-3.0', '-3.00')
        assert pouch[flag_idx] == 'no'
    
    def test_yield_variance_column(self, report_rows):
        headers, rows = report_rows
        yv_idx = headers.index('Yield variance %')
        for row in rows:
            assert str(row[yv_idx]) == '-6.00'