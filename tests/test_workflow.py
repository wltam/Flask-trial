"""Tests for the workflow: submit, approve and reject.

The workflow is the part of the system where the Inspector of Works sends
a task order for approval and the approvers sign it off, one level after
the other.
"""

import json

from toms.workflow import (
    approver_for_status,
    chain_for_value,
    pending_status,
    status_after_approval,
)


def make_task_order(db, owner, value=100000):
    """Put a draft task order in the database and return its id."""
    cur = db.execute(
        'INSERT INTO task_orders ('
        '  reference_no, contract_no, issue_date, days_for_completion,'
        '  expected_completion_date, location, work_details,'
        '  estimated_value, created_by'
        ') VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ('TO-2026-9001', '014/HY/2026', '2026-11-27', 90, '2027-02-25',
         'Aberdeen Tunnel', 'Resurfacing', value, owner),
    )
    db.commit()
    return cur.lastrowid


def status_of(db, task_order_id):
    return db.execute(
        'SELECT current_status FROM task_orders WHERE task_order_id = ?',
        (task_order_id,),
    ).fetchone()['current_status']


def events_of(db, task_order_id):
    return db.execute(
        'SELECT * FROM workflow_events WHERE task_order_id = ? '
        'ORDER BY event_id',
        (task_order_id,),
    ).fetchall()


# --- the rules of the chain --------------------------------------------

def test_a_level_joins_the_chain_when_the_estimate_reaches_it():
    levels = [
        {'role': 'engineer', 'from_value': 0},
        {'role': 'senior_engineer', 'from_value': 800000},
        {'role': 'chief_engineer', 'from_value': 1300000},
    ]
    assert chain_for_value(levels, 799999) == ['engineer']
    assert chain_for_value(levels, 800000) == ['engineer', 'senior_engineer']
    assert chain_for_value(levels, 1300000) == [
        'engineer', 'senior_engineer', 'chief_engineer']


def test_the_next_approver_takes_over_after_an_approval():
    chain = ['engineer', 'senior_engineer', 'chief_engineer']
    assert status_after_approval(chain, 'engineer') == 'PENDING_SENIOR_ENGINEER'
    assert status_after_approval(chain, 'senior_engineer') == 'PENDING_CHIEF_ENGINEER'
    assert status_after_approval(chain, 'chief_engineer') == 'APPROVED'


def test_the_status_waits_for_the_right_role():
    assert approver_for_status('PENDING_ENGINEER') == 'engineer'
    assert approver_for_status('PENDING_SENIOR_ENGINEER') == 'senior_engineer'
    assert approver_for_status('PENDING_CHIEF_ENGINEER') == 'chief_engineer'
    assert approver_for_status('DRAFT') is None
    assert approver_for_status('APPROVED') is None
    assert pending_status('engineer') == 'PENDING_ENGINEER'


# --- submitting ---------------------------------------------------------

def test_the_iow_can_submit_a_draft(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner, value=100000)

    login('drafter', 'password123')
    response = client.post(f'/task-order/{task_order_id}/submit',
                           follow_redirects=True)

    assert response.status_code == 200
    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'


