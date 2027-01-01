"""The approval rules that drive a task order through the workflow.

The cost based rule depends on the estimate value of the task order and
every level must approve in order. The value at which each level joins the
chain is kept in the database, so an administrator can change it without
touching the code.
"""

from datetime import date

from toms.db import get_db


# An order at or above these values needs one more level of approval.
# These are the starting values. The values the system actually uses are
# kept in the approval_thresholds table and can be changed by an
# administrator; these are only the fallback for an empty table.
SENIOR_ENGINEER_THRESHOLD = 800_000
CHIEF_ENGINEER_THRESHOLD = 1_300_000

# The approval levels, lowest first, with the value at which each one joins
# the chain. Level 1 is the first approver and is always required.
DEFAULT_THRESHOLDS = [
    ('engineer', 0),
    ('senior_engineer', SENIOR_ENGINEER_THRESHOLD),
    ('chief_engineer', CHIEF_ENGINEER_THRESHOLD),
]

# The roles that can approve, in the order they are asked.
APPROVER_ORDER = ['engineer', 'senior_engineer', 'chief_engineer']

# The status a task order moves to when it is waiting for each approver.
STATUS_FOR_APPROVER = {
    'engineer': 'PENDING_ENGINEER',
    'senior_engineer': 'PENDING_SENIOR_ENGINEER',
    'chief_engineer': 'PENDING_CHIEF_ENGINEER',
}

# The workflow actions written into the audit trail.
ACTIONS = {
    'submitted': 'Submitted for approval',
    'approved': 'Approved',
    'rejected': 'Sent back to the IOW',
    'released': 'Released to contractor',
    'completion_submitted': 'Submitted completion report',
    'completion_checked': 'Checked completion',
    'completion_rejected': 'Returned completion report to contractor',
    'endorsed': 'Endorsed completion check',
    'endorsement_rejected': 'Returned completion report for amendment',
    'finalised': 'Finalised task order',
}

# Every status a task order can be in, with the label shown on screen.
TASK_ORDER_STATUSES = [
    ('DRAFT', 'Draft'),
    ('PENDING_ENGINEER', 'Pending Engineer Approval'),
    ('PENDING_SENIOR_ENGINEER', 'Pending Senior Engineer Approval'),
    ('PENDING_CHIEF_ENGINEER', 'Pending Chief Engineer Approval'),
    ('APPROVED', 'Approved'),
    ('RELEASED', 'Released to Contractor'),
    ('IN_PROGRESS', 'In Progress'),
    ('COMPLETION_SUBMITTED', 'Completion Submitted'),
    ('COMPLETION_CHECKED', 'Completion Checked'),
    ('PENDING_ENDORSEMENT', 'Pending Endorsement'),
    ('PENDING_FINALISATION', 'Pending Finalisation'),
    ('FINALISED', 'Finalised'),
]

STATUS_LABELS = dict(TASK_ORDER_STATUSES)

# The badge colour used for each status.
STATUS_BADGES = {
    'DRAFT': 'text-bg-secondary',
    'PENDING_ENGINEER': 'text-bg-warning',
    'PENDING_SENIOR_ENGINEER': 'text-bg-warning',
    'PENDING_CHIEF_ENGINEER': 'text-bg-warning',
    'PENDING_ENDORSEMENT': 'text-bg-warning',
    'PENDING_FINALISATION': 'text-bg-warning',
    'APPROVED': 'text-bg-success',
    'FINALISED': 'text-bg-success',
    'RELEASED': 'text-bg-info',
    'IN_PROGRESS': 'text-bg-primary',
    'COMPLETION_SUBMITTED': 'text-bg-info',
    'COMPLETION_CHECKED': 'text-bg-info',
}

# The statuses that count as approved, used by the dashboard counts.
APPROVED_STATUSES = (
    'APPROVED',
    'RELEASED',
    'IN_PROGRESS',
    'COMPLETION_SUBMITTED',
    'COMPLETION_CHECKED',
    'PENDING_ENDORSEMENT',
    'PENDING_FINALISATION',
    'FINALISED',
)


def approval_label(role_name):
    """A readable name for an approver role."""
    return {
        'engineer': 'Engineer',
        'senior_engineer': 'Senior Engineer',
        'chief_engineer': 'Chief Engineer',
    }.get(role_name, role_name.replace('_', ' ').title())


