"""
Sales services: orders, approval, invoicing, dispatch, credit notes, payments.
All business actions with transaction.atomic() and audit logging.
"""

from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from apps.sales.models import (Order, OrderLine, Invoice, InvoiceLine, CreditNote,
                                Dispatch, DispatchLine, Payment, PaymentAllocation)
from apps.sales.tax import (compute_line_tax, compute_invoice_totals, compute_tax_preview,
                            get_financial_year, is_intra_state)
from apps.core.models import Setting, log_audit
from apps.core.money import q2, q3
from apps.inventory import services as inv_services


# One exception type for "stock would go negative", whether the check fails
# in the dispatch pre-check here or deep in the ledger (FEFO / batch level).
InsufficientStockError = inv_services.InsufficientStockError


class OrderAlreadyExistsError(Exception):
    """Raised when client_uuid already exists."""
    pass


@transaction.atomic
def create_order(customer, salesman, date, lines: list, client_uuid=None, user=None) -> Order:
    """
    Create an order (idempotent by client_uuid).
    lines: list of dicts {product, uom, qty, price}
    Returns (order, created_flag)
    """
    if client_uuid:
        existing = Order.objects.filter(client_uuid=client_uuid).first()
        if existing:
            raise OrderAlreadyExistsError(f"Order with client_uuid {client_uuid} already exists: {existing.order_no}")
    
    kwargs = dict(
        customer=customer,
        salesman=salesman,
        date=date,
    )
    if client_uuid:
        kwargs['client_uuid'] = client_uuid
    order = Order.objects.create(**kwargs)
    
    # Server-side pricing: the client-supplied price is ignored; the price
    # always comes from the active CustomerPrice override or default_price.
    from apps.masters.pricing import get_price
    
    for line_data in lines:
        price = get_price(customer, line_data['product'], date)
        OrderLine.objects.create(
            order=order,
            product=line_data['product'],
            uom=line_data.get('uom', 'PACKET'),
            qty=q3(line_data['qty']),
            price=q2(price),
        )
    
    log_audit(user or salesman, 'Order', order.id, 'CREATE', after={
        'order_no': order.order_no,
        'customer': customer.name,
        'salesman': salesman.username,
        'lines': len(lines),
        'client_uuid': str(client_uuid) if client_uuid else None,
    })
    
    return order


@transaction.atomic
def update_order_lines(order: Order, user, edits: dict) -> Order:
    """
    Admin edit of line quantities/prices before approval.
    edits = {line_id: {'qty': Decimal, 'price': Decimal}}
    Allowed only in SUBMITTED or ON_HOLD. qty == 0 removes the line;
    removing all lines is refused.
    """
    if order.status not in [Order.Status.SUBMITTED, Order.Status.ON_HOLD]:
        raise ValueError(f"Order {order.order_no} cannot be edited from status {order.status}")
    
    before = {
        str(line.id): {'qty': str(line.qty), 'price': str(line.price)}
        for line in order.lines.all()
    }
    lines_by_id = {str(line.id): line for line in order.lines.all()}
    
    remove_ids = set()
    for raw_line_id, values in edits.items():
        line = lines_by_id.get(str(raw_line_id))
        if line is None:
            raise ValueError(f"Line {raw_line_id} is not part of this order")
        if 'qty' in values:
            qty = q3(values['qty'])
            if qty <= 0:
                remove_ids.add(str(line.id))
                continue
            line.qty = qty
        if 'price' in values:
            line.price = q2(values['price'])
        line.save()
    
    if remove_ids:
        if len(remove_ids) >= order.lines.count():
            raise ValueError('Cannot remove all lines from an order')
        order.lines.filter(id__in=[int(i) for i in remove_ids]).delete()
    
    if not order.lines.exists():
        raise ValueError('Cannot remove all lines from an order')
    
    after = {
        str(line.id): {'qty': str(line.qty), 'price': str(line.price)}
        for line in order.lines.all()
    }
    log_audit(user, 'Order', order.id, 'UPDATE', before=before, after=after)
    return order


@transaction.atomic
def approve_order(order: Order, user, lines_approval: dict = None) -> Order:
    """
    Approve an order. Sets approved_qty on lines.
    lines_approval: {line_id: approved_qty} - optional; if None, full qty approved.
    """
    if order.status not in [Order.Status.SUBMITTED, Order.Status.ON_HOLD]:
        raise ValueError(f"Order {order.order_no} cannot be approved from status {order.status}")
    
    old_status = order.status
    
    for line in order.lines.all():
        if lines_approval and str(line.id) in lines_approval:
            approved = q3(lines_approval[str(line.id)])
        else:
            approved = line.qty_in_packets
        
        line.approved_qty = approved
        line.save(update_fields=['approved_qty'])
    
    order.status = Order.Status.APPROVED
    order.save(update_fields=['status'])
    
    log_audit(user, 'Order', order.id, 'UPDATE', before={'status': old_status}, after={
        'status': Order.Status.APPROVED,
        'approvals': {str(line.id): str(line.approved_qty) for line in order.lines.all()},
    })
    
    return order


