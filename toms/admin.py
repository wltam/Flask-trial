from flask import flash, g, render_template, request, session, redirect, url_for, Blueprint, abort

from werkzeug.security import generate_password_hash

from toms.db import get_db
from toms.roles import (
    assign_role,
    count_admins,
    get_all_roles,
    get_user_roles,
    role_required,
)

bp = Blueprint('admin', __name__, url_prefix='/admin')


@bp.route('/admin')
@role_required('admin')
def admin_page():
    """Admin dashboard: a quick overview of the users and how roles are spread."""
    db = get_db()
    total = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    active = db.execute('SELECT COUNT(*) FROM users WHERE is_active = 1').fetchone()[0]
    role_counts = db.execute(
        'SELECT r.role_name, r.description, COUNT(ur.user_id) AS user_count '
        'FROM roles AS r '
        'LEFT JOIN user_roles AS ur ON ur.role_id = r.role_id '
        'GROUP BY r.role_id ORDER BY r.role_id'
    ).fetchall()

    return render_template(
        'admin/admin_page.html',
        total=total,
        active=active,
        inactive=total - active,
        role_counts=role_counts,
    )


@bp.route('/adduser', methods=('GET', 'POST'))
@role_required('admin')
def add_user():
    """Create a new user account and give it its role."""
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
            db = get_db()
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
                return redirect(url_for('admin.userlist'))

        if error is not None:
            flash(error)

    return render_template('admin/add_user.html', roles=roles, is_active=is_active)


@bp.route('/userlist')
@role_required('admin')
def userlist():
    """List every account together with the role it holds."""
    db = get_db()
    users = db.execute('SELECT * FROM users ORDER BY user_id').fetchall()
    user_roles = {u['user_id']: get_user_roles(u['user_id']) for u in users}

    return render_template('admin/userlist.html', users=users, user_roles=user_roles)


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
                return redirect(url_for('admin.userlist'))

        if error is not None:
            flash(error)

    return render_template(
        'admin/edit_user.html',
        user=user,
        roles=roles,
        current_role=current_role,
        is_active=is_active,
    )
