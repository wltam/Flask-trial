"""Tests for the approval thresholds an administrator can change."""

import pytest


def threshold_rows(db):
    return db.execute(
        'SELECT level, role_name, from_value, updated_by '
        'FROM approval_thresholds ORDER BY level'
    ).fetchall()


# --- who may change them -----------------------------------------------

def test_the_settings_page_holds_the_adjust_threshold_part(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    body = client.get('/admin/settings').get_data(as_text=True)
    assert 'Settings' in body
    assert 'Adjust Threshold' in body


def test_the_thresholds_page_is_closed_to_anonymous_visitors(client):
    response = client.get('/admin/settings')
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


def test_the_thresholds_page_is_closed_to_other_roles(client, make_user, login):
    make_user('worker', 'engineer', password='password123')
    login('worker', 'password123')
    assert client.get('/admin/settings').status_code == 403


def test_an_admin_can_open_the_thresholds_page(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.get('/admin/settings')
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'Senior Engineer' in body
    assert 'Chief Engineer' in body


def test_the_page_shows_the_stored_values(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    db.execute(
        'UPDATE approval_thresholds SET from_value = 950000 '
        'WHERE role_name = ?', ('senior_engineer',))
    db.commit()

    body = client.get('/admin/settings').get_data(as_text=True)
    assert '950000' in body


# --- saving new values -------------------------------------------------

def test_an_admin_can_change_the_thresholds(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '500000',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    assert 'Approval thresholds updated' in response.get_data(as_text=True)

    rows = {row['role_name']: row['from_value'] for row in threshold_rows(db)}
    assert rows['engineer'] == 0
    assert rows['senior_engineer'] == 500000
    assert rows['chief_engineer'] == 2000000


def test_the_change_is_recorded(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '500000',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    rows = {row['role_name']: row for row in threshold_rows(db)}
    assert rows['senior_engineer']['updated_by'] is not None


def test_a_threshold_that_is_not_a_number_is_refused(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': 'lots',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    assert 'needs a number' in response.get_data(as_text=True)
    rows = {row['role_name']: row['from_value'] for row in threshold_rows(db)}
    assert rows['senior_engineer'] == 800000


def test_a_negative_threshold_is_refused(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '-5',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    assert 'cannot be negative' in response.get_data(as_text=True)
    rows = {row['role_name']: row['from_value'] for row in threshold_rows(db)}
    assert rows['senior_engineer'] == 800000


def test_the_first_level_must_stay_at_zero(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '100',
        'from_value_2': '500000',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    assert 'must stay at 0' in response.get_data(as_text=True)
    rows = {row['role_name']: row['from_value'] for row in threshold_rows(db)}
    assert rows['engineer'] == 0


def test_the_thresholds_have_to_grow_upwards(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '2000000',
        'from_value_3': '500000',
    }, follow_redirects=True)

    assert 'higher than the one below' in response.get_data(as_text=True)
    rows = {row['role_name']: row['from_value'] for row in threshold_rows(db)}
    assert rows['senior_engineer'] == 800000


def test_two_levels_cannot_have_the_same_value(client, db, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '800000',
        'from_value_3': '800000',
    }, follow_redirects=True)

    assert 'higher than the one below' in response.get_data(as_text=True)


def test_the_form_keeps_what_was_typed_after_an_error(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': '1500000',
        'from_value_3': '500000',
    }, follow_redirects=True)

    body = response.get_data(as_text=True)
    assert '1500000' in body
    assert '500000' in body


# --- the page explains the result --------------------------------------

def test_the_page_previews_the_resulting_chain(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    body = client.get('/admin/settings').get_data(as_text=True)
    assert 'Any estimate' in body
    assert '$800,000 and above' in body
    assert 'Engineer &gt; Senior Engineer' in body


@pytest.mark.parametrize('value', ['500000', '1000000', '1999999'])
def test_a_saved_threshold_shows_up_on_the_page(client, make_user, login, value):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': value,
        'from_value_3': '2000000',
    }, follow_redirects=True)

    body = client.get('/admin/settings').get_data(as_text=True)
    assert f'value="{value}"' in body


def test_text_that_is_not_a_number_is_shown_back(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    response = client.post('/admin/settings', data={
        'from_value_1': '0',
        'from_value_2': 'lots',
        'from_value_3': '2000000',
    }, follow_redirects=True)

    body = response.get_data(as_text=True)
    assert 'needs a number' in body
    assert 'value="lots"' in body

