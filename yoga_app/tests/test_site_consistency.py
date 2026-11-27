"""Site-wide consistency tests: one shared header, one footer, one brand spelling.

Guards the page-upgrade pass: every page must use the shared base.html header
and footer, carry the registered-entity disclosure, and use the registered
trade name spelling ("Kailaasa").
"""
import re

import pytest
from django.urls import reverse

BRAND = "Kailaasa"
LEGAL_NAME = "YOGA KAILAASA SOLUTION ENTERPRISES"
BN_NUMBER = "BN 9982519"

PUBLIC_PAGES = [
    "home", "about", "courses", "poses", "breathing", "mudras", "meditations",
    "chakra_guide", "kriyas", "blog_list", "contact", "booking", "consultant_list",
    "feedback", "privacy_policy", "terms_of_service", "login", "register",
]

DETAIL_PAGES = [
    ("pose_detail", "yoga_pose", "pk"),
    ("breathing_technique_detail", "breathing_technique", "pk"),
    ("course_detail", "course", "pk"),
    ("blog_detail", "blog_post", "slug"),
    ("consultant_detail", "consultant", "pk"),
]


def _assert_shell(html: str, label: str):
    assert html.count('id="base-header"') == 1, f"{label}: expected one shared header"
    assert html.count("<footer") == 1, f"{label}: expected one footer"
    assert html.count("<main") == 1, f"{label}: expected one main landmark"
    assert 'id="mobile-menu-page"' not in html, f"{label}: legacy mobile drawer present"
    assert not re.search(r'<(?:nav|header)[^>]*class="[^"]*fixed[^"]*top-0', html), (
        f"{label}: page-specific fixed nav still rendered"
    )
    assert not re.search(r"\bKailasa\b", html), f"{label}: old brand spelling present"


@pytest.mark.view
class TestPageShellConsistency:
    @pytest.mark.parametrize("url_name", PUBLIC_PAGES)
    def test_public_page_has_single_shell(self, client, url_name):
        response = client.get(reverse(url_name))
        assert response.status_code == 200
        html = response.content.decode()
        _assert_shell(html, url_name)
        assert BRAND in html
        assert LEGAL_NAME in html
        assert BN_NUMBER in html

    @pytest.mark.parametrize("url_name,fixture_name,arg_attr", DETAIL_PAGES)
    def test_detail_page_has_single_shell(self, client, request, url_name, fixture_name, arg_attr):
        obj = request.getfixturevalue(fixture_name)
        response = client.get(reverse(url_name, args=[getattr(obj, arg_attr)]))
        assert response.status_code == 200
        html = response.content.decode()
        _assert_shell(html, url_name)
        assert BN_NUMBER in html

    @pytest.mark.parametrize(
        "url_name",
        ["dashboard", "profile_edit", "all_notifications", "my_blog_posts"],
    )
    def test_authenticated_page_has_single_shell(self, client, user, url_name):
        user.is_active = True
        user.save(update_fields=["is_active"])
        client.force_login(user)
        response = client.get(reverse(url_name))
        assert response.status_code == 200
        html = response.content.decode()
        _assert_shell(html, url_name)
        assert BN_NUMBER in html

    def test_no_page_template_renders_its_own_footer(self):
        """Only base.html may declare a <footer> element."""
        from pathlib import Path

        templates = Path(__file__).resolve().parent.parent / "templates"
        offenders = [
            str(path.relative_to(templates))
            for path in templates.rglob("*.html")
            if path.name != "base.html" and "<footer" in path.read_text(encoding="utf-8")
        ]
        assert offenders == []

    def test_only_base_template_suppresses_nothing(self):
        """No template should re-declare a top-level header override."""
        from pathlib import Path

        templates = Path(__file__).resolve().parent.parent / "templates"
        offenders = [
            str(path.relative_to(templates))
            for path in templates.rglob("*.html")
            if path.name != "base.html"
            and "block base_header" in path.read_text(encoding="utf-8")
        ]
        assert offenders == []


@pytest.mark.model
class TestPlainTextFilter:
    def test_block_tags_become_spaces(self):
        from yoga_app.templatetags.app_filters import plain_text

        html = (
            "<p><strong>Name</strong>: Dr. A</p>"
            "<p><strong>Profession</strong>: Doctor</p>"
        )
        assert plain_text(html) == "Name: Dr. A Profession: Doctor"

    def test_list_items_and_line_breaks_are_separated(self):
        from yoga_app.templatetags.app_filters import plain_text

        assert plain_text("<ul><li>One</li><li>Two</li></ul>") == "One Two"
        assert plain_text("Line one<br>Line two") == "Line one Line two"

    def test_entities_unescaped_and_whitespace_collapsed(self):
        from yoga_app.templatetags.app_filters import plain_text

        assert plain_text("<p>A&nbsp;&amp;\n\n   B</p>") == "A & B"

    def test_none_and_empty_values(self):
        from yoga_app.templatetags.app_filters import plain_text

        assert plain_text(None) == ""
        assert plain_text("") == ""