def test_submitting_keeps_the_chain_with_the_task_order(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner, value=950000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    row = db.execute(
        'SELECT approval_chain FROM task_orders WHERE task_order_id = ?',
        (task_order_id,),
    ).fetchone()
    assert json.loads(row['approval_chain']) == ['engineer', 'senior_engineer']


def test_submitting_records_the_step_in_the_audit_trail(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    events = events_of(db, task_order_id)
    assert len(events) == 1
    assert events[0]['action'] == 'submitted'
    assert events[0]['from_status'] == 'DRAFT'
    assert events[0]['to_status'] == 'PENDING_ENGINEER'
    assert events[0]['actor_role'] == 'iow'


def test_somebody_else_cannot_submit_a_draft(client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('other', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('other', 'password123')
    client.post(f'/task-order/{task_order_id}/submit', follow_redirects=True)

    assert status_of(db, task_order_id) == 'DRAFT'


def test_a_task_order_cannot_be_submitted_twice(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')
    client.post(f'/task-order/{task_order_id}/submit', follow_redirects=True)

    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'
    assert len(events_of(db, task_order_id)) == 1


# --- approving ----------------------------------------------------------

def test_the_engineer_can_approve_a_low_value_order(client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=100000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    response = client.post(f'/task-order/{task_order_id}/approve',
                           follow_redirects=True)

    assert response.status_code == 200
    assert status_of(db, task_order_id) == 'APPROVED'


def test_the_engineer_approval_passes_a_mid_value_order_to_the_senior_engineer(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=950000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    client.post(f'/task-order/{task_order_id}/approve', follow_redirects=True)

    assert status_of(db, task_order_id) == 'PENDING_SENIOR_ENGINEER'


def test_the_whole_chain_has_to_approve_a_high_value_order(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    make_user('senior', 'senior_engineer', password='password123')
    make_user('chief', 'chief_engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=1400000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')
    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'

    login('boss', 'password123')
    client.post(f'/task-order/{task_order_id}/approve', follow_redirects=True)
    assert status_of(db, task_order_id) == 'PENDING_SENIOR_ENGINEER'

    login('senior', 'password123')
    client.post(f'/task-order/{task_order_id}/approve', follow_redirects=True)
    assert status_of(db, task_order_id) == 'PENDING_CHIEF_ENGINEER'

    login('chief', 'password123')
    client.post(f'/task-order/{task_order_id}/approve', follow_redirects=True)
    assert status_of(db, task_order_id) == 'APPROVED'

    actions = [event['action'] for event in events_of(db, task_order_id)]
    assert actions == ['submitted', 'approved', 'approved', 'approved']


def test_nobody_else_can_approve_an_order(client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('watcher', 'site_agent', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('watcher', 'password123')
    response = client.post(f'/task-order/{task_order_id}/approve')

    assert response.status_code == 403
    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'


def test_the_senior_engineer_cannot_skip_the_engineer(client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('senior', 'senior_engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=950000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('senior', 'password123')
    response = client.post(f'/task-order/{task_order_id}/approve')

    assert response.status_code == 403
    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'


# --- rejecting ----------------------------------------------------------

def test_the_engineer_can_send_the_order_back_with_a_reason(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    client.post(f'/task-order/{task_order_id}/reject',
                data={'reason': 'The estimate is wrong.'},
                follow_redirects=True)

    assert status_of(db, task_order_id) == 'DRAFT'

    events = events_of(db, task_order_id)
    assert events[-1]['action'] == 'rejected'
    assert events[-1]['comment'] == 'The estimate is wrong.'


def test_a_reason_is_needed_to_send_an_order_back(client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    client.post(f'/task-order/{task_order_id}/reject',
                data={'reason': '   '},
                follow_redirects=True)

    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'


def test_an_order_sent_back_can_be_submitted_again(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    client.post(f'/task-order/{task_order_id}/reject',
                data={'reason': 'More detail please.'})

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit', follow_redirects=True)

    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'
    actions = [event['action'] for event in events_of(db, task_order_id)]
    assert actions == ['submitted', 'rejected', 'submitted']


# --- the pages ----------------------------------------------------------

def test_the_detail_page_shows_the_approval_chain(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner, value=950000)

    login('drafter', 'password123')
    body = client.get(f'/task-order/{task_order_id}').get_data(as_text=True)

    assert 'Engineer' in body
    assert 'Senior Engineer' in body
    assert 'Chief Engineer' not in body


def test_the_detail_page_offers_the_submit_button_to_the_iow(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    body = client.get(f'/task-order/{task_order_id}').get_data(as_text=True)

    assert 'Submit for Approval' in body


def test_the_detail_page_offers_the_approve_button_to_the_approver(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    body = client.get(f'/task-order/{task_order_id}').get_data(as_text=True)

    assert 'Approve' in body
    assert 'Reject' in body


def test_the_tray_shows_the_drafts_of_the_iow(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    body = client.get('/tray').get_data(as_text=True)

    assert 'To Submit' in body
    assert 'TO-2026-9001' in body


def test_the_tray_shows_the_orders_waiting_for_the_approver(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow')
    make_user('boss', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('boss', 'password123')
    body = client.get('/tray').get_data(as_text=True)

    assert 'Waiting for Your Approval' in body
    assert 'TO-2026-9001' in body


def test_the_audit_history_shows_the_steps(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    body = client.get('/audit/history').get_data(as_text=True)

    assert 'Submitted for approval' in body
    assert 'TO-2026-9001' in body
