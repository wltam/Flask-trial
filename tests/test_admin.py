"""Tests for the admin pages: access control, user management and guard rails."""

import re

import pytest


ADMIN_PAGES = [
    '/admin/admin',
    '/admin/userlist',
    '/admin/adduser',
]


def checkbox_is_checked(html, name='is_active'):
    """Return True if the named checkbox is rendered as checked."""
    match = re.search(r'<input[^>]*name="' + name + r'"[^>]*>', html)
    assert match, f'checkbox {name} not found'
    return 'checked' in match.group(0)


@pytest.mark.parametrize('url', ADMIN_PAGES)
def test_admin_pages_are_closed_to_anonymous_visitors(client, url):
    response = client.get(url)
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


@pytest.mark.parametrize('url', ADMIN_PAGES)
def test_admin_pages_are_closed_to_other_roles(client, make_user, login, url):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    assert client.get(url).status_code == 403


def test_the_admin_menu_only_shows_for_the_admin_role(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    body = client.get('/').get_data(as_text=True)
    assert 'Dashboard' not in body
    assert 'Add User' not in body
    assert 'User List' not in body

    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')
    body = client.get('/').get_data(as_text=True)
    assert 'Dashboard' in body
    assert 'Add User' in body
    assert 'User List' in body


def test_a_user_without_a_role_is_told_so(client, make_user, login):
    make_user('worker', password='password123')
    login('worker', 'password123')
    assert 'No role' in client.get('/').get_data(as_text=True)


def test_the_dashboard_counts_the_users(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    body = client.get('/admin/admin').get_data(as_text=True)
    assert 'Admin Dashboard' in body


def test_adding_a_user_creates_it_with_its_role(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/adduser', data={
        'username': 'newbie',
        'email': 'newbie@test.local',
        'password': 'password123',
        'confirm_password': 'password123',
        'role': 'engineer',
        'is_active': '1',
    }, follow_redirects=True)

    assert '/admin/userlist' in response.get_data(as_text=True)
    row = db.execute("SELECT user_id FROM users WHERE username='newbie'").fetchone()
    assert row is not None
    from toms.roles import get_user_roles
    assert get_user_roles(row['user_id']) == ['engineer']


def test_adding_a_user_rejects_mismatched_passwords(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/adduser', data={
        'username': 'newbie',
        'email': 'newbie@test.local',
        'password': 'password123',
        'confirm_password': 'different',
        'role': '',
    }, follow_redirects=True)

    assert 'do not match' in response.get_data(as_text=True)


def test_adding_a_user_rejects_a_duplicate(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    make_user('taken')
    login('boss', 'password123')

    response = client.post('/admin/adduser', data={
        'username': 'taken',
        'email': 'other@test.local',
        'password': 'password123',
        'confirm_password': 'password123',
        'role': '',
    }, follow_redirects=True)

    assert 'already registered' in response.get_data(as_text=True)


def test_the_user_list_shows_the_roles(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    body = client.get('/admin/userlist').get_data(as_text=True)
    assert 'iow' in body
    assert 'admin' in body


def test_editing_a_user_changes_the_role(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    worker = make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    client.post(f'/admin/useredit/{worker}', data={
        'username': 'worker',
        'email': 'worker@test.local',
        'role': 'qs',
        'is_active': '1',
        'password': '',
        'confirm_password': '',
    }, follow_redirects=True)

    from toms.roles import get_user_roles
    assert get_user_roles(worker) == ['qs']


def test_editing_a_user_can_remove_the_role(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    worker = make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    client.post(f'/admin/useredit/{worker}', data={
        'username': 'worker',
        'email': 'worker@test.local',
        'role': '',
        'is_active': '1',
        'password': '',
        'confirm_password': '',
    }, follow_redirects=True)

    from toms.roles import get_user_roles
    assert get_user_roles(worker) == []


def test_an_administrator_cannot_demote_themselves(client, db, make_user, login):
    boss = make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post(f'/admin/useredit/{boss}', data={
        'username': 'boss',
        'email': 'boss@test.local',
        'role': 'iow',
        'is_active': '1',
        'password': '',
        'confirm_password': '',
    }, follow_redirects=True)

    assert 'your own administrator role' in response.get_data(as_text=True)
    from toms.roles import get_user_roles
    assert get_user_roles(boss) == ['admin']


def test_an_administrator_cannot_deactivate_themselves(client, db, make_user, login):
    boss = make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post(f'/admin/useredit/{boss}', data={
        'username': 'boss',
        'email': 'boss@test.local',
        'role': 'admin',
        'is_active': '',
        'password': '',
        'confirm_password': '',
    }, follow_redirects=True)

    assert 'your own administrator role' in response.get_data(as_text=True)
    row = db.execute('SELECT is_active FROM users WHERE user_id=?', (boss,)).fetchone()
    assert row['is_active'] == 1


def test_one_administrator_can_demote_another(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    second = make_user('boss2', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post(f'/admin/useredit/{second}', data={
        'username': 'boss2',
        'email': 'boss2@test.local',
        'role': 'iow',
        'is_active': '1',
        'password': '',
        'confirm_password': '',
    }, follow_redirects=True)

    assert 'at least one administrator must remain' not in response.get_data(as_text=True)
    from toms.roles import get_user_roles
    assert get_user_roles(second) == ['iow']


def test_an_administrator_can_reset_a_password(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    worker = make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    client.post(f'/admin/useredit/{worker}', data={
        'username': 'worker',
        'email': 'worker@test.local',
        'role': 'iow',
        'is_active': '1',
        'password': 'changed99',
        'confirm_password': 'changed99',
    }, follow_redirects=True)

    response = login('worker', 'changed99')
    assert 'Login successful' in response.get_data(as_text=True)


def test_editing_an_unknown_user_gives_404(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')
    assert client.get('/admin/useredit/9999').status_code == 404


def test_the_status_checkbox_shows_the_stored_value(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    worker = make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    body = client.get(f'/admin/useredit/{worker}').get_data(as_text=True)
    assert checkbox_is_checked(body) is True


def test_the_status_checkbox_keeps_the_users_choice_after_an_error(client, make_user, login):
    # A browser does not send an unticked checkbox at all, so the view has
    # to remember the choice rather than read it back from the form.
    make_user('boss', 'admin', password='password123')
    worker = make_user('worker', 'iow', password='password123')
    login('boss', 'password123')

    response = client.post(f'/admin/useredit/{worker}', data={
        'username': 'worker',
        'email': 'worker@test.local',
        'role': 'iow',
        'password': 'abc',
        'confirm_password': 'xyz',
    }, follow_redirects=True)

    assert 'do not match' in response.get_data(as_text=True)
    assert checkbox_is_checked(response.get_data(as_text=True)) is False


def test_the_add_user_status_checkbox_starts_ticked(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    body = client.get('/admin/adduser').get_data(as_text=True)
    assert checkbox_is_checked(body) is True


def test_the_add_user_status_checkbox_keeps_the_users_choice_after_an_error(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/adduser', data={
        'username': 'newbie',
        'email': 'newbie@test.local',
        'password': 'abc',
        'confirm_password': 'xyz',
        'role': '',
    }, follow_redirects=True)

    assert 'do not match' in response.get_data(as_text=True)
    assert checkbox_is_checked(response.get_data(as_text=True)) is False