@transaction.atomic
def approve_available_only(order: Order, user) -> Order:
    """
    Approve available quantity only - cuts lines to available, notes shortfall.
    """
    from apps.inventory.selectors import get_available_to_promise
    
    if order.status not in [Order.Status.SUBMITTED, Order.Status.ON_HOLD]:
        raise ValueError(f"Order {order.order_no} cannot be approved from status {order.status}")
    
    shortages = []
    approvals = {}
    
    for line in order.lines.all():
        available = get_available_to_promise(line.product)
        ordered = line.qty_in_packets
        
        if available >= ordered:
            approvals[str(line.id)] = ordered
        else:
            approvals[str(line.id)] = max(available, Decimal('0'))
            shortages.append(f"{line.product.item.name}: ordered {ordered}, available {available}")
    
    if shortages:
        order.shortage_note = '; '.join(shortages)
        order.save(update_fields=['shortage_note'])
    
    approve_order(order, user, approvals)
    
    log_audit(user, 'Order', order.id, 'UPDATE', after={
        'action': 'approve_available_only',
        'shortage_note': order.shortage_note,
    })
    
    return order


@transaction.atomic
def hold_order(order: Order, user, reason: str = '') -> Order:
    """Put order on hold."""
    if order.status not in [Order.Status.SUBMITTED]:
        raise ValueError(f"Order {order.order_no} cannot be put on hold from {order.status}")
    
    order.status = Order.Status.ON_HOLD
    if reason:
        order.shortage_note = reason
    order.save(update_fields=['status', 'shortage_note'])
    
    log_audit(user, 'Order', order.id, 'UPDATE', before={'status': 'SUBMITTED'}, 
              after={'status': 'ON_HOLD', 'reason': reason})
    
    return order


@transaction.atomic
def reject_order(order: Order, user, reason: str = '') -> Order:
    """Reject an order."""
    if order.status in [Order.Status.INVOICED, Order.Status.DISPATCHED, Order.Status.CANCELLED]:
        raise ValueError(f"Order {order.order_no} cannot be rejected from status {order.status}")
    
    old = order.status
    order.status = Order.Status.REJECTED
    if reason:
        order.shortage_note = reason
    order.save(update_fields=['status', 'shortage_note'])
    
    log_audit(user, 'Order', order.id, 'UPDATE', before={'status': old},
              after={'status': 'REJECTED', 'reason': reason})
    
    return order


@transaction.atomic
def cancel_order(order: Order, user, reason: str = '') -> Order:
    """Cancel an order."""
    if order.status in [Order.Status.INVOICED, Order.Status.DISPATCHED]:
        raise ValueError(f"Order {order.order_no} cannot be cancelled after invoicing")
    
    old = order.status
    order.status = Order.Status.CANCELLED
    if reason:
        order.shortage_note = reason
    order.save(update_fields=['status', 'shortage_note'])
    
    log_audit(user, 'Order', order.id, 'CANCEL', before={'status': old},
              after={'status': 'CANCELLED', 'reason': reason})
    
    return order


@transaction.atomic
def create_invoice(order: Order, user, date=None) -> Invoice:
    """
    Create GST invoice from an approved order.
    Does NOT move stock - dispatch does.
    """
    if order.status != Order.Status.APPROVED:
        raise ValueError(f"Order {order.order_no} must be APPROVED to invoice (current: {order.status})")
    
    if date is None:
        date = timezone.now().date()
    
    setting = Setting.get_solo()
    intra = is_intra_state(setting.seller_state_code, order.customer.state_code)
    fy = get_financial_year(date)
    
    from apps.core.models import DocSequence
    invoice = Invoice.objects.create(
        order=order,
        customer=order.customer,
        date=date,
        place_of_supply=order.customer.state_code,
        financial_year=fy,
        number=DocSequence.next_number(DocSequence.Kind.INVOICE, date),
        created_by=user,
    )
    
    lines_tax = []
    for line in order.lines.all():
        qty = line.approved_qty
        if qty <= 0:
            continue
        
        tax = compute_line_tax(qty * line.price, line.product.gst_rate, intra)
        lines_tax.append(tax)
        
        InvoiceLine.objects.create(
            invoice=invoice,
            product=line.product,
            hsn=line.product.hsn,
            qty=qty,
            rate=line.price,
            taxable=tax['taxable'],
            gst_rate=tax['gst_rate'],
            cgst=tax['cgst'],
            sgst=tax['sgst'],
            igst=tax['igst'],
        )
    
    if not lines_tax:
        raise ValueError('Nothing approved to invoice')
    
    totals = compute_invoice_totals(lines_tax)
    invoice.taxable = totals['taxable']
    invoice.cgst = totals['cgst']
    invoice.sgst = totals['sgst']
    invoice.igst = totals['igst']
    invoice.total = totals['total']
    invoice.save()
    
    # Update order status
    order.status = Order.Status.INVOICED
    order.save(update_fields=['status'])
    
    log_audit(user, 'Invoice', invoice.id, 'CREATE', after={
        'number': invoice.number,
        'order': order.order_no,
        'customer': order.customer.name,
        'total': str(invoice.total),
    })
    
    return invoice


