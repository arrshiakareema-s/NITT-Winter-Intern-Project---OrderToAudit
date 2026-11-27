"""Smoke test: exercise key pages as each role via Django test client."""
import os
import sys

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from django.test import Client
from django.contrib.auth.models import User

client = Client()

checks = [
    # (username, url, expected)
    ('salesman_a', '/sales/orders/', 200),
    ('salesman_a', '/sales/orders/new/', 200),
    ('salesman_a', '/sales/customer-sales/', 200),
    ('salesman_a', '/sales/inbox/', 403),
    ('salesman_a', '/reports/', 403),
    ('admin', '/sales/inbox/', 200),
    ('admin', '/sales/invoices/', 200),
    ('admin', '/sales/ledger/', 200),
    ('admin', '/sales/payments/', 200),
    ('admin', '/production/runs/', 200),
    ('admin', '/production/runs/new/', 403),
    ('production', '/production/runs/', 200),
    ('production', '/production/purchases/', 200),
    ('production', '/production/stock/', 200),
    ('production', '/sales/inbox/', 403),
    ('production', '/reports/', 403),
    ('accountant', '/reports/', 200),
    ('accountant', '/reports/sales-register/', 200),
    ('accountant', '/reports/gst-summary/', 200),
    ('accountant', '/sales/payments/', 403),
    ('owner', '/', 302),  # RedirectView to dashboard:home
    ('owner', '/dashboard/', 200),
    ('owner', '/reports/', 200),
    ('owner', '/production/runs/', 200),
    ('owner', '/sales/ledger/', 200),
]

failed = []
for username, url, expected in checks:
    client.logout()
    ok = client.login(username=username, password=username)
    if not ok:
        failed.append((username, url, expected, 'LOGIN FAILED'))
        continue
    resp = client.get(url)
    status = 'OK' if resp.status_code == expected else 'FAIL'
    if resp.status_code != expected:
        failed.append((username, url, expected, resp.status_code))
    print(f"{status:4} {username:12} {url:35} -> {resp.status_code} (expected {expected})")

print()
if failed:
    print(f"{len(failed)} FAILURES:")
    for f in failed:
        print('  ', f)
    sys.exit(1)
print("All smoke checks passed.")
