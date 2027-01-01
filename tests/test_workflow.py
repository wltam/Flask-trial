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


# --- editing drafts and resubmission cycle ------------------------------

def test_the_owner_iow_can_edit_a_draft(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner, value=100000)

    login('drafter', 'password123')
    get_resp = client.get(f'/task-order/{task_order_id}/edit')
    assert get_resp.status_code == 200
    assert 'Aberdeen Tunnel' in get_resp.get_data(as_text=True)

    post_resp = client.post(
        f'/task-order/{task_order_id}/edit',
        data={
            'contract_no': '015/HY/2026',
            'issue_date': '2026-12-01',
            'days_for_completion': '60',
            'expected_completion_date': '2027-01-30',
            'location': 'Central Flyover',
            'work_details': 'Updated drainage repair',
            'estimated_value': '950000',
        },
        follow_redirects=True,
    )
    assert post_resp.status_code == 200
    row = db.execute(
        'SELECT * FROM task_orders WHERE task_order_id = ?', (task_order_id,)
    ).fetchone()
    assert row['contract_no'] == '015/HY/2026'
    assert row['location'] == 'Central Flyover'
    assert row['estimated_value'] == 950000.0
    assert row['days_for_completion'] == 60


def test_only_the_owner_iow_can_edit_a_draft(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    make_user('other_iow', 'iow', password='password123')
    make_user('eng', 'engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=100000)

    # another IOW is redirected away and cannot edit
    login('other_iow', 'password123')
    resp = client.post(
        f'/task-order/{task_order_id}/edit',
        data={
            'contract_no': 'HACK',
            'issue_date': '2026-12-01',
            'days_for_completion': '10',
            'expected_completion_date': '2026-12-11',
            'location': 'Elsewhere',
            'work_details': 'Changed',
            'estimated_value': '500',
        },
        follow_redirects=True,
    )
    assert 'Only the person who drafted' in resp.get_data(as_text=True)
    row = db.execute(
        'SELECT contract_no FROM task_orders WHERE task_order_id = ?',
        (task_order_id,),
    ).fetchone()
    assert row['contract_no'] == '014/HY/2026'

    # non-IOW gets 403
    login('eng', 'password123')
    assert client.get(f'/task-order/{task_order_id}/edit').status_code == 403


def test_a_submitted_order_cannot_be_edited(client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    task_order_id = make_task_order(db, owner, value=100000)

    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    resp = client.get(f'/task-order/{task_order_id}/edit', follow_redirects=True)
    assert 'Only draft task orders can be edited.' in resp.get_data(as_text=True)


def test_rejected_order_can_be_edited_and_resubmitted_with_fresh_chain_steps(
        client, db, make_user, login):
    owner = make_user('drafter', 'iow', password='password123')
    make_user('eng', 'engineer', password='password123')
    make_user('se', 'senior_engineer', password='password123')
    task_order_id = make_task_order(db, owner, value=950000)

    # Cycle 1: submit -> Engineer approves -> SE rejects
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')

    login('eng', 'password123')
    client.post(f'/task-order/{task_order_id}/approve')
    assert status_of(db, task_order_id) == 'PENDING_SENIOR_ENGINEER'

    login('se', 'password123')
    client.post(f'/task-order/{task_order_id}/reject',
                data={'reason': 'Reduce scope and estimate.'})
    assert status_of(db, task_order_id) == 'DRAFT'

    # Back in DRAFT: Engineer must NOT appear as Approved from cycle 1
    login('drafter', 'password123')
    draft_body = client.get(f'/task-order/{task_order_id}').get_data(as_text=True)
    assert 'Edit Draft' in draft_body
    assert 'badge text-bg-success">Approved</span>' not in draft_body

    # IOW edits estimate down to $500k (now only Engineer is needed) and resubmits
    client.post(
        f'/task-order/{task_order_id}/edit',
        data={
            'contract_no': '014/HY/2026',
            'issue_date': '2026-11-27',
            'days_for_completion': '60',
            'expected_completion_date': '2027-01-26',
            'location': 'Aberdeen Tunnel',
            'work_details': 'Reduced resurfacing scope',
            'estimated_value': '500000',
        },
    )
    client.post(f'/task-order/{task_order_id}/submit')
    assert status_of(db, task_order_id) == 'PENDING_ENGINEER'

    # Chain was recalculated to ['engineer'] and Engineer is Waiting, not Approved
    row = db.execute(
        'SELECT approval_chain FROM task_orders WHERE task_order_id = ?',
        (task_order_id,),
    ).fetchone()
    assert json.loads(row['approval_chain']) == ['engineer']

    resubmitted_body = client.get(f'/task-order/{task_order_id}').get_data(as_text=True)
    assert 'badge text-bg-warning">Waiting</span>' in resubmitted_body
    assert 'badge text-bg-success">Approved</span>' not in resubmitted_body


# --- Stage B: release, completion, check, endorse, finalise -------------

def test_full_stage_b_workflow_from_approved_to_finalised(
        client, db, make_user, login):
    iow_id = make_user('drafter', 'iow', password='password123')
    make_user('eng', 'engineer', password='password123')
    agent_id = make_user('agent', 'site_agent', password='password123')
    make_user('qs_user', 'qs', password='password123')
    task_order_id = make_task_order(db, iow_id, value=100000)

    # Approve the order first
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')
    login('eng', 'password123')
    client.post(f'/task-order/{task_order_id}/approve')
    assert status_of(db, task_order_id) == 'APPROVED'

    # 1. IOW sees it in tray and releases to Site Agent
    login('drafter', 'password123')
    assert 'Release to Contractor' in client.get('/tray').get_data(as_text=True)
    client.post(f'/task-order/{task_order_id}/release',
                data={'site_agent_id': str(agent_id)})
    assert status_of(db, task_order_id) == 'RELEASED'

    # 2. Site Agent sees it in tray and submits completion report
    login('agent', 'password123')
    assert 'Submit Completion' in client.get('/tray').get_data(as_text=True)
    client.post(f'/task-order/{task_order_id}/complete',
                data={'completion_date': '2026-12-20',
                      'notes': 'All resurfacing completed as specified.'})
    assert status_of(db, task_order_id) == 'COMPLETION_SUBMITTED'
    row = db.execute(
        'SELECT completion_date, released_to FROM task_orders WHERE task_order_id = ?',
        (task_order_id,),
    ).fetchone()
    assert row['completion_date'] == '2026-12-20'
    assert row['released_to'] == agent_id

    # 3. IOW checks and confirms completion
    login('drafter', 'password123')
    assert 'Check Completion' in client.get('/tray').get_data(as_text=True)
    client.post(f'/task-order/{task_order_id}/check',
                data={'decision': 'pass'})
    assert status_of(db, task_order_id) == 'PENDING_ENDORSEMENT'

    # 4. Engineer endorses completion check
    login('eng', 'password123')
    assert 'Endorse Completion' in client.get('/tray').get_data(as_text=True)
    client.post(f'/task-order/{task_order_id}/endorse',
                data={'decision': 'endorse'})
    assert status_of(db, task_order_id) == 'PENDING_FINALISATION'

    # 5. QS finalises task order
    login('qs_user', 'password123')
    assert 'Finalise' in client.get('/tray').get_data(as_text=True)
    client.post(f'/task-order/{task_order_id}/finalise',
                data={'comment': 'Final account verified.'})
    assert status_of(db, task_order_id) == 'FINALISED'

    actions = [event['action'] for event in events_of(db, task_order_id)]
    assert actions == [
        'submitted',
        'approved',
        'released',
        'completion_submitted',
        'completion_checked',
        'endorsed',
        'finalised',
    ]


def test_completion_report_can_be_returned_by_iow_or_engineer(
        client, db, make_user, login):
    iow_id = make_user('drafter', 'iow', password='password123')
    make_user('eng', 'engineer', password='password123')
    agent_id = make_user('agent', 'site_agent', password='password123')
    task_order_id = make_task_order(db, iow_id, value=100000)

    # Move to RELEASED
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/submit')
    login('eng', 'password123')
    client.post(f'/task-order/{task_order_id}/approve')
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/release',
                data={'site_agent_id': str(agent_id)})

    # Site Agent submits completion
    login('agent', 'password123')
    client.post(f'/task-order/{task_order_id}/complete',
                data={'completion_date': '2026-12-20', 'notes': 'First submission'})

    # IOW returns without reason -> stays COMPLETION_SUBMITTED
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/check',
                data={'decision': 'reject', 'reason': '  '})
    assert status_of(db, task_order_id) == 'COMPLETION_SUBMITTED'

    # IOW returns with reason -> back to RELEASED
    client.post(f'/task-order/{task_order_id}/check',
                data={'decision': 'reject', 'reason': 'Missing photos.'})
    assert status_of(db, task_order_id) == 'RELEASED'

    # Site Agent resubmits -> IOW passes -> Engineer returns with reason -> back to RELEASED
    login('agent', 'password123')
    client.post(f'/task-order/{task_order_id}/complete',
                data={'completion_date': '2026-12-21', 'notes': 'Added photos'})
    login('drafter', 'password123')
    client.post(f'/task-order/{task_order_id}/check',
                data={'decision': 'pass'})
    assert status_of(db, task_order_id) == 'PENDING_ENDORSEMENT'

    login('eng', 'password123')
    client.post(f'/task-order/{task_order_id}/endorse',
                data={'decision': 'reject', 'reason': 'Quantities need checking.'})
    assert status_of(db, task_order_id) == 'RELEASED'


def test_stage_b_routes_enforce_roles(client, db, make_user, login):
    iow_id = make_user('drafter', 'iow', password='password123')
    make_user('qs_user', 'qs', password='password123')
    task_order_id = make_task_order(db, iow_id, value=100000)

    # QS cannot release, complete, check, or endorse
    login('qs_user', 'password123')
    assert client.post(f'/task-order/{task_order_id}/release').status_code == 403
    assert client.post(f'/task-order/{task_order_id}/complete').status_code == 403
    assert client.post(f'/task-order/{task_order_id}/check').status_code == 403
    assert client.post(f'/task-order/{task_order_id}/endorse').status_code == 403

    # IOW cannot finalise
    login('drafter', 'password123')
    assert client.post(f'/task-order/{task_order_id}/finalise').status_code == 403
