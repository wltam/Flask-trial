"""Creating and viewing task orders, and the approval steps between them."""

import json
from datetime import date, datetime

from flask import (
    Blueprint, abort, flash, g, redirect, render_template, request, url_for
)

from toms.db import get_db
from toms.roles import role_required
from toms.workflow import (
    APPROVED_STATUSES,
    action_label,
    approval_label,
    approver_for_status,
    chain_for_value,
    get_levels,
    next_reference_no,
    pending_status,
    record_event,
    status_after_approval,
    status_badge,
    status_label,
)


bp = Blueprint('task_order', __name__, url_prefix='/task-order')


@bp.route('')
@role_required('iow', 'engineer', 'senior_engineer', 'chief_engineer',
               'site_agent', 'qs', 'admin')
def index():
    """The task order dashboard: every order, with a filter and a count."""
    db = get_db()

    status = request.args.get('status', '').strip()
    search = request.args.get('search', '').strip()

    conditions = []
    params = []
    if status:
        conditions.append('t.current_status = ?')
        params.append(status)
    if search:
        conditions.append(
            '(t.reference_no LIKE ? OR t.contract_no LIKE ? OR t.location LIKE ?)')
        like = f'%{search}%'
        params.extend([like, like, like])

    clause = (' WHERE ' + ' AND '.join(conditions)) if conditions else ''

    task_orders = db.execute(
        'SELECT t.*, u.username AS creator FROM task_orders AS t '
        'JOIN users AS u ON u.user_id = t.created_by'
        + clause +
        ' ORDER BY t.task_order_id DESC',
        params,
    ).fetchall()

    counts = db.execute(
        'SELECT'
        '  COUNT(*) AS total,'
        "  SUM(CASE WHEN current_status = 'DRAFT' THEN 1 ELSE 0 END) AS draft,"
        "  SUM(CASE WHEN current_status LIKE 'PENDING%' THEN 1 ELSE 0 END)"
        '    AS in_approval,'
        '  SUM(CASE WHEN current_status IN (' +
        ','.join('?' * len(APPROVED_STATUSES)) + ') THEN 1 ELSE 0 END)'
        '    AS approved'
        ' FROM task_orders',
        APPROVED_STATUSES,
    ).fetchone()

    # only the statuses that are actually in use are offered as a filter
    used_statuses = [
        (row['current_status'], status_label(row['current_status']))
        for row in db.execute(
            'SELECT DISTINCT current_status FROM task_orders '
            'ORDER BY current_status'
        ).fetchall()
    ]

    return render_template(
        'task_order/index.html',
        task_orders=task_orders,
        counts=counts,
        used_statuses=used_statuses,
        status=status,
        search=search,
        status_label=status_label,
        status_badge=status_badge,
    )


@bp.route('/create', methods=('GET', 'POST'))
@role_required('iow')
def create():
    """Draft a new task order."""
    db = get_db()

    if request.method == 'POST':
        fields, error = parse_order_form(request.form)

        if error is None:
            reference_no = next_reference_no(db)
            cur = db.execute(
                'INSERT INTO task_orders ('
                '  reference_no, contract_no, issue_date, days_for_completion,'
                '  expected_completion_date, location, work_details,'
                '  estimated_value, created_by'
                ') VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    reference_no,
                    fields['contract_no'],
                    fields['issue_date'],
                    fields['days_for_completion'],
                    fields['expected_completion_date'],
                    fields['location'],
                    fields['work_details'],
                    fields['estimated_value'],
                    g.user['user_id'],
                ),
            )
            db.commit()

            flash(f'Task order {reference_no} saved as a draft.')
            return redirect(url_for('task_order.detail',
                                    task_order_id=cur.lastrowid))

        flash(error)

    return render_template(
        'task_order/create.html',
        today=date.today().isoformat(),
        reference_no=next_reference_no(db),
        thresholds=get_levels(db),
    )