@transaction.atomic
def create_dispatch(invoice: Invoice, user, date=None, vehicle_no: str = '') -> Dispatch:
    """
    Create dispatch against an invoice. Moves stock (FG at WAC).
    Blocked if it would make stock negative, and an invoice can be
    dispatched only once.
    """
    if invoice.status != Invoice.Status.POSTED:
        raise ValueError(f"Invoice {invoice.number} is not POSTED")
    
    if date is None:
        date = timezone.now().date()
    
    # Lock the invoice row and re-check: no double dispatch
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.dispatches.exists():
        raise ValueError(f"Invoice {invoice.number} is already dispatched")
    
    # Check stock availability first
    from apps.inventory.selectors import get_sellable_balance
    for line in invoice.lines.all():
        # Expired batches are not sellable (FEFO picks unexpired stock only)
        balance = get_sellable_balance(line.product.item, as_of_date=date)
        if line.qty > balance:
            raise InsufficientStockError(
                f"Insufficient stock for {line.product.item.code}: {balance} available, {line.qty} needed"
            )
    
    dispatch = Dispatch.objects.create(
        invoice=invoice,
        date=date,
        vehicle_no=vehicle_no,
        created_by=user,
    )
    
    for line in invoice.lines.all():
        dispatch_line = DispatchLine.objects.create(
            dispatch=dispatch,
            product=line.product,
            qty=line.qty,
        )
        # Post stock movement (may raise InsufficientStockError which rolls back)
        inv_services.post_sale_dispatch(dispatch_line, user, date)
    
    # Update order status
    invoice.order.status = Order.Status.DISPATCHED
    invoice.order.save(update_fields=['status'])
    
    log_audit(user, 'Dispatch', dispatch.id, 'CREATE', after={
        'number': dispatch.number,
        'invoice': invoice.number,
        'vehicle_no': vehicle_no,
    })
    
    return dispatch


@transaction.atomic
def cancel_invoice_with_credit_note(invoice: Invoice, user, reason: str, 
                                     return_stock: bool = False, date=None) -> CreditNote:
    """
    Cancel a posted invoice by creating a credit note (never delete).
    Optionally returns goods to FG stock.
    """
    if invoice.status != Invoice.Status.POSTED:
        raise ValueError(f"Invoice {invoice.number} is not POSTED")
    
    if date is None:
        date = timezone.now().date()
    
    setting = Setting.get_solo()
    intra = is_intra_state(setting.seller_state_code, invoice.customer.state_code)
    
    # Compute credit note totals (mirror invoice)
    lines_tax = []
    for line in invoice.lines.all():
        tax = compute_line_tax(line.taxable, line.gst_rate, intra)
        lines_tax.append(tax)
    
    totals = compute_invoice_totals(lines_tax)
    
    from apps.core.models import DocSequence
    credit_note = CreditNote.objects.create(
        invoice=invoice,
        date=date,
        reason=reason,
        number=DocSequence.next_number(DocSequence.Kind.CREDIT_NOTE, date),
        taxable=totals['taxable'],
        cgst=totals['cgst'],
        sgst=totals['sgst'],
        igst=totals['igst'],
        total=totals['total'],
        return_stock=return_stock,
        qty_returned=sum((line.qty for line in invoice.lines.all()), Decimal('0')) if return_stock else Decimal('0'),
        created_by=user,
    )
    
    # Return stock if requested
    if return_stock:
        inv_services.post_sales_return(credit_note, user, date)
    
    invoice.status = Invoice.Status.CANCELLED
    invoice.save(update_fields=['status'])
    
    # A registered e-invoice (IRN) is cancelled along with the invoice
    from apps.integrations.einvoice import cancel_irn
    cancel_irn(invoice, user, reason)
    
    # Release the stock reservation: a cancelled invoice's order no longer
    # counts in available-to-promise.
    old_order_status = invoice.order.status
    invoice.order.status = Order.Status.CANCELLED
    invoice.order.save(update_fields=['status'])
    
    log_audit(user, 'Invoice', invoice.id, 'CANCEL', before={'status': 'POSTED'}, after={
        'status': 'CANCELLED',
        'credit_note': credit_note.number,
        'return_stock': return_stock,
        'reason': reason,
    })
    log_audit(user, 'Order', invoice.order.id, 'UPDATE',
              before={'status': old_order_status},
              after={'status': Order.Status.CANCELLED, 'reason': reason})
    
    return credit_note


