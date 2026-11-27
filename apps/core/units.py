"""
Unit conversion utilities.
All quantities stored in stock UOM (base unit).
Users may enter in other units of the same dimension.
"""

from decimal import Decimal


def convert_qty(qty: Decimal, from_unit, to_unit) -> Decimal:
    """Convert quantity from one unit to another (must be same dimension)."""
    from_dim = getattr(from_unit, 'dimension', None)
    to_dim = getattr(to_unit, 'dimension', None)
    if from_dim != to_dim:
        raise ValueError(f"Cannot convert between {from_dim} and {to_dim}")
    if not isinstance(qty, Decimal):
        qty = Decimal(str(qty))
    to_base = Decimal(str(from_unit.to_base))
    from_base = Decimal(str(to_unit.to_base))
    if from_base == 0:
        return Decimal('0')
    return qty * to_base / from_base


# Pack/Carton conversion for Products
def packs_to_cartons(packs: Decimal, packs_per_carton: int) -> Decimal:
    """Convert packets to cartons."""
    if packs_per_carton <= 0:
        return Decimal('0')
    return packs / Decimal(packs_per_carton)


def cartons_to_packs(cartons: Decimal, packs_per_carton: int) -> Decimal:
    """Convert cartons to packets."""
    return cartons * Decimal(packs_per_carton)