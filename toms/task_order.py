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
        contract_no = request.form.get('contract_no', '').strip()
        issue_date_raw = request.form.get('issue_date', '').strip()
        issue_date = parse_date(issue_date_raw)
        days_raw = request.form.get('days_for_completion', '').strip()
        expected_raw = request.form.get('expected_completion_date', '').strip()
        expected_completion_date = parse_date(expected_raw)
        location = request.form.get('location', '').strip()
        work_details = request.form.get('work_details', '').strip()
        estimate_raw = request.form.get('estimated_value', '').strip()
        estimated_value = parse_number(estimate_raw)

        error = None
        if not contract_no:
            error = 'Contract No. is required.'
        elif not issue_date_raw:
            error = 'Date of issue is required.'
        elif issue_date is None:
            error = 'Date of issue is not a valid date.'
        elif not days_raw:
            error = 'Days for completion is required.'
        elif not days_raw.isdigit() or int(days_raw) <= 0:
            error = 'Days for completion must be a whole number above zero.'
        elif not expected_raw:
            error = 'Expected completion date is required.'
        elif expected_completion_date is None:
            error = 'Expected completion date is not a valid date.'
        elif not location:
            error = 'Location is required.'
        elif not work_details:
            error = 'Description of works is required.'
        elif not estimate_raw:
            error = 'Estimate is required.'
        elif estimated_value is None:
            error = 'Estimate must be a number.'
        elif estimated_value <= 0:
            error = 'Estimate must be above zero.'

        if error is None:
            reference_no = next_reference_no(db)
            cur = db.execute(
                'INSERT INTO task_orders ('
                '  reference_no, contract_no, issue_date, days_for_completion,'
                '  expected_completion_date, location, work_details,'
                '  estimated_value, created_by'
                ') VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    reference_no, contract_no, issue_date.isoformat(),
                    int(days_raw), expected_completion_date.isoformat(),
                    location, work_details, round(estimated_value, 2),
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

    return render_template(
        'task_order/detail.html',
        task_order=task_order,
        creator=creator['username'] if creator else '',
        receiver=receiver['username'] if receiver else '',
        chain=chain,
        steps=steps,
        events=events,
        can_submit=can_submit(task_order),
        can_approve=can_approve(task_order),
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

    Each step is done, waiting or still to come.
    """
    done = [event['actor_role'] for event in events
            if event['action'] == 'approved']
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
