"""Creating and viewing task orders."""

from datetime import date, datetime

from flask import (
    Blueprint, abort, flash, g, redirect, render_template, request, url_for
)

from toms.db import get_db
from toms.roles import role_required
from toms.workflow import (
    CHIEF_ENGINEER_THRESHOLD,
    SENIOR_ENGINEER_THRESHOLD,
    approval_chain,
    next_reference_no,
)


bp = Blueprint('task_order', __name__, url_prefix='/task-order')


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
        senior_threshold=SENIOR_ENGINEER_THRESHOLD,
        chief_threshold=CHIEF_ENGINEER_THRESHOLD,
    )


@bp.route('/<int:task_order_id>')
@role_required('iow', 'engineer', 'senior_engineer', 'chief_engineer',
               'site_agent', 'qs', 'admin')
def detail(task_order_id):
    """Show one task order."""
    db = get_db()
    task_order = db.execute(
        'SELECT * FROM task_orders WHERE task_order_id = ?', (task_order_id,)
    ).fetchone()
    if task_order is None:
        abort(404)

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

    return render_template(
        'task_order/detail.html',
        task_order=task_order,
        creator=creator['username'] if creator else '',
        receiver=receiver['username'] if receiver else '',
        chain=approval_chain(task_order['estimated_value']),
    )
