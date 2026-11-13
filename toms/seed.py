"""Development helper: demo accounts for local testing and demonstrations.

This module is not part of the application. It only exists so that a fresh
database can be filled with a set of accounts, one per role, for trying the
system out. The application itself never imports anything from here.
"""

import click
from werkzeug.security import generate_password_hash

from toms.db import get_db
from toms.roles import seed_roles


# username, email, password, role
DEMO_USERS = [
    ('admin', 'admin@admin.com', 'admin123', 'admin'),
    ('iow', 'iow@toms.test', 'iow123', 'iow'),
    ('engineer', 'engineer@toms.test', 'engineer123', 'engineer'),
    ('senior_engineer', 'se@toms.test', 'se123', 'senior_engineer'),
    ('chief_engineer', 'ce@toms.test', 'ce123', 'chief_engineer'),
    ('site_agent', 'agent@toms.test', 'agent123', 'site_agent'),
    ('qs', 'qs@toms.test', 'qs123', 'qs'),
]


def seed_demo():
    """Create the demo accounts and give each of them its role.

    Accounts that already exist are left alone, so this can be run again.
    """
    db = get_db()
    seed_roles()

    created = []
    for username, email, password, role_name in DEMO_USERS:
        if db.execute(
            'SELECT 1 FROM users WHERE username = ?', (username,)
        ).fetchone():
            continue

        cur = db.execute(
            'INSERT INTO users (username, password, email) VALUES (?, ?, ?)',
            (username, generate_password_hash(password), email),
        )
        role = db.execute(
            'SELECT role_id FROM roles WHERE role_name = ?', (role_name,)
        ).fetchone()
        db.execute(
            'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
            (cur.lastrowid, role['role_id']),
        )
        created.append(username)

    db.commit()
    return created


@click.command('seed-demo')
def seed_demo_command():
    """Create the demo accounts and give each of them its role."""
    created = seed_demo()

    if created:
        click.echo(f'Created {len(created)} demo account(s): {", ".join(created)}')
    else:
        click.echo('All demo accounts already exist.')
    click.echo('Logins: ' + ', '.join(f'{u}/{p}' for u, _, p, _ in DEMO_USERS))


def init_app(app):
    app.cli.add_command(seed_demo_command)