@transaction.atomic
def create_payment(customer, date, amount, user, mode: str = Payment.Mode.UPI,
                    reference: str = '', allocations: dict = None) -> Payment:
    """
    Create payment with allocations (default: oldest invoice first).
    allocations: {invoice_id: amount} - if None, auto-allocate oldest first.
    """
    payment = Payment.objects.create(
        customer=customer,
        date=date,
        amount=q2(amount),
        mode=mode,
        reference=reference,
        created_by=user,
    )
    
    remaining = payment.amount
    
    if allocations:
        # Manual allocation
        for invoice_id, alloc_amount in allocations.items():
            alloc_amount = q2(alloc_amount)
            if alloc_amount <= 0:
                continue
            invoice = Invoice.objects.get(id=invoice_id, customer=customer, status=Invoice.Status.POSTED)
            PaymentAllocation.objects.create(
                payment=payment,
                invoice=invoice,
                amount=min(alloc_amount, remaining),
            )
            remaining = q2(remaining - alloc_amount)
    else:
        # Default: oldest first
        open_invoices = customer.invoices.filter(status=Invoice.Status.POSTED).order_by('date', 'id')
        for invoice in open_invoices:
            if remaining <= 0:
                break
            outstanding = invoice.get_outstanding()
            if outstanding <= 0:
                continue
            alloc = min(outstanding, remaining)
            PaymentAllocation.objects.create(
                payment=payment,
                invoice=invoice,
                amount=alloc,
            )
            remaining = q2(remaining - alloc)
    
    log_audit(user, 'Payment', payment.id, 'CREATE', after={
        'number': payment.number,
        'customer': customer.name,
        'amount': str(payment.amount),
        'allocations': list(payment.allocations.values_list('invoice__number', 'amount')),
    })
    
    return payment


def get_customer_outstanding(customer) -> Decimal:
    """Total outstanding for a customer."""
    invoices = customer.invoices.filter(status=Invoice.Status.POSTED)
    total = Decimal('0')
    for invoice in invoices:
        total += invoice.get_outstanding()
    return q2(total)


def get_customer_credit(customer) -> Decimal:
    """Unallocated credit held for a customer (e.g. from cancelled invoices)."""
    total = Decimal('0')
    for payment in customer.payments.all():
        total += payment.get_unallocated()
    return q2(total)


@transaction.atomic
def apply_credit(customer, user) -> Decimal:
    """Allocate unallocated customer credit to open invoices, oldest first."""
    open_invoices = customer.invoices.filter(
        status=Invoice.Status.POSTED,
    ).order_by('date', 'id')
    applied_total = Decimal('0')
    
    for payment in customer.payments.all():
        credit = payment.get_unallocated()
        if credit <= 0:
            continue
        for invoice in open_invoices:
            if credit <= 0:
                break
            outstanding = invoice.get_outstanding()
            if outstanding <= 0:
                continue
            alloc = min(outstanding, credit)
            PaymentAllocation.objects.create(
                payment=payment, invoice=invoice, amount=q2(alloc),
            )
            credit = q2(credit - alloc)
            applied_total += alloc
    
    if applied_total > 0:
        log_audit(user, 'Payment', 'credit', 'UPDATE', after={
            'customer': customer.name,
            'applied': str(q2(applied_total)),
        })
    
    return q2(applied_total)


def get_customer_ageing(customer) -> dict:
    """Ageing buckets for a customer."""
    buckets = {'0-30': Decimal('0'), '31-60': Decimal('0'), '61-90': Decimal('0'), '90+': Decimal('0')}
    invoices = customer.invoices.filter(status=Invoice.Status.POSTED)
    for invoice in invoices:
        outstanding = invoice.get_outstanding()
        if outstanding > 0:
            buckets[invoice.get_ageing_bucket()] += outstanding
    return {k: q2(v) for k, v in buckets.items()}