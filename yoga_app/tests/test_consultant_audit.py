"""Tests for consultant bio auditing and empty-bio rendering."""
import io
import json
from pathlib import Path

import pytest
from django.core.management import call_command
from django.urls import reverse

from yoga_app.models import Consultant


@pytest.mark.view
class TestConsultantWithoutBio:
    """A cleared bio must not break the pages that render it."""

    def test_pages_render_when_bio_is_empty(self, client):
        consultant = Consultant.objects.create(
            name='No Bio Consultant',
            specialty='Yoga Therapy',
            bio='',
            is_available=True,
        )
        for url_name in ('consultant_list', 'booking'):
            assert client.get(reverse(url_name)).status_code == 200
        response = client.get(reverse('consultant_detail', args=[consultant.pk]))
        assert response.status_code == 200


@pytest.mark.model
class TestAuditConsultantsCommand:
    def _make_pair(self):
        good = Consultant.objects.create(
            name='Dr Nibin Akshai',
            specialty='Ayurveda',
            bio='<p>Name: Dr. Nibin Akshai</p><p>Profession: Ayurvedic Physician</p>',
        )
        bad = Consultant.objects.create(
            name='Abayomi',
            specialty='Yoga Therapy',
            bio='<p>Name: Dr. Anjali Sharma</p><p>Profession: Ayurvedic Physician</p>',
        )
        return good, bad

    def test_reports_mismatch_without_changing_data(self):
        good, bad = self._make_pair()
        out = io.StringIO()
        call_command('audit_consultants', stdout=out)
        assert 'Dr. Anjali Sharma' in out.getvalue()
        bad.refresh_from_db()
        good.refresh_from_db()
        assert bad.bio != ''
        assert 'Dr. Nibin Akshai' in good.bio

    def test_clear_mismatched_writes_backup_and_keeps_matching_bios(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        good, bad = self._make_pair()

        out = io.StringIO()
        call_command('audit_consultants', '--clear-mismatched', stdout=out)

        bad.refresh_from_db()
        good.refresh_from_db()
        assert bad.bio == ''
        assert 'Dr. Nibin Akshai' in good.bio

        backups = list(Path(tmp_path).glob('consultant_bio_backup_*.json'))
        assert len(backups) == 1
        payload = json.loads(backups[0].read_text(encoding='utf-8'))
        assert payload[0]['name'] == 'Abayomi'
        assert 'Dr. Anjali Sharma' in payload[0]['bio']

    def test_no_mismatches_reports_success(self):
        Consultant.objects.create(
            name='Dr Nibin Akshai',
            specialty='Ayurveda',
            bio='<p>Name: Dr. Nibin Akshai</p>',
        )
        out = io.StringIO()
        call_command('audit_consultants', stdout=out)
        assert 'All consultant bios match their records' in out.getvalue()
