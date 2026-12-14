from flask import flash, g, render_template, request, session, redirect, url_for, Blueprint

#import the necessary functions for password hashing
from werkzeug.security import check_password_hash, generate_password_hash


from toms.db import get_db
from toms.roles import assign_role, get_user_roles, has_admin

bp = Blueprint('auth', __name__, url_prefix='/auth')

# Registration is open, but a new account gets no role at all. The very
# first account on a new database becomes the administrator, because there
# would otherwise be nobody able to hand out roles.
@bp.route('/register', methods=('GET', 'POST'))
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        email = request.form['email']

        db = get_db()
        error = None

        if not username:
            error = 'Username is required.'
        elif not password:
            error = 'Password is required.'
        elif not email:
            error = 'Email is required.'

        if error is None:
            try:
                cur = db.execute(
                    "INSERT INTO users (username, password, email) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), email),
                )
                db.commit()
            except db.IntegrityError:
                error = f"User {username} is already registered."
            else:
                # A new account starts with no role at all. The administrator
                # assigns one from the User List page.
                # On a brand new database nobody would be able to do that,
                # so the very first account becomes the administrator.
                if not has_admin():
                    assign_role(cur.lastrowid, 'admin')
                    db.commit()
                    flash('You are the first user, so the administrator role was given to you.')
                flash('Registration successful. Please log in.')
                return redirect(url_for("auth.login"))

        if error is not None:
            flash(error)

    return render_template('auth/register.html')

@bp.route('/login', methods=('GET', 'POST'))
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        db = get_db()
        error = None

        if not username:
            error = 'Username is required.'
        elif not password:
            error = 'Password is required.'

        if error is None:
            user = db.execute(
                'SELECT * FROM users WHERE username = ?', (username,)
            ).fetchone()

            if user is None:
                error = 'Incorrect username.'
            elif not user['is_active']:
                error = 'This account has been deactivated.'
            elif not check_password_hash(user['password'], password):
                error = 'Incorrect password.'

            if error is None:
                session.clear()
                session['user_id'] = user['user_id']
                flash('Login successful.')

                # send the visitor on to the page they were trying to reach
                next_url = request.form.get('next') or request.args.get('next') or ''
                if next_url.startswith('/') and not next_url.startswith('//'):
                    return redirect(next_url)
                return redirect(url_for('home'))

        if error is not None:
            flash(error)

    return render_template('auth/login.html')

@bp.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.')
    return redirect(url_for('home'))


#load the session 
@bp.before_app_request
def load_logged_in_user():
    user_id = session.get('user_id')
    if user_id is None:
        g.user = None
        g.user_roles = []
        g.user_role = None
    else:
        db = get_db()
        g.user = db.execute('SELECT * FROM users WHERE user_id = ?', (user_id,)).fetchone()
        if g.user is None or not g.user['is_active']:
            # the account was removed or deactivated while it was signed in
            session.clear()
            g.user = None
            g.user_roles = []
            g.user_role = None
        else:
            g.user_roles = get_user_roles(user_id)
            g.user_role = g.user_roles[0] if g.user_roles else None
