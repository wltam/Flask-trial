"""The administrator pages: User Management and Settings."""

from flask import flash, g, render_template, request, redirect, url_for, Blueprint, abort

from werkzeug.security import generate_password_hash

from toms.db import get_db
from toms.roles import (
    assign_role,
    count_admins,
    get_all_roles,
    get_all_user_roles,
    get_user_roles,
    role_required,
)
from toms.workflow import approval_chain, get_levels

bp = Blueprint('admin', __name__, url_prefix='/admin')


# --- the pages ---------------------------------------------------------

@bp.route('/users', methods=('GET', 'POST'))
@role_required('admin')
def user_management():
    """User Management: the overview, the add form and the list of accounts."""
    db = get_db()
    roles = get_all_roles()

    # New accounts start out active. On a POST the view follows whatever the
    # user submitted, because an unticked checkbox is not sent by the browser.
    is_active = 1

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')
        role_name = request.form.get('role', '')
        is_active = 1 if request.form.get('is_active') else 0

        error = None
        if not username:
            error = 'Username is required.'
        elif not email:
            error = 'Email is required.'
        elif not password:
            error = 'Password is required.'
        elif password != confirm:
            error = 'Passwords do not match.'
        elif len(password) < 8:
            error = 'Password must be at least 8 characters.'

        if error is None:
            try:
                cur = db.execute(
                    'INSERT INTO users (username, password, email) VALUES (?, ?, ?)',
                    (username, generate_password_hash(password), email),
                )
                if role_name:
                    assign_role(cur.lastrowid, role_name)
                db.commit()
            except db.IntegrityError:
                error = f'User {username} or {email} is already registered.'
            else:
                flash(f'User {username} created.')
                return redirect(url_for('admin.user_management'))

        if error is not None:
            flash(error)

    counts = db.execute(
        'SELECT COUNT(*) AS total, '
        '  SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) AS active '
        'FROM users'
    ).fetchone()

    role_counts = db.execute(
        'SELECT r.role_name, r.description, COUNT(ur.user_id) AS user_count '
        'FROM roles AS r '
        'LEFT JOIN user_roles AS ur ON ur.role_id = r.role_id '
        'GROUP BY r.role_id ORDER BY r.role_id'
    ).fetchall()

    accounts = db.execute('SELECT * FROM users ORDER BY user_id').fetchall()

    # SUM() gives nothing back when there is no row at all, so it can be None
    total = counts['total']
    active = counts['active'] or 0

    return render_template(
        'admin/users.html',
        roles=roles,
        is_active=is_active,
        total=total,
        active=active,
        inactive=total - active,
        role_counts=role_counts,
        users=accounts,
        user_roles=get_all_user_roles(),
    )


@bp.route('/settings', methods=('GET', 'POST'))
@role_required('admin')
def settings():
    """The settings page. The Adjust Threshold part lives here."""
    db = get_db()
    levels = get_levels(db)

    if request.method == 'POST':
        error = read_threshold_input(levels)
        if error is None:
            save_thresholds(db, levels, g.user['user_id'])
            flash('Approval thresholds updated.')
            return redirect(url_for('admin.settings'))
        flash(error)

    add_change_names(db, levels)
    for level in levels:
        level['display_value'] = format_amount(
            level.get('raw', level['from_value']))

    return render_template(
        'admin/settings.html',
        levels=levels,
        preview=band_preview(levels),
    )


