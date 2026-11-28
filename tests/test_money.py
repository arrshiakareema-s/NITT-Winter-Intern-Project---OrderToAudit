"""
Money tests: rounding helpers and the no-float rule.
"""

import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pytest

from apps.core.money import q2, q3, q4, multiply_qty_rate, divide_money_qty


class TestRounding:
    def test_q2_half_up(self):
        assert q2(Decimal('31.1436')) == Decimal('31.14')
        assert q2(Decimal('31.145')) == Decimal('31.15')
        assert q2(Decimal('31.144')) == Decimal('31.14')
        assert q2('7.5') == Decimal('7.50')

    def test_q2_accepts_float_input(self):
        assert q2(0.1 + 0.2) == Decimal('0.30')

    def test_q3_quantities(self):
        assert q3(Decimal('1.2345')) == Decimal('1.235')
        assert q3(Decimal('1.2344')) == Decimal('1.234')

    def test_q4_rates(self):
        assert q4(Decimal('43.125')) == Decimal('43.1250')
        assert q4(Decimal('1') / Decimal('3')) == Decimal('0.3333')

    def test_multiply_qty_rate(self):
        assert multiply_qty_rate(Decimal('40'), Decimal('43.125')) == Decimal('1725.00')
        assert multiply_qty_rate(Decimal('10.5'), Decimal('140')) == Decimal('1470.00')

    def test_divide_money_qty(self):
        assert divide_money_qty(Decimal('5855'), Decimal('188')) == Decimal('31.1436')
        assert divide_money_qty(Decimal('100'), Decimal('0')) == Decimal('0')


class TestNoFloatRule:
    """Grep money, tax and stock modules for float usage."""
    
    MODULES = [
        'apps/core/money.py',
        'apps/sales/tax.py',
        'apps/sales/models.py',
        'apps/sales/services.py',
        'apps/inventory/models.py',
        'apps/inventory/services.py',
        'apps/inventory/selectors.py',
        'apps/production/models.py',
        'apps/production/services.py',
        'apps/costing/services.py',
        'apps/purchasing/models.py',
        'apps/purchasing/services.py',
        'apps/production/planning.py',
    ]
    # Exports that serialise money: no float() calls (their schema version
    # strings like '1.1' would trip the literal check, so only this one applies)
    EXPORT_MODULES = [
        'apps/integrations/einvoice.py',
        'apps/integrations/tally.py',
    ]
    
    def test_no_float_in_money_tax_stock_code(self):
        """Money, tax and stock modules must not use float()."""
        base = Path(__file__).resolve().parent.parent
        
        # Pattern: float( constructor call (not type annotations, imports, comments)
        pattern = re.compile(r'\bfloat\s*\(')
        
        violations = []
        for module in self.MODULES + self.EXPORT_MODULES:
            path = base / module
            if not path.exists():
                continue
            content = path.read_text(encoding='utf-8')
            for lineno, line in enumerate(content.splitlines(), 1):
                # Skip comments and docstrings mentioning float
                stripped = line.strip()
                if stripped.startswith('#') or stripped.startswith('"') or stripped.startswith("'"):
                    continue
                if pattern.search(line):
                    violations.append(f"{module}:{lineno}: {line.strip()}")
        
        assert not violations, f"float() found in money/tax/stock code:\n" + "\n".join(violations)
    
    def test_no_float_literals_in_decimal_math(self):
        """Money arithmetic must use Decimal literals, not float literals."""
        base = Path(__file__).resolve().parent.parent
        
        # A float literal: digits.digits that isn't part of a Decimal('...') string
        # We check for standalone float literals used with Decimal arithmetic
        pattern = re.compile(r'\b\d+\.\d+\b')
        
        violations = []
        for module in self.MODULES:
            path = base / module
            if not path.exists():
                continue
            content = path.read_text(encoding='utf-8')
            for lineno, line in enumerate(content.splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith('#'):
                    continue
                # Allow inside Decimal('...') strings
                code = re.sub(r"Decimal\(\s*['\"]\d+\.\d+['\"]\s*\)", '', line)
                # Allow in comments
                code = code.split('#')[0]
                if pattern.search(code):
                    violations.append(f"{module}:{lineno}: {line.strip()}")
        
        assert not violations, f"Float literals found in money/tax/stock code:\n" + "\n".join(violations)