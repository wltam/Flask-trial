"""Tests for creating and viewing task orders."""

import json
import re

import pytest

from toms.workflow import approval_chain, get_thresholds, next_reference_no


VALID_ORDER = {
    'contract_no': '014/HY/2024',
    'issue_date': '2026-11-13',
    'days_for_completion': '90',
    'expected_completion_date': '2027-02-11',
    'location': 'Near Aberdeen Tunnel, Kowloon',
    'work_details': 'Resurfacing of the carriageway',
    'estimated_value': '750000',
}


def order_data(**changes):
    data = dict(VALID_ORDER)
    data.update(changes)
    return data


# --- the approval rule ------------------------------------------------

def test_a_small_order_only_needs_the_engineer():
    assert approval_chain(1000) == ['engineer']
    assert approval_chain(799999.99) == ['engineer']


def test_a_medium_order_needs_the_senior_engineer():
    assert approval_chain(800000) == ['engineer', 'senior_engineer']
    assert approval_chain(1299999.99) == ['engineer', 'senior_engineer']


def test_a_large_order_needs_the_chief_engineer():
    # a level joins the chain as soon as the estimate reaches its threshold
    assert approval_chain(1300000) == [
        'engineer', 'senior_engineer', 'chief_engineer']
    assert approval_chain(5000000) == [
        'engineer', 'senior_engineer', 'chief_engineer']


def test_the_reference_number_counts_up(db):
    assert next_reference_no(db).endswith('-0001')


# --- the thresholds live in the database -------------------------------

def test_the_thresholds_are_read_from_the_database(db):
    assert get_thresholds(db) == [
        ('engineer', 0),
        ('senior_engineer', 800000),
        ('chief_engineer', 1300000),
    ]


def test_a_changed_threshold_changes_the_chain(db):
    db.execute(
        'UPDATE approval_thresholds SET from_value = 500000 '
        'WHERE role_name = ?', ('senior_engineer',))
    db.commit()

    thresholds = get_thresholds(db)
    assert approval_chain(600000, thresholds) == ['engineer', 'senior_engineer']
    assert approval_chain(400000, thresholds) == ['engineer']


