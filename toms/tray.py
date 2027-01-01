"""The work tray: what the signed in user has to deal with."""

from flask import Blueprint, g, render_template

from toms.db import get_db
from toms.roles import role_required
from toms.workflow import (
    approval_label,
    pending_status,
    status_badge,
    status_label,
)

bp = Blueprint('tray', __name__, url_prefix='/tray')


@bp.route('')
@role_required('iow', 'engineer', 'senior_engineer', 'chief_engineer',
               'site_agent', 'qs', 'admin')
def tray():
    """The task orders waiting for the signed in user."""
    db = get_db()

    drafts = []
    waiting = []
    actions = []

    if 'iow' in g.user_roles:
        # the drafts this IOW wrote and can send for approval
        drafts = db.execute(
            'SELECT * FROM task_orders WHERE current_status = ? AND created_by = ? '
            'ORDER BY task_order_id DESC',
            ('DRAFT', g.user['user_id']),
        ).fetchall()

        # approved orders waiting to be released, and completion reports to check
        for status, label in (
            ('APPROVED', 'Release to Contractor'),
            ('COMPLETION_SUBMITTED', 'Check Completion'),
        ):
            rows = db.execute(
                'SELECT * FROM task_orders WHERE current_status = ? '
                'ORDER BY task_order_id DESC',
                (status,),
            ).fetchall()
            for row in rows:
                actions.append({'task_order': row, 'action_label': label})

    # the orders waiting for an approval this user can give
    for role_name in g.user_roles:
        rows = db.execute(
            'SELECT * FROM task_orders WHERE current_status = ? '
            'ORDER BY task_order_id DESC',
            (pending_status(role_name),),
        ).fetchall()
        for row in rows:
            waiting.append({
                'task_order': row,
                'role_name': role_name,
                'role_label': approval_label(role_name),
            })

    if 'site_agent' in g.user_roles:
        rows = db.execute(
            'SELECT * FROM task_orders WHERE current_status = ? AND released_to = ? '
            'ORDER BY task_order_id DESC',
            ('RELEASED', g.user['user_id']),
        ).fetchall()
        for row in rows:
            actions.append({'task_order': row, 'action_label': 'Submit Completion'})

    if 'engineer' in g.user_roles:
        rows = db.execute(
            'SELECT * FROM task_orders WHERE current_status = ? '
            'ORDER BY task_order_id DESC',
            ('PENDING_ENDORSEMENT',),
        ).fetchall()
        for row in rows:
            actions.append({'task_order': row, 'action_label': 'Endorse Completion'})

    if 'qs' in g.user_roles:
        rows = db.execute(
            'SELECT * FROM task_orders WHERE current_status = ? '
            'ORDER BY task_order_id DESC',
            ('PENDING_FINALISATION',),
        ).fetchall()
        for row in rows:
            actions.append({'task_order': row, 'action_label': 'Finalise'})

    return render_template(
        'tray.html',
        drafts=drafts,
        waiting=waiting,
        actions=actions,
        status_label=status_label,
        status_badge=status_badge,
    )
