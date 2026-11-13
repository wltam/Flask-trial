"""The approval rules that drive a task order through the workflow.

The cost based rule lives here, in the code, rather than in a configuration
file: the required approval chain depends on the estimate value of the task
order and every level must approve in order.
"""

from datetime import date


# An order at or above these values needs one more level of approval.
SENIOR_ENGINEER_THRESHOLD = 800_000
CHIEF_ENGINEER_THRESHOLD = 1_300_000

# The roles that can approve, in the order they are asked.
APPROVER_ORDER = ['engineer', 'senior_engineer', 'chief_engineer']

# The status a task order moves to when it is waiting for each approver.
STATUS_FOR_APPROVER = {
    'engineer': 'PENDING_ENGINEER',
    'senior_engineer': 'PENDING_SENIOR_ENGINEER',
    'chief_engineer': 'PENDING_CHIEF_ENGINEER',
}


def approval_chain(estimated_value):
    """Return the roles that must approve, lowest level first.

    Less than $800,000 needs the Engineer. From $800,000 the Senior Engineer
    is added. Above $1,300,000 the Chief Engineer is added as well.
    """
    chain = ['engineer']
    if estimated_value >= SENIOR_ENGINEER_THRESHOLD:
        chain.append('senior_engineer')
    if estimated_value > CHIEF_ENGINEER_THRESHOLD:
        chain.append('chief_engineer')
    return chain


def approval_label(role_name):
    """A readable name for an approver role."""
    return {
        'engineer': 'Engineer',
        'senior_engineer': 'Senior Engineer',
        'chief_engineer': 'Chief Engineer',
    }.get(role_name, role_name.replace('_', ' ').title())


def next_reference_no(db, today=None):
    """Return the next Works Order number, for example TO-2026-0001."""
    today = today or date.today()
    prefix = f'TO-{today.year}-'

    row = db.execute(
        'SELECT reference_no FROM task_orders WHERE reference_no LIKE ? '
        'ORDER BY reference_no DESC LIMIT 1',
        (prefix + '%',),
    ).fetchone()

    if row is None:
        return prefix + '0001'

    last_number = int(row['reference_no'].rsplit('-', 1)[1])
    return f'{prefix}{last_number + 1:04d}'
