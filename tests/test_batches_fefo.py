"""
Batch & expiry tracking with first-expiry-first-out (FEFO) dispatch.

- every completed run of a batch-tracked product creates an FG batch
  (batch no = run code, expiry = run date + shelf life)
- dispatch picks untracked opening stock first, then batches by expiry
- expired batches are never dispatched and do not count as available
- a credit-note return puts goods back into the batches they left from
- ledger values split across batches add up exactly to qty x WAC
"""

import datetime
from decimal import Decimal

import pytest

from apps.inventory import services as inv_services
from apps.inventory.models import Batch, StockMovement
from apps.inventory.selectors import (
    get_available_to_promise, get_batch_balances, get_batch_stock_report,
    get_sellable_balance, get_stock_balance, get_stock_value,
)
from apps.production import services as production_services
from apps.sales import services as sales_services
from apps.sales.services import InsufficientStockError


def _run(data, date, good, issue_flour='40'):
    run = production_services.create_run(
        product=data['product'], bom=data['bom'], user=data['users']['production'],
        date=date, batches=Decimal('1'),
    )
    items = data['items']
    actual = {
        items['RM-FLOUR'].id: Decimal(issue_flour),
        items['RM-OIL'].id: Decimal('10'),
        items['RM-SPICE'].id: Decimal('1.2'),
        items['PK-POUCH'].id: Decimal(good),
        items['PK-CARTON'].id: Decimal('5'),
    }
    return production_services.complete_run(
        run, data['users']['production'], good_output=Decimal(good),
        rejected_output=Decimal('0'), actual_qty_by_item=actual,
    )


def _sell(data, date, qty, customer='retailer'):
    order = sales_services.create_order(
        customer=data['customers'][customer], salesman=data['users']['salesman_a'],
        date=date, lines=[{'product': data['product'], 'uom': 'PACKET', 'qty': Decimal(qty)}],
        user=data['users']['salesman_a'],
    )
    sales_services.approve_order(order, data['users']['admin'])
    invoice = sales_services.create_invoice(order, data['users']['admin'], date=date)
    return invoice


@pytest.fixture
def tracked(seeded):
    fg = seeded['items']['FG-MURUKKU']
    fg.track_batch = True
    fg.save()
    seeded['product'].shelf_life_days = 45
    seeded['product'].save()
    return seeded


class TestRunCreatesBatch:
    def test_batch_created_with_expiry(self, tracked, benchmark_date):
        run = _run(tracked, benchmark_date, '100')
        batch = Batch.objects.get(item=tracked['items']['FG-MURUKKU'], batch_no=run.code)
        assert batch.mfg_date == benchmark_date
        assert batch.expiry_date == benchmark_date + datetime.timedelta(days=45)
        out = StockMovement.objects.get(movement_type='PRODUCTION_OUTPUT', source_id=str(run.id))
        assert out.batch == batch

    def test_untracked_item_gets_no_batch(self, seeded, benchmark_date):
        _run(seeded, benchmark_date, '100')
        assert Batch.objects.count() == 0