def action_label(action):
    """A readable name for a workflow action."""
    return ACTIONS.get(action, action.replace('_', ' ').title())


def status_label(status):
    """A readable name for a task order status."""
    return STATUS_LABELS.get(status, status.replace('_', ' ').title())


def status_badge(status):
    """The badge colour class for a task order status."""
    return STATUS_BADGES.get(status, 'text-bg-light border')


def seed_thresholds():
    """Insert the default approval thresholds. Safe to run more than once."""
    db = get_db()
    for level, (role_name, from_value) in enumerate(DEFAULT_THRESHOLDS, start=1):
        db.execute(
            'INSERT OR IGNORE INTO approval_thresholds '
            '(level, role_name, from_value) VALUES (?, ?, ?)',
            (level, role_name, from_value),
        )


def get_levels(db):
    """Return every approval level, lowest level first.

    This is the one shape the approval levels are read in. Each level is a
    dict with the level number, the role that holds it, the label shown on
    screen, the value at which it joins the chain and who changed it last.

    A level that is missing from the table still shows up with its default
    value, so a database set up before the thresholds existed still works.
    """
    rows = db.execute(
        'SELECT level, role_name, from_value, updated_by, updated_at '
        'FROM approval_thresholds ORDER BY level'
    ).fetchall()
    stored = {row['level']: row for row in rows}

    levels = [
        {
            'level': row['level'],
            'role': row['role_name'],
            'label': approval_label(row['role_name']),
            'from_value': row['from_value'],
            'changed_by': row['updated_by'],
            'changed_at': row['updated_at'],
        }
        for row in rows
    ]

    # levels the table does not hold yet still show up, with the defaults
    for index, (role_name, from_value) in enumerate(DEFAULT_THRESHOLDS, start=1):
        if index not in stored:
            levels.append({
                'level': index,
                'role': role_name,
                'label': approval_label(role_name),
                'from_value': from_value,
                'changed_by': None,
                'changed_at': None,
            })

    levels.sort(key=lambda level: level['level'])
    return levels


def get_thresholds(db):
    """Return the approval levels as (role, value) pairs, lowest level first.

    The pairs are what the approval chain is worked out from; the levels
    themselves come from get_levels.
    """
    return [(level['role'], level['from_value']) for level in get_levels(db)]


def approval_chain(estimated_value, thresholds=None):
    """Return the roles that must approve, lowest level first.

    A level joins the chain when the estimate reaches the value configured
    for it: below $800,000 only the Engineer is needed, from $800,000 the
    Senior Engineer is added and from $1,300,000 the Chief Engineer as well.
    """
    if thresholds is None:
        thresholds = DEFAULT_THRESHOLDS
    return [role_name for role_name, from_value in thresholds
            if estimated_value >= from_value]


def chain_for_value(levels, estimated_value):
    """The approval chain an estimate value needs.

    The levels come from the database, so an administrator can change them.
    A level joins the chain as soon as the estimate reaches its threshold.
    """
    return [level['role'] for level in levels
            if estimated_value >= level['from_value']]


def pending_status(role_name):
    """The status a task order waits in for the given approver role."""
    if role_name in STATUS_FOR_APPROVER:
        return STATUS_FOR_APPROVER[role_name]
    return 'PENDING_' + role_name.upper()


def approver_for_status(status):
    """The role that has to act on a task order in this status.

    None when the status is not an approval step, so nothing is waiting
    for an approver.
    """
    for role_name, role_status in STATUS_FOR_APPROVER.items():
        if role_status == status:
            return role_name
    return None


def status_after_approval(chain, role_name):
    """The status a task order goes to when this approver signs it off.

    The next approver in the chain takes over; when the chain is finished
    the task order is approved.
    """
    if role_name not in chain:
        return 'APPROVED'
    index = chain.index(role_name)
    if index + 1 < len(chain):
        return pending_status(chain[index + 1])
    return 'APPROVED'


def record_event(db, task_order_id, action, actor_id, actor_role,
                 from_status, to_status, comment=None):
    """Write one step of the workflow into the audit trail."""
    db.execute(
        'INSERT INTO workflow_events '
        '(task_order_id, action, actor_id, actor_role, from_status, to_status, comment) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (task_order_id, action, actor_id, actor_role,
         from_status, to_status, comment),
    )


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
