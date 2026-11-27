"""
PWA views: manifest, service worker, offline snapshot for salesman.
"""

import json

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET

from apps.core.permissions import Role, user_has_role, get_accessible_customers
from apps.masters.models import Product


@require_GET
def manifest(request):
    manifest = {
        'name': 'OrderAudit',
        'short_name': 'OrderAudit',
        'description': 'Order-to-Audit System',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'theme_color': '#2563eb',
        'background_color': '#ffffff',
        'icons': [
            {
                'src': '/static/icons/icon-192.png',
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'any',
            },
            {
                'src': '/static/icons/icon-512.png',
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'any maskable',
            },
        ],
    }
    return JsonResponse(manifest)


@require_GET
def service_worker(request):
    sw = """\
const CACHE = 'orderaudit-v1';
const SHELL = ['/static/css/app.css', '/static/js/pwa.js'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
  ).then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  // Network-first for HTML, cache-first for static
  if (e.request.mode === 'navigate') {
    e.respondWith(
      fetch(e.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      }).catch(() => caches.match(e.request).then((r) => r || caches.match('/')))
    );
  } else {
    e.respondWith(
      caches.match(e.request).then((cached) => cached || fetch(e.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      }))
    );
  }
});
"""
    response = HttpResponse(sw, content_type='application/javascript')
    # Let the worker registered from /pwa/sw.js control the whole origin
    response['Service-Worker-Allowed'] = '/'
    return response


@login_required
@require_GET
def offline_snapshot(request):
    """
    JSON snapshot of the salesman's customers, products and prices for
    offline order capture. Prices are per customer (server remains
    authoritative at order creation).
    """
    from apps.masters.pricing import get_customer_price_map
    
    customers = list(get_accessible_customers(request.user))
    products = list(Product.objects.filter(is_active=True).select_related('item'))
    
    prices = {}
    for customer in customers:
        pmap = get_customer_price_map(customer, products)
        prices[str(customer.id)] = {str(p.id): str(pmap[p.id]) for p in products}
    
    return JsonResponse({
        'customers': [{'id': c.id, 'name': c.name} for c in customers],
        'products': [
            {'id': p.id, 'name': p.item.name, 'price': str(p.default_price),
             'packs_per_carton': p.packs_per_carton}
            for p in products
        ],
        'prices': prices,
    })