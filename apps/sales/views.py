"""
Sales views: salesman order entry (mobile), admin inbox/approval,
invoices, dispatch, payments, credit notes.
"""

import decimal
import json
import urllib.parse
import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import (HttpResponse, HttpResponseForbidden, HttpResponseGone,
                         Http404, JsonResponse)
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import (Role, user_has_role, user_has_any_role, role_required,
                                   get_accessible_customers)
from apps.masters.models import Customer, Product
from apps.sales.models import Order, OrderLine, Invoice, CreditNote, Payment
from apps.sales import services as sales_services
from apps.sales.tax import compute_order_tax_preview
from apps.inventory.selectors import get_stock_balance, get_available_to_promise
from apps.integrations.einvoice import eway_bill_required
from apps.integrations.models import EInvoice


# ---------- Salesman mobile screens ----------

@login_required
def my_orders(request):
    """Salesman's own orders with colour-coded status."""
    orders = Order.objects.filter(salesman=request.user).prefetch_related('lines__product__item')
    return render(request, 'sales/my_orders.html', {'orders': orders})


@login_required
def new_order(request):
    """Mobile order entry: pick customer, products with steppers."""
    customers = get_accessible_customers(request.user)
    products = Product.objects.filter(is_active=True).select_related('item')
    return render(request, 'sales/new_order.html', {
        'customers': customers,
        'products': products,
        'preselect_customer': request.GET.get('customer', ''),  # from a visit check-in
    })


@login_required
@require_POST
def submit_order(request):
    """Submit an order (idempotent via client_uuid)."""
    customer_id = request.POST.get('customer_id')
    lines_json = request.POST.get('lines')
    
    try:
        customer = Customer.objects.get(id=customer_id)
        if not user_has_any_role(request.user, [Role.SALESMAN, Role.ADMIN, Role.OWNER]):
            return HttpResponseForbidden('Permission denied')
        if user_has_role(request.user, Role.SALESMAN) and customer.assigned_salesman != request.user:
            return HttpResponseForbidden('Permission denied')
        
        lines_data = json.loads(lines_json or '[]')
        lines = []
        for line_data in lines_data:
            product = Product.objects.get(id=line_data['product_id'])
            qty = Decimal(str(line_data['qty']))
            if qty <= 0:
                continue
            lines.append({
                'product': product,
                'uom': line_data.get('uom', 'PACKET'),
                'qty': qty,
                'price': Decimal(str(line_data.get('price', product.default_price))),
            })
        
        if not lines:
            messages.error(request, 'Order has no items.')
            return redirect('sales:new_order')
        
        client_uuid = uuid.UUID(request.POST.get('client_uuid')) if request.POST.get('client_uuid') else None
        
        try:
            order = sales_services.create_order(
                customer=customer, salesman=request.user,
                date=timezone.now().date(), lines=lines,
                client_uuid=client_uuid, user=request.user,
            )
        except sales_services.OrderAlreadyExistsError:
            existing = Order.objects.get(client_uuid=client_uuid)
            messages.info(request, f'Order {existing.order_no} was already submitted.')
            return _after_submit_redirect(request, existing)
        
        messages.success(request, f'Order {order.order_no} submitted.')
        return _after_submit_redirect(request, order)
    except (Customer.DoesNotExist, Product.DoesNotExist, ValueError, json.JSONDecodeError) as e:
        messages.error(request, f'Invalid order data: {e}')
        return redirect('sales:new_order')


@login_required
def customer_sales(request):
    """Customer-wise sales for the month (salesman view)."""
    customers = get_accessible_customers(request.user)
    month_start = timezone.now().date().replace(day=1)
    data = []
    for customer in customers:
        invoices = customer.invoices.filter(date__gte=month_start, status=Invoice.Status.POSTED)
        total = sum((inv.total for inv in invoices), Decimal('0'))
        qty = sum((line.qty for inv in invoices for line in inv.lines.all()), Decimal('0'))
        data.append({'customer': customer, 'total': total, 'qty': qty, 'invoices': invoices.count()})
    return render(request, 'sales/customer_sales.html', {'data': data})


# ---------- Admin screens ----------

@role_required(Role.ADMIN, Role.OWNER)
def order_inbox(request):
    """Admin order inbox with filters."""
    status = request.GET.get('status', '')
    orders = Order.objects.select_related('customer', 'salesman').prefetch_related('lines__product__item')
    if status:
        orders = orders.filter(status=status)
    return render(request, 'sales/order_inbox.html', {
        'orders': orders,
        'status': status,
        'statuses': Order.Status.choices,
    })


