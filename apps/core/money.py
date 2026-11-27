"""
Money utilities - Decimal-only arithmetic with proper rounding.
"""

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Union

# Precision constants
QTY_PRECISION = Decimal('0.001')  # 3 decimal places
RATE_PRECISION = Decimal('0.0001')  # 4 decimal places
MONEY_PRECISION = Decimal('0.01')  # 2 decimal places


def parse_decimal(value, field: str = 'value') -> Decimal:
    """Parse a Decimal with a readable error message."""
    if not isinstance(value, Decimal):
        value = str(value).strip()
        if value == '':
            raise ValueError(f"Please enter a number for {field}.")
    try:
        return Decimal(value)
    except InvalidOperation:
        raise ValueError(f"Invalid number for {field}: {value!r}")


def q2(value: Union[Decimal, float, int, str]) -> Decimal:
    """Round to 2 decimal places (money precision) using ROUND_HALF_UP."""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(MONEY_PRECISION, rounding=ROUND_HALF_UP)


def q3(value: Union[Decimal, float, int, str]) -> Decimal:
    """Round to 3 decimal places (quantity precision) using ROUND_HALF_UP."""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(QTY_PRECISION, rounding=ROUND_HALF_UP)


def q4(value: Union[Decimal, float, int, str]) -> Decimal:
    """Round to 4 decimal places (rate precision) using ROUND_HALF_UP."""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(RATE_PRECISION, rounding=ROUND_HALF_UP)


def multiply_qty_rate(qty: Union[Decimal, float, int, str], rate: Union[Decimal, float, int, str]) -> Decimal:
    """Multiply quantity by rate and round to money precision."""
    return q2(Decimal(str(qty)) * Decimal(str(rate)))


def divide_money_qty(value: Union[Decimal, float, int, str], qty: Union[Decimal, float, int, str]) -> Decimal:
    """Divide money by quantity and round to rate precision."""
    if Decimal(str(qty)) == 0:
        return Decimal('0')
    return q4(Decimal(str(value)) / Decimal(str(qty)))