"""
Regressions found by crawling every page/form per role and walking the
order -> invoice -> dispatch -> payment and production flows over HTTP.
"""

import re
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.production import services as production_services
from apps.production.models import ProductionRun
from apps.inventory.selectors import get_stock_balance


def _run(seeded, benchmark_date):
    run = production_services.create_run(
        product=seeded['product'], bom=seeded['bom'], user=seeded['users']['production'],
        date=benchmark_date, batches=Decimal('1'),
    )
    run.status = ProductionRun.Status.IN_PROGRESS
    run.save(update_fields=['status'])
    return run


def _internal_links(html):
    return set(re.findall(r'href="(/(?!static|accounts/logout)[^"#?]*)', html))


class TestNoDeadLinks:
    @pytest.mark.parametrize('page', ['dashboard:home', 'costing:run_costs'])
    def test_accountant_pages_only_link_to_allowed_pages(self, client, seeded, benchmark_date, page):
        run = _run(seeded, benchmark_date)
        production_services.complete_run(
            run, seeded['users']['production'], good_output=Decimal('150'),  # low yield -> flagged
            rejected_output=Decimal('0'),
            actual_qty_by_item={l.item_id: l.planned_qty for l in run.lines.all()},
        )
        from apps.sales import services as sales_services
        sales_services.create_order(
            customer=seeded['customers']['retailer'], salesman=seeded['users']['salesman_a'],
            date=benchmark_date, user=seeded['users']['salesman_a'],
            lines=[{'product': seeded['product'], 'uom': 'PACKET', 'qty': Decimal('5'), 'price': Decimal('50')}],
        )
        client.force_login(seeded['users']['accountant'])
        resp = client.get(reverse(page))
        assert resp.status_code == 200
        for link in _internal_links(resp.content.decode()):
            assert client.get(link).status_code != 403, f'{page} links to forbidden {link}'

    def test_admin_plan_page_has_no_forbidden_purchase_button(self, client, seeded):
        client.force_login(seeded['users']['admin'])
        resp = client.get(reverse('production:plan'))
        assert reverse('production:purchase_entry') not in resp.content.decode()


class TestProductionForms:
    def test_stock_page_adjustment_works_for_production(self, client, seeded):
        flour = seeded['items']['RM-FLOUR']
        before = get_stock_balance(flour)
        client.force_login(seeded['users']['production'])
        page = client.get(reverse('production:stock')).content.decode()
        assert reverse('production:stock_adjustment') in page
        resp = client.post(reverse('production:stock_adjustment'),
                           {'item_id': flour.id, 'qty': '-1', 'reason': 'spillage'})
        assert resp.status_code == 302
        assert get_stock_balance(flour) == before - 1

    def test_bad_adjustment_qty_is_a_message_not_a_500(self, client, seeded):
        client.force_login(seeded['users']['production'])
        resp = client.post(reverse('production:stock_adjustment'),
                           {'item_id': seeded['items']['RM-FLOUR'].id, 'qty': 'abc', 'reason': 'x'})
        assert resp.status_code == 302

    def test_issue_with_blank_actuals_does_not_crash(self, client, seeded, benchmark_date):
        run = _run(seeded, benchmark_date)
        client.force_login(seeded['users']['production'])
        data = {f'actual_{l.item_id}': '' for l in run.lines.all()}
        resp = client.post(reverse('production:issue_materials', args=[run.id]), data)
        assert resp.status_code == 302

    def test_issue_and_complete_forms_prefill_planned_qty(self, client, seeded, benchmark_date):
        run = _run(seeded, benchmark_date)
        client.force_login(seeded['users']['production'])
        line = run.lines.first()
        for url in ['production:issue_form', 'production:complete_form']:
            html = client.get(reverse(url, args=[run.id])).content.decode()
            field = re.search(rf'name="actual_{line.item_id}"[^>]*', html, re.S).group()
            assert f'value="{line.planned_qty}"' in field, url

    def test_complete_with_blank_fields_completes(self, client, seeded, benchmark_date):
        run = _run(seeded, benchmark_date)
        client.force_login(seeded['users']['production'])
        data = {'good_output': '200', 'rejected_output': ''}
        for l in run.lines.all():
            data[f'actual_{l.item_id}'] = str(l.planned_qty)
            data[f'wastage_{l.item_id}'] = ''
        resp = client.post(reverse('production:complete_run', args=[run.id]), data)
        assert resp.status_code == 302
        run.refresh_from_db()
        assert run.status == ProductionRun.Status.COMPLETED

    def test_garbage_numbers_on_edit_are_a_message_not_a_500(self, client, seeded, benchmark_date):
        run = _run(seeded, benchmark_date)
        client.force_login(seeded['users']['production'])
        line = run.lines.first()
        resp = client.post(reverse('production:edit_run_post', args=[run.id]),
                           {f'actual_{line.item_id}': 'x', 'reason': 'r'})
        assert resp.status_code == 302


class TestFieldAndMessages:
    def test_check_in_without_customer_is_a_message_not_a_500(self, client, seeded):
        client.force_login(seeded['users']['salesman_a'])
        resp = client.post(reverse('field:check_in'), {'customer_id': ''})
        assert resp.status_code == 302

    def test_403_does_not_leave_a_stale_error_on_the_next_page(self, client, seeded):
        client.force_login(seeded['users']['salesman_a'])
        assert client.get(reverse('sales:order_inbox')).status_code == 403
        resp = client.get(reverse('sales:my_orders'))
        assert 'permission' not in resp.content.decode().lower()
