"""
GST tax computation.
Same state (seller == buyer): CGST + SGST at half rate each.
Different state: IGST at full rate.
"""

from decimal import Decimal
from apps.core.money import q2


def compute_line_tax(taxable: Decimal, gst_rate: Decimal, is_intra_state: bool) -> dict:
    """
    Compute tax for a line.
    taxable = q2(qty x rate)
    tax = q2(taxable x gst_rate / 100)
    intra: cgst = q2(tax/2), sgst = tax - cgst
    inter: igst = tax
    """
    taxable = q2(taxable)
    gst_rate = Decimal(str(gst_rate))
    tax = q2(taxable * gst_rate / Decimal('100'))
    
    if is_intra_state:
        cgst = q2(tax / Decimal('2'))
        sgst = q2(tax - cgst)
        return {'taxable': taxable, 'cgst': cgst, 'sgst': sgst, 'igst': Decimal('0'),
                'tax': tax, 'gst_rate': gst_rate}
    else:
        return {'taxable': taxable, 'cgst': Decimal('0'), 'sgst': Decimal('0'), 'igst': tax,
                'tax': tax, 'gst_rate': gst_rate}


def is_intra_state(seller_state_code: str, customer_state_code: str) -> bool:
    """Check if seller and buyer are in the same state."""
    return seller_state_code == customer_state_code


def compute_invoice_totals(lines_tax: list) -> dict:
    """
    Compute invoice totals from line tax dicts.
    Sum of line values - register, PDF and GST report always agree.
    """
    taxable = sum((line['taxable'] for line in lines_tax), Decimal('0'))
    cgst = sum((line['cgst'] for line in lines_tax), Decimal('0'))
    sgst = sum((line['sgst'] for line in lines_tax), Decimal('0'))
    igst = sum((line['igst'] for line in lines_tax), Decimal('0'))
    
    total = q2(taxable + cgst + sgst + igst)
    
    return {
        'taxable': q2(taxable),
        'cgst': q2(cgst),
        'sgst': q2(sgst),
        'igst': q2(igst),
        'total': total,
    }


def compute_tax_preview(customer, taxable_value: Decimal) -> dict:
    """Preview tax for an order (single-rate helper)."""
    from apps.core.models import Setting
    setting = Setting.get_solo()
    intra = is_intra_state(setting.seller_state_code, customer.state_code)
    
    # Use default 5% GST for preview (actual rate per product applied at invoice)
    gst_rate = Decimal('5')
    
    line = compute_line_tax(taxable_value, gst_rate, intra)
    return {
        'is_intra_state': intra,
        'taxable': line['taxable'],
        'cgst': line['cgst'],
        'sgst': line['sgst'],
        'igst': line['igst'],
        'total': q2(line['taxable'] + line['cgst'] + line['sgst'] + line['igst']),
    }


def compute_order_tax_preview(order) -> dict:
    """
    Per-line GST preview using each product's real gst_rate, summed.
    Used on the admin order screen.
    """
    from apps.core.models import Setting
    setting = Setting.get_solo()
    intra = is_intra_state(setting.seller_state_code, order.customer.state_code)
    
    line_taxes = []
    rates = set()
    for line in order.lines.all():
        qty = line.qty_in_packets
        tax = compute_line_tax(qty * line.price, line.product.gst_rate, intra)
        line_taxes.append(tax)
        rates.add(str(line.product.gst_rate))
    
    taxable = sum((t['taxable'] for t in line_taxes), Decimal('0'))
    cgst = sum((t['cgst'] for t in line_taxes), Decimal('0'))
    sgst = sum((t['sgst'] for t in line_taxes), Decimal('0'))
    igst = sum((t['igst'] for t in line_taxes), Decimal('0'))
    
    return {
        'is_intra_state': intra,
        'taxable': q2(taxable),
        'cgst': q2(cgst),
        'sgst': q2(sgst),
        'igst': q2(igst),
        'total': q2(taxable + cgst + sgst + igst),
        'rates': sorted(rates),
    }


def get_financial_year(date) -> str:
    """Financial year string from date (April to March)."""
    fy_start = date.year if date.month >= 4 else date.year - 1
    fy_end = fy_start + 1
    return f"{fy_start}-{str(fy_end)[2:]}"


def amount_in_words(amount: Decimal) -> str:
    """Convert amount to words (Indian English)."""
    from num2words import num2words
    rupees = int(amount)
    paise = int((amount - Decimal(rupees)) * 100)
    
    words = num2words(rupees, lang='en_IN').title()
    if paise > 0:
        words += f" and Paise {num2words(paise, lang='en_IN').title()}"
    return words + " Only"