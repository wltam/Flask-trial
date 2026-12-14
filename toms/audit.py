"""The audit history: every step that happened on a task order."""

from flask import Blueprint, render_template

from toms.db import get_db
from toms.workflow import action_label, status_label

bp = Blueprint('audit', __name__, url_prefix='/audit')


@bp.route('/history')
def history():
    """Every workflow step, newest first."""
    db = get_db()
    events = db.execute(
        'SELECT e.*, u.username, t.reference_no FROM workflow_events AS e '
        'JOIN users AS u ON u.user_id = e.actor_id '
        'JOIN task_orders AS t ON t.task_order_id = e.task_order_id '
        'ORDER BY e.event_id DESC'
    ).fetchall()

    return render_template(
        'audit/audit.html',
        events=events,
        action_label=action_label,
        status_label=status_label,
    )