@bp.route('/<int:task_order_id>/edit', methods=('GET', 'POST'))
@role_required('iow')
def edit(task_order_id):
    """Edit an existing draft task order."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'DRAFT':
        flash('Only draft task orders can be edited.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    if task_order['created_by'] != g.user['user_id']:
        flash('Only the person who drafted this task order can edit it.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    if request.method == 'POST':
        fields, error = parse_order_form(request.form)

        if error is None:
            db.execute(
                'UPDATE task_orders SET '
                '  contract_no = ?, issue_date = ?, days_for_completion = ?, '
                '  expected_completion_date = ?, location = ?, work_details = ?, '
                '  estimated_value = ?, updated_at = CURRENT_TIMESTAMP '
                'WHERE task_order_id = ?',
                (
                    fields['contract_no'],
                    fields['issue_date'],
                    fields['days_for_completion'],
                    fields['expected_completion_date'],
                    fields['location'],
                    fields['work_details'],
                    fields['estimated_value'],
                    task_order_id,
                ),
            )
            db.commit()

            flash(f'Task order {task_order["reference_no"]} updated.')
            return redirect(url_for('task_order.detail',
                                    task_order_id=task_order_id))

        flash(error)
        form_data = request.form
    else:
        form_data = {
            'contract_no': task_order['contract_no'],
            'issue_date': task_order['issue_date'],
            'days_for_completion': str(task_order['days_for_completion']),
            'expected_completion_date': task_order['expected_completion_date'],
            'location': task_order['location'],
            'work_details': task_order['work_details'],
            'estimated_value': f"{task_order['estimated_value']:.2f}",
        }

    return render_template(
        'task_order/edit.html',
        task_order=task_order,
        form_data=form_data,
        thresholds=get_levels(db),
    )


@bp.route('/<int:task_order_id>')
@role_required('iow', 'engineer', 'senior_engineer', 'chief_engineer',
               'site_agent', 'qs', 'admin')
def detail(task_order_id):
    """Show one task order."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    creator = db.execute(
        'SELECT username FROM users WHERE user_id = ?',
        (task_order['created_by'],)
    ).fetchone()

    receiver = None
    if task_order['released_to'] is not None:
        receiver = db.execute(
            'SELECT username FROM users WHERE user_id = ?',
            (task_order['released_to'],)
        ).fetchone()

    chain = chain_of(task_order, db)
    events = events_of(db, task_order_id)
    steps = chain_steps(chain, events, task_order['current_status'])

    site_agents = []
    if can_release(task_order):
        site_agents = get_site_agents(db)

    return render_template(
        'task_order/detail.html',
        task_order=task_order,
        creator=creator['username'] if creator else '',
        receiver=receiver['username'] if receiver else '',
        chain=chain,
        steps=steps,
        events=events,
        site_agents=site_agents,
        today=date.today().isoformat(),
        can_edit=can_submit(task_order),
        can_submit=can_submit(task_order),
        can_approve=can_approve(task_order),
        can_release=can_release(task_order),
        can_complete=can_complete(task_order),
        can_check=can_check(task_order),
        can_endorse=can_endorse(task_order),
        can_finalise=can_finalise(task_order),
        status_label=status_label,
        status_badge=status_badge,
        action_label=action_label,
    )