@bp.route('/useredit/<int:user_id>', methods=('GET', 'POST'))
@role_required('admin')
def edit_user(user_id):
    """Edit an existing account: its details, its role and its status."""
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE user_id = ?', (user_id,)).fetchone()
    if user is None:
        abort(404)

    roles = get_all_roles()
    current_roles = get_user_roles(user_id)
    current_role = current_roles[0] if current_roles else None

    # The checkbox state belongs to the view: on a GET it is the stored
    # value, on a POST it is what the user just submitted. A browser does
    # not send an unticked checkbox at all, so this cannot be worked out
    # from request.form alone.
    is_active = user['is_active']

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        role_name = request.form.get('role', '')
        is_active = 1 if request.form.get('is_active') else 0
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')

        error = None
        if not username:
            error = 'Username is required.'
        elif not email:
            error = 'Email is required.'
        elif password and password != confirm:
            error = 'Passwords do not match.'
        elif password and len(password) < 8:
            error = 'Password must be at least 8 characters.'

        # Guard rails: the administrator must not be able to lock everyone out.
        if error is None:
            losing_admin = (current_role == 'admin' and role_name != 'admin')
            deactivating_admin = (current_role == 'admin' and not is_active)
            if losing_admin or deactivating_admin:
                if user_id == g.user['user_id']:
                    error = 'You cannot change your own administrator role or deactivate your own account.'
                elif count_admins(exclude_user_id=user_id) == 0:
                    error = 'At least one administrator must remain.'

        if error is None:
            try:
                db.execute(
                    'UPDATE users SET username = ?, email = ?, is_active = ? WHERE user_id = ?',
                    (username, email, is_active, user_id),
                )
                if password:
                    db.execute(
                        'UPDATE users SET password = ? WHERE user_id = ?',
                        (generate_password_hash(password), user_id),
                    )
                assign_role(user_id, role_name)
                db.commit()
            except db.IntegrityError:
                error = f'Username {username} or email {email} is already in use.'
            else:
                flash(f'User {username} updated.')
                return redirect(url_for('admin.user_management'))

        if error is not None:
            flash(error)

    return render_template(
        'admin/edit_user.html',
        user=user,
        roles=roles,
        current_role=current_role,
        is_active=is_active,
    )


# --- helpers -----------------------------------------------------------

def format_amount(value):
    """Show a whole amount without the trailing .0 a float would add.

    No thousands separator: the value goes into a number input, and a
    comma there is not a number the browser accepts. Text that is not a
    number at all is shown as it was typed, so the administrator can see
    and correct it.
    """
    if value is None:
        return ''
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return str(int(number))
    return repr(number)


def read_threshold_input(levels):
    """Read the threshold values the administrator submitted.

    The parsed value is put on each level. Returns an error message when
    what was submitted cannot be used, and None when it can.
    """
    error = None
    for level in levels:
        raw = request.form.get(f'from_value_{level["level"]}', '').strip()
        level['raw'] = raw
        try:
            level['value'] = float(raw)
        except ValueError:
            if error is None:
                error = (f'Level {level["level"]} ({level["role"]}) '
                         'needs a number.')

    if error is not None:
        return error

    values = [level.get('value', 0) for level in levels]
    if any(value < 0 for value in values):
        return 'A threshold cannot be negative.'
    if values[0] != 0:
        return 'The first approval level must stay at 0.'
    if any(b <= a for a, b in zip(values, values[1:])):
        return ('Each threshold must be higher than the one below it, '
                'so the approval chain always grows upwards.')
    return None


def save_thresholds(db, levels, user_id):
    """Write the threshold values, remembering who changed them."""
    for level in levels:
        db.execute(
            'INSERT INTO approval_thresholds '
            '(level, role_name, from_value, updated_by, updated_at) '
            'VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) '
            'ON CONFLICT(level) DO UPDATE SET '
            '  from_value = excluded.from_value, '
            '  updated_by = excluded.updated_by, '
            '  updated_at = CURRENT_TIMESTAMP',
            (level['level'], level['role'], level['value'], user_id),
        )
    db.commit()


def add_change_names(db, levels):
    """Put the name of the last person to change each level on it."""
    ids = {level['changed_by'] for level in levels if level['changed_by']}
    names = {}
    if ids:
        placeholders = ','.join('?' * len(ids))
        rows = db.execute(
            f'SELECT user_id, username FROM users WHERE user_id IN ({placeholders})',
            tuple(ids),
        ).fetchall()
        names = {row['user_id']: row['username'] for row in rows}

    for level in levels:
        level['changed_by_name'] = names.get(level['changed_by'], '')


def band_preview(levels):
    """Describe, in words, which approvers each value band needs."""
    pairs = [(level['role'], level['from_value']) for level in levels]
    preview = []
    for level in levels:
        if level['from_value'] <= 0:
            band = 'Any estimate'
        else:
            band = '${:,.0f} and above'.format(level['from_value'])
        chain = approval_chain(level['from_value'], pairs)
        preview.append({
            'band': band,
            'chain': ' > '.join(name.replace('_', ' ').title() for name in chain),
        })
    return preview