class TestFefoDispatch:
    def test_opening_then_earliest_expiry_first(self, tracked, benchmark_date):
        d = benchmark_date
        run1 = _run(tracked, d, '100')
        run2 = _run(tracked, d + datetime.timedelta(days=1), '100')
        fg = tracked['items']['FG-MURUKKU']
        # 50 opening (no batch) + 100 + 100 = 250; sell 120
        invoice = _sell(tracked, d + datetime.timedelta(days=2), '120')
        dispatch = sales_services.create_dispatch(
            invoice, tracked['users']['admin'], date=d + datetime.timedelta(days=2))

        mvs = StockMovement.objects.filter(source_type='dispatch', source_id=str(dispatch.id))
        picked = {(m.batch.batch_no if m.batch else None): -m.qty for m in mvs}
        assert picked == {None: Decimal('50'), run1.code: Decimal('70')}
        balances = {(b['batch'].batch_no if b['batch'] else None): b['qty']
                    for b in get_batch_balances(fg)}
        assert balances == {run1.code: Decimal('30'), run2.code: Decimal('100')}
        assert get_stock_balance(fg) == Decimal('130')

    def test_split_values_sum_exactly_to_qty_times_wac(self, tracked, benchmark_date):
        _run(tracked, benchmark_date, '100')
        fg = tracked['items']['FG-MURUKKU']
        wac = fg.get_current_wac()
        invoice = _sell(tracked, benchmark_date, '77')
        dispatch = sales_services.create_dispatch(invoice, tracked['users']['admin'],
                                                  date=benchmark_date)
        mvs = StockMovement.objects.filter(source_type='dispatch', source_id=str(dispatch.id))
        assert mvs.count() == 2
        total = sum((m.value for m in mvs), Decimal('0'))
        assert total == -inv_services.multiply_qty_rate(Decimal('77'), wac)

    def test_expired_batch_not_dispatched(self, tracked, benchmark_date):
        d = benchmark_date
        _run(tracked, d, '100')
        late = d + datetime.timedelta(days=60)   # batch expired after 45 days
        fg = tracked['items']['FG-MURUKKU']
        assert get_stock_balance(fg, as_of_date=late) == Decimal('150')
        assert get_sellable_balance(fg, as_of_date=late) == Decimal('50')
        invoice = _sell(tracked, d, '50')
        invoice2 = _sell(tracked, d, '60')
        # 50 opening packets are still sellable ...
        sales_services.create_dispatch(invoice, tracked['users']['admin'], date=late)
        # ... but nothing more: the only batch left is expired
        with pytest.raises(InsufficientStockError):
            sales_services.create_dispatch(invoice2, tracked['users']['admin'], date=late)
        assert get_stock_balance(fg) == Decimal('100')

    def test_allocate_fefo_raises_when_short(self, tracked, benchmark_date):
        fg = tracked['items']['FG-MURUKKU']
        with pytest.raises(InsufficientStockError):
            inv_services.allocate_fefo(fg, Decimal('51'), benchmark_date)

    def test_batch_cannot_be_overdrawn(self, tracked, benchmark_date):
        run = _run(tracked, benchmark_date, '10')
        fg = tracked['items']['FG-MURUKKU']
        batch = Batch.objects.get(batch_no=run.code)
        with pytest.raises(InsufficientStockError):
            inv_services.post_adjustment(fg, Decimal('-11'), tracked['users']['admin'],
                                         date=benchmark_date, reason='test', batch=batch)


class TestReturnsAndReports:
    def test_credit_note_returns_into_same_batches(self, tracked, benchmark_date):
        run = _run(tracked, benchmark_date, '100')
        fg = tracked['items']['FG-MURUKKU']
        invoice = _sell(tracked, benchmark_date, '80')
        sales_services.create_dispatch(invoice, tracked['users']['admin'], date=benchmark_date)
        value_before_return = get_stock_value(fg)
        sales_services.cancel_invoice_with_credit_note(
            invoice, tracked['users']['admin'], reason='damaged in transit',
            return_stock=True, date=benchmark_date)
        balances = {(b['batch'].batch_no if b['batch'] else None): b['qty']
                    for b in get_batch_balances(fg)}
        assert balances == {None: Decimal('50'), run.code: Decimal('100')}
        assert get_stock_value(fg) > value_before_return

    def test_batch_report_statuses(self, tracked, benchmark_date):
        _run(tracked, benchmark_date, '100')
        on = benchmark_date + datetime.timedelta(days=40)  # 5 days left
        rows = get_batch_stock_report(as_of_date=on)
        statuses = {r['status'] for r in rows}
        assert statuses == {'NO BATCH', 'NEAR EXPIRY'}
        rows = get_batch_stock_report(as_of_date=benchmark_date + datetime.timedelta(days=50))
        assert 'EXPIRED' in {r['status'] for r in rows}

    def test_atp_excludes_expired(self, tracked, benchmark_date):
        _run(tracked, benchmark_date, '100')
        assert get_available_to_promise(tracked['product']) == Decimal('150')


class TestSplitValue:
    def test_remainder_on_last_part(self):
        parts = inv_services.split_value(Decimal('100.00'), [Decimal('1'), Decimal('1'), Decimal('1')])
        assert parts == [Decimal('33.33'), Decimal('33.33'), Decimal('33.34')]
        assert sum(parts) == Decimal('100.00')