@bp.route('/<int:task_order_id>/submit', methods=('POST',))
@role_required('iow')
def submit(task_order_id):
    """The IOW sends the draft for approval."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'DRAFT':
        flash('This task order is not a draft, so it cannot be submitted.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    if task_order['created_by'] != g.user['user_id']:
        flash('Only the person who drafted this task order can submit it.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    # The chain is worked out now and kept with the task order, so that
    # changing the thresholds later does not move an order that is already
    # on its way through the workflow.
    chain = chain_for_value(get_levels(db), task_order['estimated_value'])
    status = pending_status(chain[0])

    db.execute(
        'UPDATE task_orders SET current_status = ?, approval_chain = ?, '
        'submitted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP '
        'WHERE task_order_id = ?',
        (status, json.dumps(chain), task_order_id),
    )
    record_event(db, task_order_id, 'submitted', g.user['user_id'],
                 g.user_role, 'DRAFT', status)
    db.commit()

    flash(f'Task order submitted. It now waits for the '
          f'{approval_label(chain[0])}.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/approve', methods=('POST',))
def approve(task_order_id):
    """The approver whose turn it is signs the task order off."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if g.user is None:
        return redirect(url_for('auth.login', next=request.path))

    status = task_order['current_status']
    role_name = approver_for_status(status)
    if role_name is None:
        flash('This task order is not waiting for an approval.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))
    if role_name not in g.user_roles:
        abort(403)

    chain = chain_of(task_order, db)
    new_status = status_after_approval(chain, role_name)

    db.execute(
        'UPDATE task_orders SET current_status = ?, updated_at = CURRENT_TIMESTAMP '
        'WHERE task_order_id = ?',
        (new_status, task_order_id),
    )
    record_event(db, task_order_id, 'approved', g.user['user_id'],
                 role_name, status, new_status)
    db.commit()

    if new_status == 'APPROVED':
        flash('Task order approved. Every approval it needs is in place.')
    else:
        next_role = approver_for_status(new_status)
        flash(f'Task order approved. It now waits for the '
              f'{approval_label(next_role)}.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/reject', methods=('POST',))
def reject(task_order_id):
    """The approver sends the task order back to the IOW."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if g.user is None:
        return redirect(url_for('auth.login', next=request.path))

    status = task_order['current_status']
    role_name = approver_for_status(status)
    if role_name is None:
        flash('This task order is not waiting for an approval.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))
    if role_name not in g.user_roles:
        abort(403)

    reason = request.form.get('reason', '').strip()
    if not reason:
        flash('A reason is needed when a task order is sent back.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    # The chain is cleared: the IOW may change the estimate, and the chain
    # is worked out again when the task order is submitted once more.
    db.execute(
        'UPDATE task_orders SET current_status = ?, approval_chain = NULL, '
        'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
        ('DRAFT', task_order_id),
    )
    record_event(db, task_order_id, 'rejected', g.user['user_id'],
                 role_name, status, 'DRAFT', reason)
    db.commit()

    flash('Task order sent back to the IOW.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/release', methods=('POST',))
@role_required('iow')
def release(task_order_id):
    """The IOW releases an approved task order to a contractor's Site Agent."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'APPROVED':
        flash('Only approved task orders can be released.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    agent_id_raw = request.form.get('site_agent_id', '').strip()
    if not agent_id_raw.isdigit():
        flash('Please choose a Site Agent to release this task order to.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    agent = db.execute(
        "SELECT u.user_id, u.username FROM users AS u "
        "JOIN user_roles AS ur ON ur.user_id = u.user_id "
        "JOIN roles AS r ON r.role_id = ur.role_id "
        "WHERE u.user_id = ? AND u.is_active = 1 AND r.role_name = 'site_agent'",
        (int(agent_id_raw),),
    ).fetchone()
    if agent is None:
        flash('Selected user is not an active Site Agent.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    db.execute(
        'UPDATE task_orders SET current_status = ?, released_to = ?, '
        'released_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP '
        'WHERE task_order_id = ?',
        ('RELEASED', agent['user_id'], task_order_id),
    )
    record_event(db, task_order_id, 'released', g.user['user_id'],
                 'iow', 'APPROVED', 'RELEASED',
                 f'Released to {agent["username"]}')
    db.commit()

    flash(f'Task order released to {agent["username"]}.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/complete', methods=('POST',))
@role_required('site_agent')
def complete(task_order_id):
    """The Site Agent submits a completion report for a released task order."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'RELEASED':
        flash('This task order is not ready for a completion report.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    if task_order['released_to'] != g.user['user_id']:
        flash('Only the assigned Site Agent can submit the completion report.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    completion_date_raw = request.form.get('completion_date', '').strip()
    completion_date = parse_date(completion_date_raw)
    notes = request.form.get('notes', '').strip()

    if completion_date is None:
        flash('A valid actual completion date is required.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))
    if not notes:
        flash('Completion report details are required.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    db.execute(
        'UPDATE task_orders SET current_status = ?, completion_date = ?, '
        'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
        ('COMPLETION_SUBMITTED', completion_date.isoformat(), task_order_id),
    )
    record_event(db, task_order_id, 'completion_submitted', g.user['user_id'],
                 'site_agent', 'RELEASED', 'COMPLETION_SUBMITTED', notes)
    db.commit()

    flash('Completion report submitted. It now waits for the IOW to check.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/check', methods=('POST',))
@role_required('iow')
def check_completion(task_order_id):
    """The IOW confirms or returns a submitted completion report."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'COMPLETION_SUBMITTED':
        flash('This task order is not waiting for a completion check.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    decision = request.form.get('decision', '').strip()
    reason = request.form.get('reason', '').strip()

    if decision == 'pass':
        db.execute(
            'UPDATE task_orders SET current_status = ?, '
            'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
            ('PENDING_ENDORSEMENT', task_order_id),
        )
        record_event(db, task_order_id, 'completion_checked', g.user['user_id'],
                     'iow', 'COMPLETION_SUBMITTED', 'PENDING_ENDORSEMENT',
                     reason or None)
        db.commit()
        flash('Completion check passed. It now waits for Engineer endorsement.')
    elif decision == 'reject':
        if not reason:
            flash('A reason is needed when returning a completion report.')
            return redirect(url_for('task_order.detail',
                                    task_order_id=task_order_id))
        db.execute(
            'UPDATE task_orders SET current_status = ?, '
            'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
            ('RELEASED', task_order_id),
        )
        record_event(db, task_order_id, 'completion_rejected', g.user['user_id'],
                     'iow', 'COMPLETION_SUBMITTED', 'RELEASED', reason)
        db.commit()
        flash('Completion report returned to the Site Agent.')
    else:
        flash('Invalid completion check action.')

    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/endorse', methods=('POST',))
@role_required('engineer')
def endorse(task_order_id):
    """The Engineer endorses or returns the IOW's completion check."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'PENDING_ENDORSEMENT':
        flash('This task order is not waiting for endorsement.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    decision = request.form.get('decision', '').strip()
    reason = request.form.get('reason', '').strip()

    if decision == 'endorse':
        db.execute(
            'UPDATE task_orders SET current_status = ?, '
            'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
            ('PENDING_FINALISATION', task_order_id),
        )
        record_event(db, task_order_id, 'endorsed', g.user['user_id'],
                     'engineer', 'PENDING_ENDORSEMENT', 'PENDING_FINALISATION',
                     reason or None)
        db.commit()
        flash('Completion check endorsed. It now waits for the QS to finalise.')
    elif decision == 'reject':
        if not reason:
            flash('A reason is needed when returning a completion report.')
            return redirect(url_for('task_order.detail',
                                    task_order_id=task_order_id))
        db.execute(
            'UPDATE task_orders SET current_status = ?, '
            'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
            ('RELEASED', task_order_id),
        )
        record_event(db, task_order_id, 'endorsement_rejected',
                     g.user['user_id'], 'engineer',
                     'PENDING_ENDORSEMENT', 'RELEASED', reason)
        db.commit()
        flash('Completion report returned to the Site Agent for amendment.')
    else:
        flash('Invalid endorsement action.')

    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


@bp.route('/<int:task_order_id>/finalise', methods=('POST',))
@role_required('qs')
def finalise(task_order_id):
    """The Quantity Surveyor finalises an endorsed task order."""
    db = get_db()
    task_order = task_order_or_404(db, task_order_id)

    if task_order['current_status'] != 'PENDING_FINALISATION':
        flash('This task order is not ready to be finalised.')
        return redirect(url_for('task_order.detail',
                                task_order_id=task_order_id))

    comment = request.form.get('comment', '').strip()

    db.execute(
        'UPDATE task_orders SET current_status = ?, '
        'updated_at = CURRENT_TIMESTAMP WHERE task_order_id = ?',
        ('FINALISED', task_order_id),
    )
    record_event(db, task_order_id, 'finalised', g.user['user_id'],
                 'qs', 'PENDING_FINALISATION', 'FINALISED', comment or None)
    db.commit()

    flash('Task order finalised.')
    return redirect(url_for('task_order.detail', task_order_id=task_order_id))


# --- helpers -----------------------------------------------------------

def task_order_or_404(db, task_order_id):
    """The task order, or a 404 when there is no such task order."""
    task_order = db.execute(
        'SELECT * FROM task_orders WHERE task_order_id = ?', (task_order_id,)
    ).fetchone()
    if task_order is None:
        abort(404)
    return task_order


def chain_of(task_order, db):
    """The approval chain of a task order.

    Once the order has been submitted the chain that was decided then is
    used, so changing the thresholds later does not move an order that is
    already on its way.
    """
    if task_order['approval_chain']:
        return json.loads(task_order['approval_chain'])
    return chain_for_value(get_levels(db), task_order['estimated_value'])


def events_of(db, task_order_id):
    """The workflow steps recorded for a task order, newest first."""
    return db.execute(
        'SELECT e.*, u.username FROM workflow_events AS e '
        'JOIN users AS u ON u.user_id = e.actor_id '
        'WHERE e.task_order_id = ? ORDER BY e.event_id DESC',
        (task_order_id,),
    ).fetchall()


def chain_steps(chain, events, status):
    """The approval chain with the state of each step.

    Each step is done, waiting or still to come. Only approvals from the
    current submission cycle count as done, so an order that was sent back
    to DRAFT and submitted again starts a fresh cycle.
    """
    done = set()
    if status != 'DRAFT':
        for event in events:
            if event['action'] in ('submitted', 'rejected'):
                break
            if event['action'] == 'approved':
                done.add(event['actor_role'])
    waiting = approver_for_status(status)

    steps = []
    for role_name in chain:
        if role_name in done:
            state = 'done'
        elif role_name == waiting:
            state = 'waiting'
        else:
            state = 'todo'
        steps.append({
            'role': role_name,
            'label': approval_label(role_name),
            'state': state,
        })
    return steps


def can_submit(task_order):
    """True when the signed in user may submit this task order."""
    if g.user is None or task_order['current_status'] != 'DRAFT':
        return False
    if 'iow' not in g.user_roles:
        return False
    return task_order['created_by'] == g.user['user_id']


def can_approve(task_order):
    """True when the signed in user is the approver whose turn it is."""
    if g.user is None:
        return False
    role_name = approver_for_status(task_order['current_status'])
    return role_name is not None and role_name in g.user_roles


def can_release(task_order):
    """True when the signed in IOW can release this approved task order."""
    return (g.user is not None
            and task_order['current_status'] == 'APPROVED'
            and 'iow' in g.user_roles)


def can_complete(task_order):
    """True when the assigned Site Agent can submit a completion report."""
    return (g.user is not None
            and task_order['current_status'] == 'RELEASED'
            and 'site_agent' in g.user_roles
            and task_order['released_to'] == g.user['user_id'])


def can_check(task_order):
    """True when the signed in IOW can check a submitted completion report."""
    return (g.user is not None
            and task_order['current_status'] == 'COMPLETION_SUBMITTED'
            and 'iow' in g.user_roles)


def can_endorse(task_order):
    """True when the signed in Engineer can endorse a completion check."""
    return (g.user is not None
            and task_order['current_status'] == 'PENDING_ENDORSEMENT'
            and 'engineer' in g.user_roles)


def can_finalise(task_order):
    """True when the signed in QS can finalise an endorsed task order."""
    return (g.user is not None
            and task_order['current_status'] == 'PENDING_FINALISATION'
            and 'qs' in g.user_roles)


def get_site_agents(db):
    """Return active users holding the site_agent role."""
    return db.execute(
        "SELECT u.user_id, u.username FROM users AS u "
        "JOIN user_roles AS ur ON ur.user_id = u.user_id "
        "JOIN roles AS r ON r.role_id = ur.role_id "
        "WHERE u.is_active = 1 AND r.role_name = 'site_agent' "
        "ORDER BY u.username"
    ).fetchall()


def parse_order_form(form):
    """Validate and normalise the fields of a task order form.

    Returns (fields_dict, None) when valid, or (None, error_message) when not.
    """
    contract_no = form.get('contract_no', '').strip()
    issue_date_raw = form.get('issue_date', '').strip()
    issue_date = parse_date(issue_date_raw)
    days_raw = form.get('days_for_completion', '').strip()
    expected_raw = form.get('expected_completion_date', '').strip()
    expected_completion_date = parse_date(expected_raw)
    location = form.get('location', '').strip()
    work_details = form.get('work_details', '').strip()
    estimate_raw = form.get('estimated_value', '').strip()
    estimated_value = parse_number(estimate_raw)

    if not contract_no:
        return None, 'Contract No. is required.'
    if not issue_date_raw:
        return None, 'Date of issue is required.'
    if issue_date is None:
        return None, 'Date of issue is not a valid date.'
    if not days_raw:
        return None, 'Days for completion is required.'
    if not days_raw.isdigit() or int(days_raw) <= 0:
        return None, 'Days for completion must be a whole number above zero.'
    if not expected_raw:
        return None, 'Expected completion date is required.'
    if expected_completion_date is None:
        return None, 'Expected completion date is not a valid date.'
    if not location:
        return None, 'Location is required.'
    if not work_details:
        return None, 'Description of works is required.'
    if not estimate_raw:
        return None, 'Estimate is required.'
    if estimated_value is None:
        return None, 'Estimate must be a number.'
    if estimated_value <= 0:
        return None, 'Estimate must be above zero.'

    return {
        'contract_no': contract_no,
        'issue_date': issue_date.isoformat(),
        'days_for_completion': int(days_raw),
        'expected_completion_date': expected_completion_date.isoformat(),
        'location': location,
        'work_details': work_details,
        'estimated_value': round(estimated_value, 2),
    }, None


def parse_date(value):
    """Turn a yyyy-mm-dd string into a date, or None if it is not one."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


def parse_number(value):
    """Turn a string into a float, or None if it is not a number."""
    if value is None or value.strip() == '':
        return None
    try:
        return float(value)
    except ValueError:
        return None