def test_the_detail_page_follows_the_stored_thresholds(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    client.post('/task-order/create',
                data=order_data(estimated_value='900000'),
                follow_redirects=True)

    row = db.execute('SELECT task_order_id FROM task_orders').fetchone()
    path = f'/task-order/{row["task_order_id"]}'
    assert 'Senior Engineer' in client.get(path).get_data(as_text=True)

    db.execute(
        'UPDATE approval_thresholds SET from_value = 1000000 '
        'WHERE role_name = ?', ('senior_engineer',))
    db.commit()

    body = client.get(path).get_data(as_text=True)
    assert 'Senior Engineer' not in body


def test_the_create_page_hands_the_thresholds_to_the_page_script(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    body = client.get('/task-order/create').get_data(as_text=True)

    # the attribute has to be one whole value: double quotes inside it
    # would end the attribute early and break the script
    match = re.search(r"data-thresholds='([^']*)'", body)
    assert match is not None

    levels = json.loads(match.group(1))
    assert [level['role'] for level in levels] == [
        'engineer', 'senior_engineer', 'chief_engineer']
    assert levels[1]['from_value'] == 800000
    assert levels[1]['label'] == 'Senior Engineer'


# --- who may create ---------------------------------------------------

def test_the_create_page_is_closed_to_anonymous_visitors(client):
    response = client.get('/task-order/create')
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


def test_the_create_page_is_closed_to_other_roles(client, make_user, login):
    make_user('worker', 'engineer', password='password123')
    login('worker', 'password123')
    assert client.get('/task-order/create').status_code == 403


def test_the_iow_can_open_the_create_page(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    assert client.get('/task-order/create').status_code == 200


def test_the_create_link_only_shows_for_the_iow(client, make_user, login):
    make_user('worker', 'engineer', password='password123')
    login('worker', 'password123')
    assert 'Create' not in client.get('/').get_data(as_text=True)

    make_user('iow', 'iow', password='password123')
    login('iow', 'password123')
    assert '/task-order/create' in client.get('/').get_data(as_text=True)


# --- saving a draft ---------------------------------------------------

def test_a_saved_draft_stores_every_field(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    response = client.post('/task-order/create', data=order_data(),
                            follow_redirects=True)

    assert 'saved as a draft' in response.get_data(as_text=True)

    row = db.execute('SELECT * FROM task_orders').fetchone()
    assert row['reference_no'].startswith('TO-')
    assert row['contract_no'] == '014/HY/2024'
    assert row['issue_date'] == '2026-11-13'
    assert row['days_for_completion'] == 90
    assert row['expected_completion_date'] == '2027-02-11'
    assert row['location'] == 'Near Aberdeen Tunnel, Kowloon'
    assert row['work_details'] == 'Resurfacing of the carriageway'
    assert row['estimated_value'] == 750000
    assert row['current_status'] == 'DRAFT'


def test_the_removed_columns_are_not_there(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    client.post('/task-order/create', data=order_data(), follow_redirects=True)

    columns = [row['name'] for row in
               db.execute('PRAGMA table_info(task_orders)').fetchall()]
    for gone in ('location_code', 'element_code', 'financial_code',
                 'programme', 'from_location', 'to_location',
                 'contingency_sum'):
        assert gone not in columns


def test_a_saved_draft_records_who_created_it(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    client.post('/task-order/create', data=order_data(), follow_redirects=True)

    row = db.execute(
        'SELECT u.username FROM users AS u '
        'JOIN task_orders AS t ON t.created_by = u.user_id'
    ).fetchone()
    assert row['username'] == 'worker'


def test_the_reference_number_goes_up_by_one(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    client.post('/task-order/create', data=order_data(), follow_redirects=True)
    client.post('/task-order/create', data=order_data(), follow_redirects=True)

    numbers = [row['reference_no'] for row in
               db.execute('SELECT reference_no FROM task_orders '
                          'ORDER BY task_order_id').fetchall()]
    assert numbers[0].split('-')[-1] == '0001'
    assert numbers[1].split('-')[-1] == '0002'


def test_the_saved_draft_is_reached_through_the_detail_page(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    response = client.post('/task-order/create', data=order_data(),
                            follow_redirects=True)
    assert '/task-order/' in response.request.path

    row = db.execute('SELECT task_order_id FROM task_orders').fetchone()
    detail = client.get(f'/task-order/{row["task_order_id"]}')
    assert detail.status_code == 200
    assert '014/HY/2024' in detail.get_data(as_text=True)


def test_the_detail_page_shows_the_approval_chain(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    client.post('/task-order/create',
                data=order_data(estimated_value='1400000'),
                follow_redirects=True)

    row = db.execute('SELECT task_order_id FROM task_orders').fetchone()
    body = client.get(f'/task-order/{row["task_order_id"]}').get_data(as_text=True)
    assert 'Chief Engineer' in body
    assert '$1,400,000.00' in body


# --- validation -------------------------------------------------------

@pytest.mark.parametrize('field,message', [
    ('contract_no', 'Contract No. is required.'),
    ('location', 'Location is required.'),
    ('work_details', 'Description of works is required.'),
])
def test_the_required_fields_are_checked(client, db, make_user, login, field, message):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    data = order_data()
    data[field] = ''
    response = client.post('/task-order/create', data=data, follow_redirects=True)

    assert message in response.get_data(as_text=True)
    assert db.execute('SELECT COUNT(*) FROM task_orders').fetchone()[0] == 0


def test_the_estimate_must_be_above_zero(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    response = client.post('/task-order/create',
                            data=order_data(estimated_value='0'),
                            follow_redirects=True)

    assert 'Estimate must be above zero' in response.get_data(as_text=True)
    assert db.execute('SELECT COUNT(*) FROM task_orders').fetchone()[0] == 0


def test_the_days_must_be_a_positive_whole_number(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    response = client.post('/task-order/create',
                            data=order_data(days_for_completion='0'),
                            follow_redirects=True)

    assert 'whole number above zero' in response.get_data(as_text=True)
    assert db.execute('SELECT COUNT(*) FROM task_orders').fetchone()[0] == 0


def test_the_form_keeps_what_was_typed_after_an_error(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    response = client.post('/task-order/create',
                            data=order_data(contract_no=''),
                            follow_redirects=True)

    body = response.get_data(as_text=True)
    assert 'Aberdeen' in body      # location survived
    assert 'Resurfacing' in body   # description survived


def test_an_unknown_task_order_gives_404(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    assert client.get('/task-order/9999').status_code == 404


# --- the dashboard ----------------------------------------------------

def test_the_dashboard_is_closed_to_anonymous_visitors(client):
    response = client.get('/task-order')
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


def test_every_role_can_open_the_dashboard(client, make_user, login):
    for role in ('iow', 'engineer', 'senior_engineer', 'chief_engineer',
                 'site_agent', 'qs', 'admin'):
        make_user(f'user_{role}', role, password='password123')
        login(f'user_{role}', 'password123')
        assert client.get('/task-order').status_code == 200
        client.get('/auth/logout')


def test_the_dashboard_lists_every_task_order(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    client.post('/task-order/create', data=order_data(), follow_redirects=True)
    client.post('/task-order/create',
                data=order_data(contract_no='099/HY/2025'),
                follow_redirects=True)

    body = client.get('/task-order').get_data(as_text=True)
    assert 'TO-' in body
    assert '014/HY/2024' in body
    assert '099/HY/2025' in body


def test_the_dashboard_is_empty_when_there_is_nothing(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    body = client.get('/task-order').get_data(as_text=True)
    assert 'There is no task order yet' in body


def test_the_dashboard_counts_the_orders(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    client.post('/task-order/create', data=order_data(), follow_redirects=True)
    client.post('/task-order/create', data=order_data(), follow_redirects=True)

    db.execute("UPDATE task_orders SET current_status = 'PENDING_ENGINEER' "
               'WHERE task_order_id = 2')
    db.commit()

    body = client.get('/task-order').get_data(as_text=True)
    assert 'Total Orders' in body
    assert '>2<' in body            # two orders in total
    assert '>1<' in body            # one draft, one in approval


def test_the_dashboard_can_filter_by_status(client, db, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    client.post('/task-order/create', data=order_data(), follow_redirects=True)
    client.post('/task-order/create',
                data=order_data(contract_no='099/HY/2025'),
                follow_redirects=True)

    db.execute("UPDATE task_orders SET current_status = 'PENDING_ENGINEER' "
               'WHERE task_order_id = 2')
    db.commit()

    body = client.get('/task-order?status=PENDING_ENGINEER').get_data(as_text=True)
    assert '099/HY/2025' in body
    assert '014/HY/2024' not in body


def test_the_dashboard_can_search(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    client.post('/task-order/create', data=order_data(), follow_redirects=True)
    client.post('/task-order/create',
                data=order_data(contract_no='099/HY/2025'),
                follow_redirects=True)

    body = client.get('/task-order?search=099').get_data(as_text=True)
    assert '099/HY/2025' in body
    assert '014/HY/2024' not in body


def test_the_dashboard_search_also_looks_at_the_location(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')
    client.post('/task-order/create', data=order_data(), follow_redirects=True)

    body = client.get('/task-order?search=Aberdeen').get_data(as_text=True)
    assert '014/HY/2024' in body


def test_the_navigation_links_to_the_task_order_dashboard(client, make_user, login):
    make_user('worker', 'iow', password='password123')
    login('worker', 'password123')

    body = client.get('/').get_data(as_text=True)
    assert 'Task Orders' in body
    assert '/task-order' in body
