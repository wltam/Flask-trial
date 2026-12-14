from functools import wraps

from flask import abort, g, redirect, request, url_for

from toms.db import get_db


# The roles the system recognises. This list is the single source of truth:
# the database seeding, the admin UI and the access checks all read from here.
ROLES = [
    ('iow', 'Inspector of Works - drafts task orders, checks completion'),
    ('engineer', 'Engineer - approves task orders, endorses completion checks'),
    ('senior_engineer', 'Senior Engineer - approves mid-value task orders'),
    ('chief_engineer', 'Chief Engineer - approves high-value task orders'),
    ('site_agent', "Contractor's Site Agent - executes works, submits completion reports"),
    ('qs', 'Quantity Surveyor - finalises task orders, prepares invoices'),
    ('admin', 'Administrator - manages users and roles'),
]


def seed_roles():
    """Insert any missing roles. Safe to run more than once."""
    db = get_db()
    for role_name, description in ROLES:
        db.execute(
            'INSERT OR IGNORE INTO roles (role_name, description) VALUES (?, ?)',
            (role_name, description),
        )


def get_all_roles():
    """Return every role in the system, in display order."""
    db = get_db()
    return db.execute('SELECT * FROM roles ORDER BY role_id').fetchall()


def get_user_roles(user_id):
    """Return the role names held by a user."""
    db = get_db()
    rows = db.execute(
        'SELECT r.role_name FROM roles AS r '
        'JOIN user_roles AS ur ON ur.role_id = r.role_id '
        'WHERE ur.user_id = ? ORDER BY r.role_id',
        (user_id,),
    ).fetchall()
    return [row['role_name'] for row in rows]


def get_all_user_roles():
    """Return the roles of every user, as {user_id: [role names]}.

    One query for the whole list, so a page that shows every account does
    not have to ask the database once per user.
    """
    db = get_db()
    rows = db.execute(
        'SELECT ur.user_id, r.role_name FROM user_roles AS ur '
        'JOIN roles AS r ON r.role_id = ur.role_id '
        'ORDER BY ur.user_id, r.role_id'
    ).fetchall()

    mapping = {}
    for row in rows:
        mapping.setdefault(row['user_id'], []).append(row['role_name'])
    return mapping


def assign_role(user_id, role_name):
    """Give a user exactly one role, replacing any current assignment.

    An empty role_name removes every role the user holds.
    """
    db = get_db()

    role = None
    if role_name:
        role = db.execute(
            'SELECT role_id FROM roles WHERE role_name = ?', (role_name,)
        ).fetchone()
        if role is None:
            return False

    db.execute('DELETE FROM user_roles WHERE user_id = ?', (user_id,))
    if role is not None:
        db.execute(
            'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
            (user_id, role['role_id']),
        )
    return True


def count_admins(exclude_user_id=None):
    """Return how many active administrators exist, optionally ignoring one user."""
    db = get_db()
    if exclude_user_id is None:
        row = db.execute(
            "SELECT COUNT(DISTINCT u.user_id) FROM users AS u "
            "JOIN user_roles AS ur ON ur.user_id = u.user_id "
            "JOIN roles AS r ON r.role_id = ur.role_id "
            "WHERE r.role_name = 'admin' AND u.is_active = 1"
        ).fetchone()
    else:
        row = db.execute(
            "SELECT COUNT(DISTINCT u.user_id) FROM users AS u "
            "JOIN user_roles AS ur ON ur.user_id = u.user_id "
            "JOIN roles AS r ON r.role_id = ur.role_id "
            "WHERE r.role_name = 'admin' AND u.is_active = 1 AND u.user_id != ?",
            (exclude_user_id,),
        ).fetchone()
    return row[0]


def has_admin():
    """Return True if at least one administrator account exists."""
    db = get_db()
    row = db.execute(
        "SELECT COUNT(*) FROM user_roles AS ur "
        "JOIN roles AS r ON r.role_id = ur.role_id "
        "WHERE r.role_name = 'admin'"
    ).fetchone()
    return row[0] > 0


def role_required(*role_names):
    """Require the signed-in user to hold one of the given roles.

    Anonymous visitors are sent to the login page; signed-in users without
    the role get a 403 instead of the page.
    """
    def decorator(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                # remember where the visitor was heading so that the login
                # page can send them there afterwards
                return redirect(url_for('auth.login', next=request.path))
            if not any(name in getattr(g, 'user_roles', []) for name in role_names):
                abort(403)
            return view(**kwargs)
        return wrapped_view
    return decorator
