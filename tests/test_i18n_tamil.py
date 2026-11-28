"""Tamil interface for floor staff: language switch and translated production screens."""

import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def production_client(client, db):
    call_command('seed_benchmark')
    client.force_login(User.objects.get(username='production'))
    return client


def test_english_by_default(production_client):
    page = production_client.get('/production/runs/').content.decode()
    assert 'Production Runs' in page
    assert 'தமிழ்' in page  # switch offered


def test_switch_to_tamil_and_back(production_client):
    resp = production_client.post('/i18n/setlang/', {'language': 'ta', 'next': '/production/runs/'})
    assert resp.status_code == 302
    page = production_client.get('/production/runs/').content.decode()
    assert 'உற்பத்தி ஓட்டங்கள்' in page
    assert 'வெளியேறு' in page  # nav translated too
    production_client.post('/i18n/setlang/', {'language': 'en', 'next': '/'})
    assert 'Production Runs' in production_client.get('/production/runs/').content.decode()


def test_complete_form_in_tamil(production_client):
    from apps.masters.models import Bom, Product
    from apps.production import services
    product = Product.objects.get()
    run = services.create_run(product, Bom.objects.get(), User.objects.get(username='production'))
    production_client.post('/i18n/setlang/', {'language': 'ta', 'next': '/'})
    page = production_client.get(f'/production/runs/{run.id}/complete/').content.decode()
    assert 'நல்ல பாக்கெட்டுகள்' in page      # Good packets
    assert 'வீணானது' in page                 # Wastage


def test_every_template_string_has_a_translation():
    sys.path.insert(0, str(ROOT / 'scripts'))
    from compile_messages import parse_po
    import re
    messages = parse_po((ROOT / 'locale/ta/LC_MESSAGES/django.po').read_text(encoding='utf-8'))
    missing = set()
    for tpl in (ROOT / 'templates').rglob('*.html'):
        for msg in re.findall(r'\{% translate "([^"]+)" %\}', tpl.read_text(encoding='utf-8')):
            if msg not in messages:
                missing.add(msg)
    assert not missing


def test_compiled_catalogue_is_current(tmp_path):
    """The committed .mo matches the .po (re-compile after editing the .po)."""
    import shutil
    work = tmp_path / 'locale/ta/LC_MESSAGES'
    work.mkdir(parents=True)
    shutil.copy(ROOT / 'locale/ta/LC_MESSAGES/django.po', work / 'django.po')
    subprocess.run([sys.executable, str(ROOT / 'scripts/compile_messages.py'), str(tmp_path)],
                   check=True, capture_output=True)
    assert (work / 'django.mo').read_bytes() == (ROOT / 'locale/ta/LC_MESSAGES/django.mo').read_bytes()
