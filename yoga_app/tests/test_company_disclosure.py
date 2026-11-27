"""Tests for the registered company identity disclosure (CAMA requirement)."""
import pytest
from django.urls import reverse
from django.test import override_settings


@pytest.mark.view
class TestCompanyDisclosure:
    def test_footer_shows_registered_name_and_bn(self, client):
        response = client.get(reverse('home'))
        content = response.content.decode()
        assert 'YOGA KAILAASA SOLUTION ENTERPRISES' in content
        assert 'BN 9982519' in content
        assert 'Privacy Policy' in content
        assert 'Terms of Service' in content

    def test_privacy_policy_shows_company_details(self, client):
        response = client.get(reverse('privacy_policy'))
        content = response.content.decode()
        assert 'YOGA KAILAASA SOLUTION ENTERPRISES' in content
        assert 'BN 9982519' in content

    def test_terms_shows_company_details(self, client):
        response = client.get(reverse('terms_of_service'))
        content = response.content.decode()
        assert 'YOGA KAILAASA SOLUTION ENTERPRISES' in content
        assert '9982519' in content

    @override_settings(COMPANY_ADDRESS='1 Test Street, Lagos', COMPANY_PHONE='+2348000000000')
    def test_optional_details_render_when_configured(self, client):
        content = client.get(reverse('home')).content.decode()
        assert '1 Test Street, Lagos' in content
        assert '+2348000000000' in content

    @override_settings(COMPANY_LEGAL_NAME='', COMPANY_BN_NUMBER='')
    def test_missing_identity_is_omitted_gracefully(self, client):
        response = client.get(reverse('home'))
        assert response.status_code == 200
        assert 'BN ' not in response.content.decode().split('<footer')[1]


@pytest.mark.view
class TestPublicContactChannels:
    """The published contact details must be real, configured values."""

    @override_settings(COMPANY_EMAIL='')
    def test_footer_omits_email_when_unset(self, client):
        footer = client.get(reverse('home')).content.decode().split('<footer', 1)[1]
        assert 'mailto:' not in footer

    @override_settings(COMPANY_EMAIL='hello@example.com')
    def test_footer_uses_configured_email(self, client):
        content = client.get(reverse('home')).content.decode()
        assert 'mailto:hello@example.com' in content

    @pytest.mark.parametrize('url_name', ['contact', 'privacy_policy', 'terms_of_service'])
    def test_no_dead_support_address_anywhere(self, client, url_name):
        content = client.get(reverse(url_name)).content.decode()
        assert 'support@yogakailasa.com' not in content

    @override_settings(COMPANY_EMAIL='')
    @pytest.mark.parametrize('url_name', ['contact', 'privacy_policy', 'terms_of_service'])
    def test_policy_pages_render_without_email(self, client, url_name):
        response = client.get(reverse(url_name))
        assert response.status_code == 200
        assert 'support@yogakailasa.com' not in response.content.decode()

    def test_contact_page_has_no_placeholder_details(self, client):
        content = client.get(reverse('contact')).content.decode()
        assert 'tel:+11234567890' not in content
        assert 'Serenity Path' not in content
        assert 'Rishikesh' not in content


@pytest.mark.view
class TestEmailContactDetails:
    @override_settings(COMPANY_EMAIL='hello@example.com')
    def test_booking_confirmation_uses_configured_email(self):
        from django.template.loader import render_to_string

        from yoga_app.context_processors import get_company_identity

        html = render_to_string(
            'yoga_app/emails/booking_confirmation.html',
            {
                'company': get_company_identity(),
                'full_name': 'Test User',
                'booking_id': 1,
                'preferred_date': 'Monday, May 01, 2026',
                'preferred_time': 'Morning (8am-12pm)',
                'message': '',
            },
        )
        assert 'mailto:hello@example.com' in html
        assert 'support@yogakailasa.com' not in html

    @override_settings(COMPANY_EMAIL='')
    def test_booking_confirmation_omits_email_when_unset(self):
        from django.template.loader import render_to_string

        from yoga_app.context_processors import get_company_identity

        html = render_to_string(
            'yoga_app/emails/booking_confirmation.html',
            {
                'company': get_company_identity(),
                'full_name': 'Test User',
                'booking_id': 1,
                'preferred_date': 'Monday, May 01, 2026',
                'preferred_time': 'Morning (8am-12pm)',
                'message': '',
            },
        )
        assert 'mailto:' not in html
        assert 'support@yogakailasa.com' not in html
