"""Tests for the pages that anybody may open.

A broken template raises while the page is rendered, so these tests also
guard against syntax errors slipping into a template unnoticed.
"""

import pytest


PUBLIC_PAGES = [
    '/',
    '/test',
    '/auth/login',
    '/auth/register',
    '/audit/history',
]


@pytest.mark.parametrize('url', PUBLIC_PAGES)
def test_public_pages_render(client, url):
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.parametrize('url', PUBLIC_PAGES)
def test_public_pages_use_the_shared_navigation(client, url):
    body = client.get(url).get_data(as_text=True)
    assert 'navbar-brand' in body
    assert "url_for" not in body  # the template was rendered, not echoed
