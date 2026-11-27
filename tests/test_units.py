"""
Unit conversion tests.
"""

from decimal import Decimal

import pytest

from apps.core.units import convert_qty, packs_to_cartons, cartons_to_packs
from apps.core.money import q3


class TestUnitConversion:
    def test_g_to_kg(self, units):
        result = convert_qty(Decimal('1000'), units['g'], units['kg'])
        assert result == Decimal('1')
    
    def test_kg_to_g(self, units):
        result = convert_qty(Decimal('40'), units['kg'], units['g'])
        assert result == Decimal('40000')
    
    def test_ml_to_l(self, units):
        result = convert_qty(Decimal('10000'), units['ml'], units['L'])
        assert result == Decimal('10')
    
    def test_l_to_ml(self, units):
        result = convert_qty(Decimal('10.5'), units['L'], units['ml'])
        assert result == Decimal('10500')
    
    def test_piece_to_piece(self, units):
        result = convert_qty(Decimal('194'), units['piece'], units['piece'])
        assert result == Decimal('194')
    
    def test_kg_to_kg_identity(self, units):
        result = convert_qty(Decimal('1.2'), units['kg'], units['kg'])
        assert result == Decimal('1.2')
    
    def test_cross_dimension_raises(self, units):
        with pytest.raises(ValueError):
            convert_qty(Decimal('5'), units['kg'], units['L'])


class TestPackCartonConversion:
    def test_cartons_to_packs(self):
        assert cartons_to_packs(Decimal('1'), 20) == Decimal('20')
        assert cartons_to_packs(Decimal('9.4'), 20) == Decimal('188')
    
    def test_packs_to_cartons(self):
        assert packs_to_cartons(Decimal('188'), 20) == Decimal('9.4')
        assert packs_to_cartons(Decimal('200'), 20) == Decimal('10')
    
    def test_zero_packs_per_carton(self):
        assert packs_to_cartons(Decimal('10'), 0) == Decimal('0')