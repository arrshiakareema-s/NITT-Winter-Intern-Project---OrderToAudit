"""
Tax tests: intra-state split, inter-state IGST, invoice totals, numbering.
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales.tax import (compute_line_tax, compute_invoice_totals, compute_tax_preview,
                            get_financial_year, amount_in_words, is_intra_state)
from apps.core.models import DocSequence
from apps.core.money import q2


class TestLineTax:
    def test_intra_state_split_even(self):
        result = compute_line_tax(Decimal('7500'), Decimal('5'), is_intra_state=True)
        assert result['taxable'] == Decimal('7500.00')
        assert result['cgst'] == Decimal('187.50')
        assert result['sgst'] == Decimal('187.50')
        assert result['igst'] == Decimal('0.00')
        assert result['cgst'] + result['sgst'] == result['tax'] == Decimal('375.00')
    
    def test_intra_state_odd_paisa(self):
        """cgst + sgst must equal tax even with odd paisa."""
        result = compute_line_tax(Decimal('1'), Decimal('5'), is_intra_state=True)
        # taxable 1.00, tax 0.05, cgst 0.03 (round half up), sgst 0.02
        assert result['tax'] == Decimal('0.05')
        assert result['cgst'] == Decimal('0.03')
        assert result['sgst'] == Decimal('0.02')
        assert result['cgst'] + result['sgst'] == result['tax']
    
    def test_intra_state_odd_tax(self):
        """Odd total tax: 100.01 * 5% = 5.0005 → 5.00"""
        result = compute_line_tax(Decimal('100.01'), Decimal('5'), is_intra_state=True)
        assert result['tax'] == Decimal('5.00')
        assert result['cgst'] + result['sgst'] == Decimal('5.00')
    
    def test_inter_state_igst(self):
        result = compute_line_tax(Decimal('6000'), Decimal('5'), is_intra_state=False)
        assert result['taxable'] == Decimal('6000.00')
        assert result['igst'] == Decimal('300.00')
        assert result['cgst'] == Decimal('0.00')
        assert result['sgst'] == Decimal('0.00')
    
    def test_taxable_rounds_to_2(self):
        """taxable = q2(qty x rate)"""
        result = compute_line_tax(Decimal('1.005') * Decimal('10'), Decimal('5'), True)
        assert result['taxable'] == Decimal('10.05')


class TestInvoiceTotals:
    def test_total_equals_sum_of_lines(self):
        lines = [
            compute_line_tax(Decimal('7500'), Decimal('5'), True),
            compute_line_tax(Decimal('1000'), Decimal('5'), True),
        ]
        totals = compute_invoice_totals(lines)
        assert totals['taxable'] == Decimal('8500.00')
        assert totals['cgst'] == Decimal('212.50')
        assert totals['sgst'] == Decimal('212.50')
        assert totals['igst'] == Decimal('0.00')
        assert totals['total'] == Decimal('8925.00')
        assert totals['total'] == sum(
            (line['taxable'] + line['cgst'] + line['sgst'] + line['igst'] for line in lines),
            Decimal('0'),
        )


class TestTaxPreview:
    def test_intra_state_preview(self, customers, setting):
        preview = compute_tax_preview(customers['retailer'], Decimal('6000'))
        assert preview['is_intra_state'] is True
        assert preview['cgst'] == Decimal('150.00')
        assert preview['sgst'] == Decimal('150.00')
        assert preview['igst'] == Decimal('0.00')
        assert preview['total'] == Decimal('6300.00')
    
    def test_inter_state_preview_igst(self, customers, setting):
        preview = compute_tax_preview(customers['distributor'], Decimal('6000'))
        assert preview['is_intra_state'] is False
        assert preview['igst'] == Decimal('300.00')
        assert preview['cgst'] == Decimal('0.00')
        assert preview['total'] == Decimal('6300.00')


class TestFinancialYear:
    def test_normal(self):
        assert get_financial_year(datetime.date(2026, 11, 1)) == '2026-27'
        assert get_financial_year(datetime.date(2026, 4, 1)) == '2026-27'
        assert get_financial_year(datetime.date(2026, 3, 31)) == '2025-26'
    
    def test_rolls_over_on_april_1(self):
        assert get_financial_year(datetime.date(2027, 4, 1)) == '2027-28'
        assert get_financial_year(datetime.date(2027, 3, 31)) == '2026-27'


class TestDocSequence:
    def test_gapless_numbering(self, db):
        n1 = DocSequence.next_number(DocSequence.Kind.INVOICE, datetime.date(2026, 11, 1))
        n2 = DocSequence.next_number(DocSequence.Kind.INVOICE, datetime.date(2026, 12, 1))
        n3 = DocSequence.next_number(DocSequence.Kind.INVOICE, datetime.date(2027, 4, 1))
        
        assert n1 == 'INV/2026-27/0001'
        assert n2 == 'INV/2026-27/0002'
        assert n3 == 'INV/2027-28/0001'
    
    def test_credit_note_numbering(self, db):
        n = DocSequence.next_number(DocSequence.Kind.CREDIT_NOTE, datetime.date(2026, 11, 1))
        assert n == 'CN/2026-27/0001'


class TestAmountInWords:
    def test_whole_rupees(self):
        words = amount_in_words(Decimal('7875.00'))
        assert 'Seven Thousand, Eight Hundred And Seventy-Five' in words
        assert words.endswith('Only')
    
    def test_with_paise(self):
        words = amount_in_words(Decimal('7875.50'))
        assert 'Seven Thousand, Eight Hundred And Seventy-Five' in words
        assert 'Fifty' in words