@role_required(Role.ADMIN, Role.OWNER)
def order_detail(request, pk):
    """Order detail with stock check and approve actions."""
    order = get_object_or_404(Order, pk=pk)
    lines_with_stock = []
    for line in order.lines.all():
        on_hand = get_stock_balance(line.product.item)
        reserved = get_reserved_qty(line.product)
        available = get_available_to_promise(line.product)
        shortage = line.qty_in_packets - available
        lines_with_stock.append({
            'line': line,
            'on_hand': on_hand,
            'reserved': reserved,
            'available': available,
            'shortage': shortage if shortage > 0 else Decimal('0'),
        })
    
    preview = compute_order_tax_preview(order)
    
    return render(request, 'sales/order_detail.html', {
        'order': order,
        'lines': lines_with_stock,
        'preview': preview,
    })


def get_reserved_qty(product) -> Decimal:
    """Quantity reserved on approved/invoiced undispatched orders."""
    from django.db.models import Sum
    return OrderLine.objects.filter(
        order__status__in=[Order.Status.APPROVED, Order.Status.INVOICED],
        product=product,
    ).aggregate(total=Sum('approved_qty'))['total'] or Decimal('0')


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def edit_order_lines_view(request, pk):
    """Edit line quantities/prices before approval."""
    from apps.core.money import parse_decimal
    order = get_object_or_404(Order, pk=pk)
    edits = {}
    for key, value in request.POST.items():
        if not value.strip():
            continue
        if key.startswith('line_') and key.endswith('_qty'):
            edits.setdefault(key[5:-4], {})['qty'] = value
        elif key.startswith('line_') and key.endswith('_price'):
            edits.setdefault(key[5:-6], {})['price'] = value
    
    try:
        parsed = {
            lid: {k: parse_decimal(v, k) for k, v in fields.items()}
            for lid, fields in edits.items()
        }
        sales_services.update_order_lines(order, request.user, parsed)
        messages.success(request, f'Order {order.order_no} lines updated.')
    except ValueError as e:
        messages.error(request, f'Could not update order: {e}')
    
    return redirect('sales:order_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def approve_order_view(request, pk):
    order = get_object_or_404(Order, pk=pk)
    action = request.POST.get('action')
    
    try:
        if action == 'approve':
            sales_services.approve_order(order, request.user)
            messages.success(request, f'Order {order.order_no} approved.')
        elif action == 'approve_available':
            sales_services.approve_available_only(order, request.user)
            messages.success(request, f'Order {order.order_no} approved with available quantity.')
        elif action == 'hold':
            sales_services.hold_order(order, request.user, request.POST.get('reason', ''))
            messages.info(request, f'Order {order.order_no} put on hold.')
        elif action == 'reject':
            sales_services.reject_order(order, request.user, request.POST.get('reason', ''))
            messages.warning(request, f'Order {order.order_no} rejected.')
        else:
            messages.error(request, 'Unknown action.')
    except ValueError as e:
        messages.error(request, str(e))
    
    return redirect('sales:order_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER)
def invoice_list(request):
    invoices = Invoice.objects.select_related('customer', 'order').prefetch_related('lines')
    return render(request, 'sales/invoice_list.html', {'invoices': invoices})


@role_required(Role.ADMIN, Role.OWNER)
def create_invoice_view(request, pk):
    """Create invoice from approved order."""
    order = get_object_or_404(Order, pk=pk)
    try:
        invoice = sales_services.create_invoice(order, request.user)
        messages.success(request, f'Invoice {invoice.number} created.')
        return redirect('sales:invoice_list')
    except ValueError as e:
        messages.error(request, str(e))
        return redirect('sales:order_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER)
def invoice_pdf(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        from apps.sales.pdf import generate_invoice_pdf
        pdf_bytes = generate_invoice_pdf(invoice)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="{invoice.number}.pdf"'
        return response
    except Exception as e:
        messages.error(request, f'PDF generation failed: {e}')
        return redirect('sales:invoice_list')


INVOICE_SHARE_MAX_AGE = 7 * 24 * 3600  # public share links expire after 7 days


@role_required(Role.ADMIN, Role.OWNER)
def invoice_detail(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    token = signing.dumps({'invoice': invoice.id}, salt='invoice-share')
    share_url = request.build_absolute_uri(
        reverse('sales:invoice_public_pdf', args=[token])
    )
    
    phone = (invoice.customer.phone or '').strip()
    digits = ''.join(ch for ch in phone if ch.isdigit())
    if len(digits) == 10:
        digits = '91' + digits
    text = f"Invoice {invoice.number} — {invoice.customer.name}: {share_url}"
    if digits:
        whatsapp_url = f"https://wa.me/{digits}?text={urllib.parse.quote(text)}"
    else:
        whatsapp_url = f"https://wa.me/?text={urllib.parse.quote(text)}"
    
    subject = urllib.parse.quote(f"Invoice {invoice.number}")
    body = urllib.parse.quote(f"Dear {invoice.customer.name},\n\nPlease find your invoice: {share_url}\n")
    mailto_url = f"mailto:{invoice.customer.email or ''}?subject={subject}&body={body}"
    
    return render(request, 'sales/invoice_detail.html', {
        'invoice': invoice,
        'share_url': share_url,
        'whatsapp_url': whatsapp_url,
        'mailto_url': mailto_url,
        'einvoice': EInvoice.objects.filter(invoice=invoice).first(),
        'eway_bill_required': eway_bill_required(invoice),
        'batch_picks': _dispatch_batch_picks(invoice),
    })


def _dispatch_batch_picks(invoice):
    """Which FG batches each dispatch drew from (FEFO), for traceability."""
    from apps.inventory.models import StockMovement
    ids = [str(d.id) for d in invoice.dispatches.all()]
    return StockMovement.objects.filter(
        source_type=StockMovement.SourceType.DISPATCH, source_id__in=ids,
    ).select_related('item', 'batch').order_by('id')


def invoice_public_pdf(request, token):
    """
    Public invoice PDF via signed, expiring token. No login required.
    Bad signature -> 404; expired -> 410. Exposes only that invoice.
    """
    try:
        payload = signing.loads(token, salt='invoice-share', max_age=INVOICE_SHARE_MAX_AGE)
        invoice = Invoice.objects.select_related('customer').get(pk=payload['invoice'])
    except signing.SignatureExpired:
        return HttpResponseGone('This share link has expired.')
    except (signing.BadSignature, KeyError, Invoice.DoesNotExist):
        raise Http404('Invalid share link')
    
    from apps.sales.pdf import generate_invoice_pdf
    try:
        pdf_bytes = generate_invoice_pdf(invoice)
    except Exception:
        raise Http404('Invoice PDF unavailable')
    
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{invoice.number}.pdf"'
    return response


@role_required(Role.ADMIN, Role.OWNER)
def dispatch_form(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    if invoice.dispatches.exists():
        messages.error(request, f"Invoice {invoice.number} is already dispatched.")
        return redirect('sales:invoice_detail', pk=pk)
    return render(request, 'sales/dispatch_form.html', {'invoice': invoice})


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def create_dispatch_view(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    vehicle_no = request.POST.get('vehicle_no', '')
    try:
        dispatch = sales_services.create_dispatch(invoice, request.user, vehicle_no=vehicle_no)
        messages.success(request, f'Dispatch {dispatch.number} posted.')
    except sales_services.InsufficientStockError as e:
        messages.error(request, f'Cannot dispatch: {e}')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('sales:invoice_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER)
def payment_entry(request):
    customers = Customer.objects.filter(is_active=True)
    invoices = Invoice.objects.filter(status=Invoice.Status.POSTED).select_related('customer')
    return render(request, 'sales/payment_entry.html', {
        'customers': customers,
        'invoices': invoices,
    })


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def create_payment_view(request):
    from apps.core.money import parse_decimal
    customer_id = request.POST.get('customer_id')
    mode = request.POST.get('mode', Payment.Mode.UPI)
    reference = request.POST.get('reference', '')
    allocations_json = request.POST.get('allocations', '{}')
    
    try:
        customer = Customer.objects.get(id=customer_id)
        amount = parse_decimal(request.POST.get('amount'), 'amount')
        allocations = json.loads(allocations_json)
        payment = sales_services.create_payment(
            customer=customer,
            date=timezone.now().date(),
            amount=amount,
            user=request.user,
            mode=mode,
            reference=reference,
            allocations=allocations or None,
        )
        messages.success(request, f'Payment {payment.number} recorded.')
    except (Customer.DoesNotExist, ValueError, json.JSONDecodeError) as e:
        messages.error(request, str(e))
    
    return redirect('sales:payment_entry')


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def customer_ledger(request):
    customers = Customer.objects.filter(is_active=True)
    data = []
    for customer in customers:
        outstanding = sales_services.get_customer_outstanding(customer)
        ageing = sales_services.get_customer_ageing(customer)
        data.append({
            'customer': customer,
            'outstanding': outstanding,
            'credit': sales_services.get_customer_credit(customer),
            'ageing': ageing,
            'ageing_safe': {
                'd0_30': ageing['0-30'],
                'd31_60': ageing['31-60'],
                'd61_90': ageing['61-90'],
                'd90': ageing['90+'],
            },
            'invoices': customer.invoices.filter(status=Invoice.Status.POSTED).order_by('date'),
        })
    return render(request, 'sales/customer_ledger.html', {'data': data})


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def apply_credit_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    applied = sales_services.apply_credit(customer, request.user)
    messages.success(request, f'₹{applied} credit applied to open invoices for {customer.name}.')
    return redirect('sales:customer_ledger')


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def cancel_invoice_view(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    reason = request.POST.get('reason', '')
    return_stock = request.POST.get('return_stock') == 'on'
    
    try:
        credit_note = sales_services.cancel_invoice_with_credit_note(
            invoice, request.user, reason, return_stock=return_stock,
        )
        messages.success(request, f'Credit note {credit_note.number} created; invoice cancelled.')
    except ValueError as e:
        messages.error(request, str(e))
    
    return redirect('sales:invoice_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def credit_note_list(request):
    credit_notes = CreditNote.objects.select_related('invoice__customer')
    return render(request, 'sales/credit_note_list.html', {'credit_notes': credit_notes})


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def audit_log_list(request):
    from apps.core.models import AuditLog
    logs = AuditLog.objects.select_related('user').order_by('-timestamp')[:200]
    return render(request, 'sales/audit_log.html', {'logs': logs})


def _after_submit_redirect(request, order):
    """Admin/Owner land on the order detail; a salesman (who cannot open it) on My Orders."""
    if user_has_any_role(request.user, [Role.ADMIN, Role.OWNER]):
        return redirect('sales:order_detail', pk=order.id)
    return redirect('sales:my_orders')


# ---------- Offline sync endpoint (PWA) ----------

@login_required
@require_POST
def sync_order(request):
    """Idempotent endpoint for offline outbox sync."""
    if not user_has_any_role(request.user, [Role.SALESMAN, Role.ADMIN, Role.OWNER]):
        return JsonResponse({'ok': False, 'error': 'Permission denied'}, status=403)

    try:
        data = json.loads(request.body)
        client_uuid = uuid.UUID(data['client_uuid'])
        customer = Customer.objects.get(id=data['customer_id'])
    except (KeyError, ValueError, TypeError, Customer.DoesNotExist, json.JSONDecodeError) as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    # A salesman may only sync orders for their own customers
    if user_has_role(request.user, Role.SALESMAN) and customer.assigned_salesman != request.user:
        return JsonResponse({'ok': False, 'error': 'Permission denied'}, status=403)

    # Accept lines as an array (current outbox) or a JSON string (legacy queued items)
    raw_lines = data.get('lines')
    if isinstance(raw_lines, str):
        try:
            raw_lines = json.loads(raw_lines)
        except json.JSONDecodeError as e:
            return JsonResponse({'ok': False, 'error': f'Invalid lines: {e}'}, status=400)

    try:
        lines = []
        for line_data in raw_lines:
            product = Product.objects.get(id=line_data['product_id'])
            lines.append({
                'product': product,
                'uom': line_data.get('uom', 'PACKET'),
                'qty': Decimal(str(line_data['qty'])),
                'price': Decimal(str(line_data['price'])),
            })
    except (TypeError, KeyError, ValueError, AttributeError,
            Product.DoesNotExist, decimal.InvalidOperation) as e:
        return JsonResponse({'ok': False, 'error': f'Invalid lines: {e}'}, status=400)

    try:
        order = sales_services.create_order(
            customer=customer, salesman=request.user,
            date=timezone.now().date(), lines=lines,
            client_uuid=client_uuid, user=request.user,
        )
        return JsonResponse({'ok': True, 'order_no': order.order_no, 'status': order.status})
    except sales_services.OrderAlreadyExistsError:
        existing = Order.objects.get(client_uuid=client_uuid)
        return JsonResponse({'ok': True, 'order_no': existing.order_no,
                             'status': existing.status, 'duplicate': True})